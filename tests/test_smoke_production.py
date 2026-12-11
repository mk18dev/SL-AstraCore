"""The post-deploy probe: it must fail for the defects it exists to catch."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.smoke_production import check_shell, check_status  # noqa: E402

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


def test_a_good_deploy_passes():
    assert check_shell(200, 383_870, GOOD_HEADERS) == []
    assert check_status(GOOD_STATUS) == []


def test_a_shell_without_its_headers_fails():
    headers = {key: value for key, value in GOOD_HEADERS.items() if key != "content-security-policy"}

    problems = check_shell(200, 383_870, headers)

    assert problems == ["shell is missing content-security-policy"]


def test_a_placeholder_page_fails_even_though_it_is_a_200():
    """The old deploy returned 200 with an empty document; size is the guard."""
    assert check_shell(200, 900, GOOD_HEADERS) == ["shell is 900 bytes, which is not the built page"]


def test_a_graph_that_never_became_active_fails():
    payload = {"status": "healthy", "repos_detail": [{"nodes": 0, "edges": 0, "files": 0, "status": "registered"}]}

    problems = check_status(payload)

    assert "graph has no nodes" in problems
    assert "repository is 'registered', not active" in problems


def test_status_without_repositories_fails():
    assert check_status({"status": "healthy", "repos_detail": []}) == ["status lists no repositories"]
