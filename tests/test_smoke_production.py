"""The post-deploy probe: it must fail for the defects it exists to catch."""

from __future__ import annotations

import hashlib
import sys
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.smoke_production import (  # noqa: E402
    MIN_SHELL_BYTES,
    SHELL_PATH,
    check_assets,
    check_docs,
    check_shell,
    check_status,
    shell_assets,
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

# Stand-in for the built shell: the probe reads the asset references out of it,
# so the fixture must carry the same shape as the real `dashboard_real.html`.
PAGE = (
    b'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
    b'<meta name="description" content="' + b"x" * 160 + b'">'
    b"<!--ASTRA_SNAPSHOT-->"
    b'<link rel="stylesheet" crossorigin href="./static/assets/index-abc12345.css">'
    b'</head><body><div id="root"></div>'
    b'<script type="module" crossorigin src="./static/assets/index-abc12345.js"></script>'
    b"</body></html>"
)
assert len(PAGE) >= MIN_SHELL_BYTES


def test_a_good_deploy_passes():
    assert check_shell(200, PAGE, GOOD_HEADERS, hashlib.sha256(PAGE).hexdigest()) == []
    assert check_status(GOOD_STATUS) == []


def test_a_shell_without_its_headers_fails():
    headers = {key: value for key, value in GOOD_HEADERS.items() if key != "content-security-policy"}

    problems = check_shell(200, PAGE, headers, hashlib.sha256(PAGE).hexdigest())

    assert problems == ["shell is missing content-security-policy"]


def test_a_placeholder_page_fails_even_though_it_is_a_200():
    """A 200 with an empty or placeholder document must not pass the deploy."""
    assert check_shell(200, b"y" * 900, GOOD_HEADERS) == ["shell is 900 bytes, which is not the built dashboard shell"]


def test_a_shell_without_its_hashed_assets_fails():
    shell = b"<!DOCTYPE html><html><head><!--" + b"x" * 300 + b'--></head><body><div id="root"></div></body></html>'

    assert check_shell(200, shell, GOOD_HEADERS) == ["shell does not reference its hashed JavaScript and stylesheet"]


def test_the_previous_release_page_fails_the_digest_check():
    """A deploy can go green while the alias still answers the old shell."""
    stale = PAGE.replace(b"abc12345", b"def67890")
    assert len(stale) == len(PAGE)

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


def _asset_opener(served: dict[str, bytes], missing: set[str] | None = None):
    missing = missing or set()

    class _Response:
        def __init__(self, data: bytes):
            self.status = 200
            self._data = data

        def read(self) -> bytes:
            return self._data

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class _Opener:
        def open(self, url: str, timeout: float | None = None):
            path = url.split("/", 3)[3]
            if path in missing:
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            return _Response(served[path])

    return _Opener()


def test_assets_are_fetched_and_compared_with_the_committed_files(tmp_path: Path):
    refs = shell_assets(PAGE)
    assert len(refs) == 2
    served: dict[str, bytes] = {}
    for index, ref in enumerate(refs):
        body = (f"/* astra asset {index} */" * 30).encode()
        served[ref] = body
        local = tmp_path / ref
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(body)

    problems, notes = check_assets(_asset_opener(served), "https://example.test", PAGE, 10, tmp_path)

    assert problems == []
    assert notes and "match the committed files" in notes[0]


def test_a_stale_asset_fails_even_when_the_shell_is_current(tmp_path: Path):
    refs = shell_assets(PAGE)
    served = dict.fromkeys(refs, b"new asset body " * 20)
    for ref in refs:
        local = tmp_path / ref
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(b"committed body " * 20)

    problems, _notes = check_assets(_asset_opener(served), "https://example.test", PAGE, 10, tmp_path)

    assert any("does not match the committed file" in problem for problem in problems), problems


def test_a_missing_asset_fails(tmp_path: Path):
    refs = shell_assets(PAGE)
    served = dict.fromkeys(refs, b"body " * 40)

    problems, _notes = check_assets(
        _asset_opener(served, missing={refs[0]}), "https://example.test", PAGE, 10, tmp_path
    )

    assert any("answered 404" in problem for problem in problems), problems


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
