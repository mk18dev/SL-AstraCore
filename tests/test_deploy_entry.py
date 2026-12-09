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


def test_every_path_is_routed_to_the_function():
    config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    rewrites = config.get("rewrites") or []
    assert any(r.get("source") == "/(.*)" and r.get("destination") == "/api/index" for r in rewrites)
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
