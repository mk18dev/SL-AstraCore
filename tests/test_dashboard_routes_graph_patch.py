"""The graph and patch routers, driven over HTTP against a real indexed repo.

These four endpoints are what the dashboard's Execution Engine and Patch panels
call. They were split out of dashboard_app during the router refactor and are
the least-covered modules in the package, so every branch of their validation is
exercised here: a path outside the registered roots, a missing file, an anchor
that does not appear, an anchor that appears twice, an edit that would not
parse, and the replay entry points.
"""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

import dashboard_app


@pytest.fixture(scope="module")
def client():
    dashboard_app.state.token = "test-token"

    class _AuthedClient(TestClient):
        def request(self, method, url, **kwargs):
            headers = dict(kwargs.pop("headers", {}) or {})
            headers.setdefault("Authorization", f"Bearer {dashboard_app.state.token}")
            return super().request(method, url, headers=headers, **kwargs)

    return _AuthedClient(dashboard_app.app)


@pytest.fixture()
def repo(client, tmp_path):
    """A two-file package with one import edge, registered and indexed."""
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "pkg" / "base.py").write_text("VALUE = 1\n", encoding="utf-8")
    (tmp_path / "pkg" / "user.py").write_text("from pkg.base import VALUE\n\nprint(VALUE)\n", encoding="utf-8")
    (tmp_path / "dup.py").write_text("repeat = 1\nrepeat = 2\n", encoding="utf-8")
    added = client.post("/api/repos/add", json={"path": str(tmp_path)})
    assert added.status_code == 200, added.text
    return str(tmp_path)


def _first_edge(client, root):
    sample = client.get("/api/graph/sample", params={"path": root, "limit": 50}).json()
    assert sample["nodes"], "the index produced no nodes"
    assert sample["edges"], "the index produced no edges for a file that imports another"
    return sample


def _read(path):
    with open(path, encoding="utf-8") as handle:
        return handle.read()


class TestGraphSample:
    def test_caps_the_limit_between_ten_and_six_hundred(self, client, repo):
        tiny = client.get("/api/graph/sample", params={"path": repo, "limit": 1}).json()
        assert tiny["repo"]
        assert len(tiny["nodes"]) <= 10
        huge = client.get("/api/graph/sample", params={"path": repo, "limit": 5000}).json()
        assert len(huge["nodes"]) <= 600

    def test_refuses_an_unregistered_repository(self, client):
        resp = client.get("/api/graph/sample", params={"path": os.path.abspath(os.sep)})
        assert resp.status_code == 404


class TestGraphNode:
    def test_returns_dependency_names_for_a_real_node(self, client, repo):
        sample = _first_edge(client, repo)
        node_id = sample["nodes"][0]["id"]
        body = client.get("/api/graph/node", params={"path": repo, "node_id": node_id}).json()
        assert body["id"] == node_id
        assert "dependencies" in body and "dependents" in body
        assert body["dependency_count"] == len(body["dependencies"]) or body["dependency_count"] >= len(
            body["dependencies"]
        )

    def test_answers_a_missing_node_without_a_500(self, client, repo):
        body = client.get("/api/graph/node", params={"path": repo, "node_id": "file:no/such/file.py"}).json()
        assert body["error"] == "node not found"


class TestGraphImpactAndPath:
    def test_impact_lists_the_blast_radius(self, client, repo):
        sample = _first_edge(client, repo)
        body = client.get(
            "/api/graph/impact",
            params={"path": repo, "node_id": sample["edges"][0]["source"], "depth": 2},
        ).json()
        assert body["depth"] == 2
        assert isinstance(body["affected_count"], int)

    def test_path_reports_the_route_it_found(self, client, repo):
        sample = _first_edge(client, repo)
        edge = sample["edges"][0]
        body = client.get(
            "/api/graph/path",
            params={"path": repo, "from_id": edge["source"], "to_id": edge["target"]},
        ).json()
        assert body["path"], "a direct edge must be a path"
        assert body["length"] == len(body["path"]) - 1

    def test_path_is_null_when_unreachable(self, client, repo):
        body = client.get(
            "/api/graph/path",
            params={"path": repo, "from_id": "file:none/a.py", "to_id": "file:none/b.py"},
        ).json()
        assert body["path"] is None
        assert body["length"] is None


