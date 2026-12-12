"""The exported `/docs` and `/openapi.json` must equal what the app serves.

They are served as files by the host (the function never sees those paths), so a
drift would be invisible until someone read stale documentation. The export runs
during staging; these tests make the two answers identical by construction.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))


@pytest.fixture(scope="module")
def client():
    from dashboard_app import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def exported(tmp_path_factory):
    from export_api_docs import DOCS_ASSET, SCHEMA_ASSET, build

    out = tmp_path_factory.mktemp("docs")
    build(out)
    return {
        "html": (out / DOCS_ASSET).read_text(encoding="utf-8"),
        "schema": (out / SCHEMA_ASSET).read_text(encoding="utf-8"),
    }


def test_the_exported_schema_is_the_live_schema(client, exported):
    assert exported["schema"] == client.get("/openapi.json").text


def test_the_exported_index_is_the_live_page(client, exported):
    assert exported["html"] == client.get("/docs").text


def test_the_exported_index_lists_every_api_route(client, exported):
    paths = {route.path for route in client.app.routes if getattr(route, "path", "").startswith("/api/")}

    assert paths, "the dashboard must expose API routes"
    missing = sorted(path for path in paths if path not in exported["html"])
    assert missing == [], f"the static page does not mention {missing}"


def test_the_exported_schema_parses_and_names_the_status_route(exported):
    schema = json.loads(exported["schema"])

    assert "/api/status" in schema["paths"]
    assert schema.get("info", {}).get("title")


def test_exporting_leaves_the_environment_and_repository_alone(tmp_path, monkeypatch):
    """The exporter imports the app, which builds state and opens a journal.

    Staging must not leave an `ASTRA_HOME` behind or write into the checkout.
    """
    from export_api_docs import build

    monkeypatch.delenv("ASTRA_HOME", raising=False)
    home = tmp_path / "home"
    monkeypatch.setenv("ASTRA_HOME", str(home))

    build(tmp_path / "out")

    assert not list((tmp_path / "out").glob("*.jsonl"))
    assert os.environ["ASTRA_HOME"] == str(home), "the exporter must restore ASTRA_HOME"


def test_the_staging_step_produces_both_assets(tmp_path):
    from prepare_vercel import prepare

    stage = tmp_path / "stage"
    prepare(stage)

    assert (stage / "api_docs.html").is_file()
    assert json.loads((stage / "openapi.json").read_text(encoding="utf-8"))["paths"]
