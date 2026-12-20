"""The hosted entry point must stay wired to the real app.

The published dashboard is a live serverless function, not the recorded
snapshot, and that only holds while three things stay true: the entry point
imports `dashboard_app:app`, it redirects ASTRA_HOME to the one writable
directory a function has, and every request is routed to it. Each of those is a
one-line change away from silently reverting to a page with no data, so they are
asserted here instead of trusted.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_entry_point_imports_the_real_app():
    source = (ROOT / "api" / "index.py").read_text(encoding="utf-8")
    assert "from dashboard_app import" in source
    assert "app" in source.split("from dashboard_app import", 1)[1]
    # A relative import would break when Vercel builds index.py at bundle root.
    assert "dashboard_app" in source


def test_entry_point_writes_only_to_tmp():
    source = (ROOT / "api" / "index.py").read_text(encoding="utf-8")
    assert 'os.environ.setdefault("ASTRA_HOME", "/tmp/astra")' in source


def test_entry_point_can_use_the_sqlite_backend():
    """DuckDB's Linux build exceeds the function size limit; the hosted profile
    runs the same schema on SQLite and must be able to say so via the env."""
    source = (ROOT / "api" / "index.py").read_text(encoding="utf-8")
    assert 'os.environ.get("ASTRA_STORAGE_BACKEND", "duckdb")' in source
    assert "backend=_STORAGE_BACKEND" in source


def test_the_hosted_repo_keeps_the_project_name():
    """The bundle mounts at /var/task; registering the basename named the repo
    "task" in every heading."""
    source = (ROOT / "api" / "index.py").read_text(encoding="utf-8")
    assert '_DISPLAY_NAME = "SL-AstraCore"' in source
    assert "name=_DISPLAY_NAME" in source


def test_hashed_assets_are_cached_for_a_year_and_shipped_with_the_shell():
    """The shell names content-hashed files; a stale cache must be impossible.

    Without a long immutable cache every visit pays for the JS/CSS again, and
    without the files in the tree the shell loads with no JavaScript at all.
    """
    import re

    config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    rules = []
    for block in config.get("headers") or []:
        if "static/assets" in str(block.get("source")):
            rules += [header["value"] for header in block.get("headers") or [] if header["key"] == "Cache-Control"]
    assert any("max-age=31536000" in value and "immutable" in value for value in rules), rules

    shell = (ROOT / "dashboard_real.html").read_text(encoding="utf-8")
    refs = sorted(set(re.findall(r'(?:src|href)="\./(static/assets/[^"]+\.(?:js|css))"', shell)))
    assert any(ref.endswith(".js") for ref in refs)
    assert any(ref.endswith(".css") for ref in refs)
    for ref in refs:
        assert (ROOT / ref).is_file(), ref


def test_the_shell_is_a_static_file_and_only_the_api_hits_the_function():
    """The HTML used to be read inside the function, so every first paint paid
    the Python import (measured 7.9s TTFB, 2026-12-10) and the deferred index.
    Vercel checks the filesystem before `rewrites`, so `/` must rewrite to the
    committed page and everything else fall through to the function."""
    config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    rewrites = config.get("rewrites") or []
    root = [r for r in rewrites if r.get("source") == "/"]
    assert root, "a static shell needs an explicit `/` rewrite to the page"
    assert root[0]["destination"] == "/dashboard_real.html", root[0]
    # The page must exist in the build output, or the rewrite 404s.
    assert (ROOT / "dashboard_real.html").is_file()
    # `/docs` is generated at staging time (scripts/export_api_docs.py): it lists
    # routes, so serving it from the function cost a cold Python import
    # (measured 6.8s, 2026-12-11) for a page that needs no data.
    docs = [r for r in rewrites if r.get("source") == "/docs"]
    assert docs, "the API index must be a static asset, not a cold function call"
    assert docs[0]["destination"] == "/api_docs.html", docs[0]
    assert any(r.get("source") == "/(.*)" and r.get("destination") == "/api/index" for r in rewrites)
    # The static rewrites must come first; Vercel applies rewrites in order.
    order = [r.get("source") for r in rewrites]
    assert order.index("/") < order.index("/(.*)")
    assert order.index("/docs") < order.index("/(.*)")
    function = (config.get("functions") or {}).get("api/index.py") or {}
    # Do not opt into includeFiles "**". The builder creates its own virtualenv
    # under .vercel/ during the build, and that glob pulls the whole environment
    # into the function: measured 303.86 MB against the 225 MB limit, even with
    # an excludeFiles list that named .venv. Vercel's default bundling plus
    # .vercelignore ships the tree and stays under the limit (deployment
    # 2026-12-08 reached READY), so the globs must stay out of the config.
    assert "includeFiles" not in function, "includeFiles '**' bundles the builder venv"
    assert "excludeFiles" not in function, "excludeFiles did not keep the builder venv out"


def test_the_bundle_does_not_upload_the_virtualenv():
    ignore = (ROOT / ".vercelignore").read_text(encoding="utf-8").splitlines()
    assert ".venv/" in [line.strip() for line in ignore]
    assert "web/node_modules/" in [line.strip() for line in ignore]


def test_entry_point_registers_without_indexing_at_import():
    """Import-time indexing blocked every cold start.

    Measured on 2026-12-09: `/docs` took 8.9s and the dashboard 10-29s, because
    the scan ran before the first byte. Registration is O(1) and belongs here;
    the scan belongs in the first data request.
    """
    source = (ROOT / "api" / "index.py").read_text(encoding="utf-8")
    assert "_register_repository()" in source
    assert "index_repo" not in source, "the entry point must not pay the scan at import"
    assert 'os.environ.setdefault("ASTRA_HOME", "/tmp/astra")' in source


def test_the_ignore_file_ships_with_the_function():
    """`.vercelignore` used to drop `.astraignore` from the upload.

    The function indexes its own bundle, so without that file the deployed graph
    swallowed `_vendor/` — duckdb, click, anyio — and reported 18,096 nodes over
    1,104 files instead of ~2,960 over ~300 (live API, 2026-12-09).
    """
    upload = [line.strip() for line in (ROOT / ".vercelignore").read_text(encoding="utf-8").splitlines()]
    assert ".astraignore" not in upload, "the function needs its ignore rules at runtime"
    rules = [line.strip() for line in (ROOT / ".astraignore").read_text(encoding="utf-8").splitlines()]
    assert "_vendor/" in rules
    assert "___vc/" in rules


def test_static_shell_headers_match_the_app_middleware():
    """The page is no longer served by the middleware, so the edge config is the
    only thing that sets its headers. If one copy drifts, the static page is
    silently weaker than the API, which is exactly what a CSP is meant to stop."""
    from astra.dashboard.security import _SECURITY_HEADERS

    config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    edge = {}
    for block in config.get("headers") or []:
        for header in block.get("headers") or []:
            edge[header["key"]] = header["value"]
    for name, value in _SECURITY_HEADERS.items():
        assert name in edge, f"{name} is missing from the static page headers"
        assert edge[name] == value, f"{name} drifted between vercel.json and the app"


def test_status_page_is_static_and_reachable():
    """A status page behind the function would be down whenever it matters.

    It is a committed file with its own rewrite, so the page that reports an
    outage is not the page that is out. It must call the API endpoints a reader
    is told about, or it is decoration.
    """
    page = ROOT / "status.html"
    assert page.is_file(), "the status page must ship with the deployment"
    html = page.read_text(encoding="utf-8")
    for probe in ("/api/status", "/api/providers/config", "/"):
        assert probe in html, f"the status page does not check {probe}"

    config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    rewrites = config.get("rewrites") or []
    status = [r for r in rewrites if r.get("source") == "/status"]
    assert status, "a static status page needs its own rewrite"
    assert status[0]["destination"] == "/status.html", status[0]
    order = [r.get("source") for r in rewrites]
    assert order.index("/status") < order.index("/(.*)")
