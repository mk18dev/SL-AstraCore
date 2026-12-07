"""The static snapshot export: the dashboard without a server.

The exporter is the only thing that lets the dashboard run on a static host, so
these tests check the two halves that can silently rot: the request keys must
normalise exactly like the page does, and the page must ship the manifest it
needs instead of asking a server that is not there.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from astra.snapshot import (
    CHART_SAMPLE_LIMIT,
    GLOBAL_PATHS,
    canonical_key,
    export_snapshot,
    _file_for,
)

TEMPLATE = """<!DOCTYPE html>
<html><head><title>t</title></head>
<body>
<!--ASTRA_SNAPSHOT-->
<script>const x = 1;</script>
</body></html>
"""


def _fake_transport(payloads: dict[str, Any] | None = None):
    calls: list[str] = []
    table = payloads or {}

    def call(method: str, path: str) -> Any:
        calls.append(path)
        if path == "/api/repos":
            return [
                {"name": "demo", "path": "C:\\work\\demo", "nodes": 2, "edges": 1, "files": 3},
            ]
        if "/api/graph/sample" in path:
            return {"nodes": [{"id": "n1"}, {"id": "n2"}], "edges": [{"source": "n1", "target": "n2"}]}
        return table.get(path, {"path": path})

    call.calls = calls  # type: ignore[attr-defined]
    return call


def test_canonical_key_sorts_and_reencodes_like_the_page():
    """The page sorts params and rebuilds the query; so must the exporter."""
    assert canonical_key("/api/graph/sample?limit=180&path=a%3Ab") == canonical_key(
        "/api/graph/sample?path=a%3Ab&limit=180"
    )
    assert canonical_key("/api/status") == "/api/status"
    assert "path=a%3Ab" in canonical_key("/api/explorer?path=a%3Ab")


def test_canonical_key_is_stable_for_a_windows_path():
    key = canonical_key("/api/explorer?path=C%3A%5Cwork%5Cdemo")
    assert key.startswith("/api/explorer?path=C%3A%5Cwork%5Cdemo")


def test_file_for_is_stable_and_unique():
    first = _file_for("/api/status")
    assert first == _file_for("/api/status")
    assert first.startswith("data/")
    assert first.endswith(".json")
    assert _file_for("/api/status") != _file_for("/api/repos")


def test_export_writes_every_global_response_and_a_manifest(tmp_path: Path):
    template = tmp_path / "page.html"
    template.write_text(TEMPLATE, encoding="utf-8")
    transport = _fake_transport()

    summary = export_snapshot(transport, tmp_path / "out", template)

    out = tmp_path / "out"
    page = (out / "index.html").read_text(encoding="utf-8")
    assert "window.ASTRA_SNAPSHOT = '.'" in page
    assert "window.ASTRA_SNAPSHOT_FILES" in page
    assert "Static snapshot" in page
    assert "<!--ASTRA_SNAPSHOT-->" not in page

    manifest = json.loads(page.split("window.ASTRA_SNAPSHOT_FILES = ", 1)[1].split(";\n", 1)[0])
    assert canonical_key("/api/status") in manifest
    for path in GLOBAL_PATHS:
        assert canonical_key(path) in manifest, path
    for name in manifest.values():
        assert (out / name).is_file(), name

    assert summary["repos"] == 1
    assert summary["responses"] == len(manifest)
    assert summary["responses"] >= len(GLOBAL_PATHS)


def test_export_captures_repo_scoped_and_node_scoped_answers(tmp_path: Path):
    template = tmp_path / "page.html"
    template.write_text(TEMPLATE, encoding="utf-8")
    transport = _fake_transport()

    export_snapshot(transport, tmp_path / "out", template)
    page = (tmp_path / "out" / "index.html").read_text(encoding="utf-8")
    manifest = json.loads(page.split("window.ASTRA_SNAPSHOT_FILES = ", 1)[1].split(";\n", 1)[0])

    quoted = "C%3A%5Cwork%5Cdemo"
    assert canonical_key(f"/api/explorer?path={quoted}") in manifest
    assert canonical_key(f"/api/graph/sample?path={quoted}&limit={CHART_SAMPLE_LIMIT}") in manifest
    assert canonical_key(f"/api/graph/node?path={quoted}&node_id=n1") in manifest
    assert canonical_key(f"/api/graph/impact?path={quoted}&node_id=n2&depth=2") in manifest

    # Every sample node gets both inspector answers, so a click is never dead.
    for node in ("n1", "n2"):
        for pattern in ("/api/graph/node?path={p}&node_id={n}", "/api/graph/impact?path={p}&node_id={n}&depth=2"):
            assert canonical_key(pattern.format(p=quoted, n=node)) in manifest


def test_export_replaces_an_older_snapshot(tmp_path: Path):
    template = tmp_path / "page.html"
    template.write_text(TEMPLATE, encoding="utf-8")
    stale = tmp_path / "out" / "data" / "stale.json"
    stale.parent.mkdir(parents=True)
    stale.write_text("{}", encoding="utf-8")

    export_snapshot(_fake_transport(), tmp_path / "out", template)

    assert not stale.exists(), "a stale response must not survive into a new snapshot"


def test_export_refuses_a_template_without_a_head(tmp_path: Path):
    template = tmp_path / "page.html"
    template.write_text("<html><body>x</body></html>", encoding="utf-8")

    with pytest.raises(ValueError):
        export_snapshot(_fake_transport(), tmp_path / "out", template)


def test_export_copies_the_root_assets_the_page_links_to(tmp_path: Path):
    """A missing favicon or manifest is a 404 in WebKit's console."""
    template = tmp_path / "page.html"
    template.write_text(TEMPLATE, encoding="utf-8")
    (tmp_path / "favicon.ico").write_bytes(b"ico")
    (tmp_path / "manifest.webmanifest").write_text("{}", encoding="utf-8")

    export_snapshot(_fake_transport(), tmp_path / "out", template)

    assert (tmp_path / "out" / "favicon.ico").is_file()
    assert (tmp_path / "out" / "manifest.webmanifest").is_file()


