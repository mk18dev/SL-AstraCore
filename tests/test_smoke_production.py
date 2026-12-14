"""The post-deploy probe: it must fail for the defects it exists to catch."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.smoke_production import (  # noqa: E402
    SHELL_PATH,
    check_docs,
    check_shell,
    check_status,
    shell_digest,
)

GOOD_HEADERS = {
    "content-security-policy": "default-src 'self'",
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "strict-transport-security": "max-age=63072000",
    "referrer-policy": "no-referrer",
    "etag": '"abc"',
}

GOOD_STATUS = {
    "status": "healthy",
    "repos_detail": [{"nodes": 3426, "edges": 3977, "files": 333, "status": "active"}],
}

# Stand-in for the built page: the probe only ever hashes the bytes it got.
PAGE = b"x" * 383_870


def test_a_good_deploy_passes():
    assert check_shell(200, PAGE, GOOD_HEADERS, hashlib.sha256(PAGE).hexdigest()) == []
    assert check_status(GOOD_STATUS) == []


def test_a_shell_without_its_headers_fails():
    headers = {key: value for key, value in GOOD_HEADERS.items() if key != "content-security-policy"}

    problems = check_shell(200, PAGE, headers, hashlib.sha256(PAGE).hexdigest())

    assert problems == ["shell is missing content-security-policy"]


def test_a_placeholder_page_fails_even_though_it_is_a_200():
    """The old deploy returned 200 with an empty document; size is the guard."""
    assert check_shell(200, b"y" * 900, GOOD_HEADERS) == ["shell is 900 bytes, which is not the built page"]


def test_the_previous_release_page_fails_the_digest_check():
    """A deploy can go green while the alias still answers the page from before
    it, and both documents are the same size: only the hash tells them apart."""
    stale = b"y" * 383_870

    problems = check_shell(200, stale, GOOD_HEADERS, hashlib.sha256(PAGE).hexdigest())

    assert len(problems) == 1
    assert "the alias serves page" in problems[0]
    assert "did not replace the old release" in problems[0]


def test_the_digest_is_skipped_outside_a_checkout():
    """The probe also runs from a wheel-less deploy directory; there is nothing
    to compare there, and a missing file must not fail the release."""
    assert check_shell(200, PAGE, GOOD_HEADERS, None) == []
    assert shell_digest(Path("no/such/page.html")) is None


def test_the_committed_page_passes_its_own_digest():
    digest = shell_digest()

    assert digest is not None, f"{SHELL_PATH} should exist in the repository"
    assert check_shell(200, SHELL_PATH.read_bytes(), GOOD_HEADERS, digest) == []


def test_a_graph_that_never_became_active_fails():
    payload = {"status": "healthy", "repos_detail": [{"nodes": 0, "edges": 0, "files": 0, "status": "registered"}]}

    problems = check_status(payload)

    assert "graph has no nodes" in problems
    assert "repository is 'registered', not active" in problems


def test_status_without_repositories_fails():
    assert check_status({"status": "healthy", "repos_detail": []}) == ["status lists no repositories"]


def test_docs_must_be_the_staged_file_not_the_function():
    """The function serves the same HTML but without an ETag.

    That difference is the only thing standing between "static page" and "every
    cold visitor waits for a Python import", so the probe checks it.
    """
    html = "<table><tbody><tr><td><code>GET</code></td><td><code>/api/status</code></td></tr></tbody></table>"

    assert check_docs(200, html, {"etag": '"abc"'}) == []
    assert check_docs(200, html, {}) == ["docs has no ETag, so it is still served by the function"]
    assert check_docs(500, html, {"etag": '"abc"'}) == ["docs answered 500"]
    assert check_docs(200, "<html>nothing here</html>", {"etag": '"abc"'}) == [
        "docs does not list /api/status, so it is not the exported page"
    ]
