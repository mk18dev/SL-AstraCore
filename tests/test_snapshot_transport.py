"""The snapshot exporter's edges: dedup, odd payloads, extra assets, transport, CLI.

`test_snapshot_export.py` covers the manifest itself. This file covers what
happens when the live dashboard answers with something unexpected (a repo
record without a path, a sample that is not an object), when the CLI is invoked,
and the HTTP transport — including the error shapes it is deliberately told to
keep instead of raising.
"""

from __future__ import annotations

import io
import urllib.error
from email.message import Message
from pathlib import Path
from typing import Any

import pytest

from astra import snapshot as snapshot_module
from astra.snapshot import _collect, canonical_key, export_snapshot, http_transport, main

TEMPLATE = "<!DOCTYPE html><html><head><title>t</title></head><body><!--ASTRA_SNAPSHOT--></body></html>"


def _template(tmp_path: Path) -> Path:
    path = tmp_path / "page.html"
    path.write_text(TEMPLATE, encoding="utf-8")
    return path


class _Response:
    def __init__(self, body: bytes):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def read(self) -> bytes:
        return self.body


# ── collecting responses ───────────────────────────────────────────────


def test_collect_fetches_a_repeated_path_once():
    calls: list[str] = []

    def call(_method: str, path: str) -> Any:
        calls.append(path)
        return {"path": path}

    captured = _collect(call, ["/api/status", "/api/status?limit=1&x=2", "/api/status?x=2&limit=1"])

    assert calls == ["/api/status", "/api/status?limit=1&x=2"], "the same canonical key is fetched once"
    assert list(captured) == [canonical_key("/api/status"), canonical_key("/api/status?limit=1&x=2")]


def test_a_repository_record_without_a_path_is_skipped(tmp_path: Path):
    """A record that cannot name its root cannot have an explorer tree."""
    requested: list[str] = []

    def call(_method: str, path: str) -> Any:
        requested.append(path)
        if path == "/api/repos":
            return [
                None,
                {"name": "no-path"},
                {"name": "demo", "path": "C:\\work\\demo"},
            ]
        if "/api/graph/sample" in path:
            return ["not", "a", "dict"]
        return {"path": path}

    summary = export_snapshot(call, tmp_path / "out", _template(tmp_path))

    assert summary["repos"] == 3, "the summary counts records, not the ones it could follow"
    assert not any("explorer" in path and "no-path" in path for path in requested)
    assert canonical_key("/api/explorer?path=C%3A%5Cwork%5Cdemo") in requested
    # A sample that is not an object yields no nodes, so no inspector answers.
    assert not any("node_id=" in path for path in requested)


def test_a_sample_node_without_an_id_is_not_inspected(tmp_path: Path):
    def call(_method: str, path: str) -> Any:
        if path == "/api/repos":
            return [{"name": "demo", "path": "C:\\work\\demo"}]
        if "/api/graph/sample" in path:
            return {"nodes": [{"id": None}, "loose", {"id": 7}]}
        return {"path": path}

    requested: list[str] = []

    def recording(method: str, path: str) -> Any:
        requested.append(path)
        return call(method, path)

    export_snapshot(recording, tmp_path / "out", _template(tmp_path))

    assert [path for path in requested if "node_id=7" in path]
    assert not any("node_id=None" in path or "node_id=loose" in path for path in requested)


def test_extra_assets_are_copied_when_they_exist(tmp_path: Path):
    extra = tmp_path / "robots.txt"
    extra.write_text("User-agent: *\n", encoding="utf-8")
    missing = tmp_path / "absent.txt"

    export_snapshot(
        lambda _method, path: {"path": path},
        tmp_path / "out",
        _template(tmp_path),
        extra_assets=[extra, missing],
    )

    assert (tmp_path / "out" / "robots.txt").read_text(encoding="utf-8") == "User-agent: *\n"
    assert not (tmp_path / "out" / "absent.txt").exists()