def test_the_dashboard_template_links_its_assets_relatively():
    """The snapshot is served under a sub-path on Pages.

    ``/favicon.ico`` resolves to the domain root there, not to the project, so
    the icon and manifest links 404ed even though the exporter had copied the
    files. Relative links work at the root and under any sub-path.
    """
    template = Path(__file__).resolve().parent.parent / "dashboard_real.html"
    head = template.read_text(encoding="utf-8").split("</head>", 1)[0]
    links = re.findall(r'(?:href|src)="([^"]+)"', head)
    local = [link for link in links if not link.startswith(("data:", "http:", "https:", "#"))]
    assert local, "the head should link at least one local asset"
    assert [link for link in local if link.startswith("/")] == [], "root-absolute asset link"


def test_every_head_asset_link_resolves_inside_the_export(tmp_path: Path):
    """Whatever the head links must land in the snapshot, not on a 404."""
    template = tmp_path / "page.html"
    template.write_text(
        (Path(__file__).resolve().parent.parent / "dashboard_real.html").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (tmp_path / "favicon.ico").write_bytes(b"ico")
    (tmp_path / "manifest.webmanifest").write_text("{}", encoding="utf-8")
    icons = tmp_path / "static" / "icons"
    icons.mkdir(parents=True)
    for name in ("icon-16.png", "icon-32.png", "icon-180.png"):
        (icons / name).write_bytes(b"png")

    out = tmp_path / "out"
    export_snapshot(_fake_transport(), out, template, static_dir=tmp_path / "static")

    head = (out / "index.html").read_text(encoding="utf-8").split("</head>", 1)[0]
    links = re.findall(r'href="([^"]+)"', head)
    local = [link for link in links if not link.startswith(("data:", "http:", "https:", "#"))]
    assert local
    for link in local:
        assert not link.startswith("/"), link
        assert (out / link).is_file(), link


def test_the_snapshot_captures_the_sample_size_the_app_requests():
    """One URL is requested and one is captured; if the limits drift, every
    exported chart answers "not captured" and the star map is blank."""
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "web" / "src" / "controllers.js").read_text(
        encoding="utf-8"
    )
    match = re.search(r"graph/sample\?[^`\"]*limit=(\d+)", source)
    assert match, "the chart no longer requests /api/graph/sample with a limit"
    assert int(match.group(1)) == CHART_SAMPLE_LIMIT