class TestPatchDiff:
    def test_says_so_when_no_file_is_selected(self, client, repo):
        body = client.get("/api/patch/diff", params={"path": repo}).json()
        assert body["message"] == "No file selected"

    def test_reads_a_relative_file(self, client, repo):
        body = client.get("/api/patch/diff", params={"path": repo, "file_path": "pkg/base.py"}).json()
        assert body["lines"] and body["lines"][0]["num"] == 1

    def test_reports_a_missing_file(self, client, repo):
        body = client.get("/api/patch/diff", params={"path": repo, "file_path": "pkg/gone.py"}).json()
        assert body["error"] == "not a file"

    def test_refuses_a_file_outside_the_registered_roots(self, client, repo):
        outside = os.path.abspath(os.path.join(repo, "..", "outside.txt"))
        resp = client.get("/api/patch/diff", params={"path": repo, "file_path": outside})
        assert resp.status_code in (403, 404)


class TestPatchApply:
    def test_requires_a_file_path(self, client, repo):
        resp = client.post("/api/patch/apply", json={"path": repo, "old_text": "a"})
        assert resp.status_code == 400
        assert "file_path" in resp.json()["detail"]

    def test_requires_string_anchors(self, client, repo):
        resp = client.post(
            "/api/patch/apply",
            json={"path": repo, "file_path": "pkg/base.py", "old_text": 1, "new_text": "2"},
        )
        assert resp.status_code == 400

    def test_refuses_an_oversized_edit(self, client, repo):
        from astra.dashboard.security import _MAX_PATCH_TEXT_CHARS

        resp = client.post(
            "/api/patch/apply",
            json={
                "path": repo,
                "file_path": "pkg/base.py",
                "old_text": "VALUE = 1",
                "new_text": "x" * (_MAX_PATCH_TEXT_CHARS + 1),
            },
        )
        assert resp.status_code == 413

    def test_applies_an_anchored_edit(self, client, repo):
        resp = client.post(
            "/api/patch/apply",
            json={
                "path": repo,
                "file_path": "pkg/base.py",
                "old_text": "VALUE = 1",
                "new_text": "VALUE = 40",
            },
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "applied"
        assert body["fingerprint"]
        with open(os.path.join(repo, "pkg", "base.py"), encoding="utf-8") as handle:
            assert "VALUE = 40" in handle.read()


class TestPatchAnalyze:
    def test_requires_string_anchors(self, client, repo):
        resp = client.post(
            "/api/patch/analyze",
            json={"path": repo, "file_path": "pkg/base.py", "old_text": None},
        )
        assert resp.status_code == 400

    def test_refuses_an_empty_anchor(self, client, repo):
        resp = client.post(
            "/api/patch/analyze",
            json={"path": repo, "file_path": "pkg/base.py", "old_text": "  "},
        )
        assert resp.status_code == 400
        assert "empty old_text" in resp.json()["detail"]

    def test_refuses_a_path_that_escapes_the_repo(self, client, repo):
        resp = client.post(
            "/api/patch/analyze",
            json={"path": repo, "file_path": "../escape.py", "old_text": "x"},
        )
        assert resp.status_code == 400

    def test_refuses_an_anchor_that_is_not_there(self, client, repo):
        resp = client.post(
            "/api/patch/analyze",
            json={"path": repo, "file_path": "pkg/base.py", "old_text": "absent = True"},
        )
        assert resp.status_code == 400
        assert "not found" in resp.json()["detail"]

    def test_refuses_an_ambiguous_anchor(self, client, repo):
        resp = client.post(
            "/api/patch/analyze",
            json={"path": repo, "file_path": "dup.py", "old_text": "repeat = "},
        )
        assert resp.status_code == 400
        assert "times" in resp.json()["detail"]

    def test_refuses_an_edit_that_does_not_parse(self, client, repo):
        resp = client.post(
            "/api/patch/analyze",
            json={
                "path": repo,
                "file_path": "pkg/base.py",
                "old_text": "VALUE = 1",
                "new_text": "VALUE = (",
            },
        )
        assert resp.status_code == 400
        assert "parse" in resp.json()["detail"]

    def test_reports_a_safe_edit_without_writing(self, client, repo):
        before = _read(os.path.join(repo, "pkg", "base.py"))
        resp = client.post(
            "/api/patch/analyze",
            json={
                "path": repo,
                "file_path": "pkg/base.py",
                "old_text": "VALUE = 1",
                "new_text": "VALUE = 2",
            },
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "analyzed"
        # The analyzer reports symbol deltas; a constant edit shows up as one
        # added and one removed line, not as a modified symbol.
        assert body["ast_diff"]["added_lines"] >= 1
        assert body["risk_level"]
        assert _read(os.path.join(repo, "pkg", "base.py")) == before


class TestSystemStreams:
    """/api/logs and the SSE stream share the event bus, and the stream's
    cursor handling is what keeps a second tab from replaying the whole log."""

    def test_logs_return_the_recent_events(self, client, repo):
        body = client.get("/api/logs", params={"limit": 3}).json()
        assert isinstance(body, list)
        assert len(body) <= 3

    def test_the_stream_emits_new_frames_then_stops(self):
        import asyncio

        from astra.dashboard.routes.system import event_stream
        from astra.dashboard.state import state
        from astra.runtime.event_bus import RuntimeEvent

        state.event_bus.emit(RuntimeEvent(event_type="stream_probe", payload={"n": 1}))

        class _Request:
            def __init__(self):
                self.checks = 0

            async def is_disconnected(self):
                self.checks += 1
                return self.checks > 2

        async def drain():
            # The stream starts at the absolute cursor, so the frame has to
            # arrive after it begins polling — that is the behaviour under test.
            response = await event_stream(_Request())

            async def emit_soon():
                await asyncio.sleep(0.05)
                state.event_bus.emit(RuntimeEvent(event_type="stream_probe", payload={"n": 2}))

            pump = asyncio.create_task(emit_soon())
            frames = []
            try:
                async for frame in response.body_iterator:
                    frames.append(frame)
                    if any("stream_probe" in str(frame) for frame in frames):
                        break
            finally:
                pump.cancel()
            return frames

        frames = asyncio.run(drain())
        assert frames, "the stream must send the event it just saw"
        assert any("stream_probe" in str(frame) for frame in frames)


class TestExecutionReplay:
    def test_replays_the_runtime_journal(self, client, repo):
        body = client.post("/api/executions/replay", json={}).json()
        assert body["status"] == "replayed"

    def test_replays_from_a_sequence(self, client, repo):
        body = client.post("/api/executions/replay", json={"from_sequence": 0}).json()
        assert body["status"] == "replayed"
        assert body["last_sequence"] >= 0

    def test_rejects_a_non_integer_sequence(self, client, repo):
        resp = client.post("/api/executions/replay", json={"from_sequence": "soon"})
        assert resp.status_code == 400

    def test_rejects_a_negative_sequence(self, client, repo):
        resp = client.post("/api/executions/replay", json={"from_sequence": -1})
        assert resp.status_code == 400

    def test_refuses_a_journal_outside_the_registered_roots(self, client, repo):
        body = client.post(
            "/api/executions/replay",
            json={"journal_path": os.path.abspath(os.path.join(repo, "..", "elsewhere.jsonl"))},
        ).json()
        assert body["status"] == "error"

    def test_lists_the_journal_it_just_wrote(self, client, repo):
        entries = client.get("/api/executions/journal", params={"limit": 5}).json()
        assert isinstance(entries, list)