# ── HTTP transport ─────────────────────────────────────────────────────


def test_http_transport_returns_the_json_body_and_sends_the_token(monkeypatch):
    seen: dict[str, Any] = {}

    def urlopen(request, timeout=0):
        seen["url"] = request.full_url
        seen["auth"] = request.get_header("Authorization")
        seen["timeout"] = timeout
        return _Response(b'{"status": "healthy"}')

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    call = http_transport("http://127.0.0.1:8780/", "write-token")

    assert call("GET", "/api/status") == {"status": "healthy"}
    assert seen["url"] == "http://127.0.0.1:8780/api/status"
    assert seen["auth"] == "Bearer write-token"
    assert seen["timeout"] == 120


def test_http_transport_reads_an_empty_successful_body_as_null(monkeypatch):
    monkeypatch.setattr("urllib.request.urlopen", lambda request, timeout=0: _Response(b""))

    assert http_transport("http://127.0.0.1:8780", "t")("GET", "/api/timeline") is None


def test_http_transport_keeps_the_error_shape_the_server_sent(monkeypatch):
    def urlopen(request, timeout=0):
        raise urllib.error.HTTPError(request.full_url, 403, "forbidden", Message(), io.BytesIO(b'{"detail": "no"}'))

    monkeypatch.setattr("urllib.request.urlopen", urlopen)

    assert http_transport("http://127.0.0.1:8780", "t")("GET", "/api/repos") == {"detail": "no"}


def test_http_transport_synthesises_an_error_when_the_body_is_empty(monkeypatch):
    def urlopen(request, timeout=0):
        raise urllib.error.HTTPError(request.full_url, 500, "boom", Message(), io.BytesIO(b""))

    monkeypatch.setattr("urllib.request.urlopen", urlopen)

    assert http_transport("http://127.0.0.1:8780", "t")("GET", "/api/repos") == {"detail": "request failed"}


# ── CLI ────────────────────────────────────────────────────────────────


def test_the_cli_requires_a_token(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("ASTRA_TOKEN", raising=False)

    with pytest.raises(SystemExit) as excinfo:
        main(["--out", str(tmp_path / "out")])
    assert excinfo.value.code == 2


def test_the_cli_reports_the_summary_and_forwards_every_argument(monkeypatch, tmp_path: Path, capsys):
    captured: dict[str, Any] = {}

    def fake_export(call, out, template, static_dir=None, extra_assets=()):
        captured.update(
            out=str(out),
            template=str(template),
            static_dir=static_dir,
            extra_assets=list(extra_assets),
        )
        return {"repos": 2, "responses": 3, "bytes": 4096, "out": str(out)}

    monkeypatch.setattr(snapshot_module, "export_snapshot", fake_export)
    template = _template(tmp_path)
    static = tmp_path / "static"
    static.mkdir()
    asset = tmp_path / "robots.txt"
    asset.write_text("x", encoding="utf-8")

    code = main(
        [
            "--token",
            "t",
            "--out",
            str(tmp_path / "out"),
            "--template",
            str(template),
            "--static-dir",
            str(static),
            "--asset",
            str(asset),
        ]
    )

    assert code == 0
    assert captured == {
        "out": str(tmp_path / "out"),
        "template": str(template),
        "static_dir": str(static),
        "extra_assets": [str(asset)],
    }
    printed = capsys.readouterr().out
    assert f"snapshot: 2 repos, 3 responses, {4096 // 1024} KiB -> {tmp_path / 'out'}" in printed


def test_the_summary_counts_the_bytes_it_wrote(tmp_path: Path):
    summary = export_snapshot(
        lambda _method, path: {"path": path},
        tmp_path / "out",
        _template(tmp_path),
    )

    data = tmp_path / "out" / "data"
    written = [path for path in data.iterdir() if path.is_file()]
    assert summary["responses"] == len(written)
    assert summary["bytes"] == sum(path.stat().st_size for path in written)
