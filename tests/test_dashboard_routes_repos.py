"""Registration, removal, explorer and execution status on the repos routes.

What is asserted here is the state effect, not just the status code: adding a
repository puts it in `/api/repos`, removing it takes it out and is safe to
repeat, a failed scan is reported as a 500 instead of a half-built record, and
the explorer applies the same pruning rules as the index (ignore file, symlinks,
depth and the entry budget).

The orchestrator is process-wide and other tests leave their own records in it,
so every assertion is scoped to this test's path instead of to a total count.
"""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

import dashboard_app as da
from astra.dashboard.routes import repos as repos_routes


@pytest.fixture
def client(auth_client):
    return auth_client


@pytest.fixture
def repo(tmp_path):
    """A directory that is only the repository, not the test's ASTRA_HOME."""
    root = tmp_path / "repo"
    root.mkdir()
    return root


def _add(client, path):
    return client.post("/api/repos/add", json={"path": str(path)})


def _listing(client):
    response = client.get("/api/repos")
    assert response.status_code == 200
    return response.json()


def _registered_paths(client):
    return [entry["path"] for entry in _listing(client)]


def _entry_for(client, path):
    matches = [entry for entry in _listing(client) if entry["path"] == str(path.resolve())]
    assert len(matches) <= 1, "a repository must be registered at most once"
    return matches[0] if matches else None


# ── /api/repos/add ─────────────────────────────────────────────────────


def test_add_rejects_a_path_that_is_not_a_directory(client, repo):
    missing = repo / "not-here"
    response = _add(client, missing)
    assert response.status_code == 400
    assert "not an existing directory" in response.json()["detail"]
    assert str(missing.resolve()) not in _registered_paths(client)


def test_add_reports_a_missing_path_as_a_body_error(client):
    response = client.post("/api/repos/add", json={})
    assert response.status_code == 200
    assert response.json() == {"status": "error", "message": "path is required"}


def test_add_returns_the_indexed_record_and_the_listing_agrees(client, repo):
    (repo / "main.py").write_text("def main():\n    return 1\n", encoding="utf-8")

    response = _add(client, repo)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "active"
    assert body["path"] == str(repo.resolve())
    assert body["files"] == 1
    assert body["nodes"] >= 1
    assert body["last_indexed"]
    assert body["warnings"] == []

    entry = _entry_for(client, repo)
    assert entry is not None
    assert set(entry) == {"name", "path", "status", "nodes", "edges", "files"}
    assert entry["name"] == body["name"]
    assert entry["status"] == "active"
    assert entry["nodes"] == body["nodes"]
    assert entry["files"] == body["files"]


def test_adding_the_same_repository_twice_is_idempotent(client, repo):
    (repo / "main.py").write_text("x = 1\n", encoding="utf-8")

    first = _add(client, repo)
    second = _add(client, repo)

    assert first.status_code == second.status_code == 200
    assert first.json()["name"] == second.json()["name"]
    assert first.json()["path"] == second.json()["path"]
    assert _registered_paths(client).count(first.json()["path"]) == 1, "a repeat registration must not duplicate"


def test_add_reports_a_failed_index_as_a_server_error(client, repo, monkeypatch):
    record = SimpleNamespace(
        name="broken",
        root_path=str(repo.resolve()),
        status=SimpleNamespace(value="failed"),
        error="the scanner exploded",
        node_count=0,
        edge_count=0,
        file_count=0,
        last_indexed=None,
        warnings=(),
    )
    monkeypatch.setattr(da.state.orchestrator, "register_repo", lambda *_a, **_k: record)
    monkeypatch.setattr(da.state.orchestrator, "index_repo", lambda *_a, **_k: record)

    response = _add(client, repo)
    assert response.status_code == 500
    assert response.json()["detail"] == "indexing failed: the scanner exploded"
    assert str(repo.resolve()) not in _registered_paths(client), "a failed scan must not leave a usable record"


# ── /api/repos/remove ──────────────────────────────────────────────────


def test_remove_unregisters_the_repository_and_is_idempotent(client, repo):
    (repo / "main.py").write_text("x = 1\n", encoding="utf-8")
    added = _add(client, repo).json()

    first = client.post("/api/repos/remove", json={"path": str(repo)})
    assert first.status_code == 200
    assert first.json() == {"status": "removed"}
    assert added["path"] not in _registered_paths(client)

    second = client.post("/api/repos/remove", json={"path": str(repo)})
    assert second.status_code == 200
    assert second.json() == {"status": "removed"}
    assert added["path"] not in _registered_paths(client)


def test_remove_accepts_the_path_as_a_query_parameter(client, repo):
    (repo / "main.py").write_text("x = 1\n", encoding="utf-8")
    added = _add(client, repo).json()

    response = client.post("/api/repos/remove", params={"path": str(repo)})
    assert response.status_code == 200
    assert response.json() == {"status": "removed"}
    assert added["path"] not in _registered_paths(client)


def test_remove_of_a_never_registered_repository_is_a_no_op(client, repo):
    response = client.post("/api/repos/remove", json={"path": str(repo)})
    assert response.status_code == 200
    assert response.json() == {"status": "removed"}
    assert str(repo.resolve()) not in _registered_paths(client)


# ── /api/explorer ──────────────────────────────────────────────────────


def test_explorer_describes_files_and_directories(client, repo):
    pkg = repo / "pkg"
    pkg.mkdir()
    (pkg / "module.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "top.py").write_text("y = 2\n", encoding="utf-8")
    assert _add(client, repo).status_code == 200

    tree = client.get("/api/explorer", params={"path": str(repo)}).json()["tree"]
    assert tree["name"] == repo.name
    assert tree["path"] == str(repo.resolve())
    by_name = {child["name"]: child for child in tree["children"]}
    assert set(by_name) == {"pkg", "top.py"}
    assert by_name["top.py"]["children"] is None, "a file is a leaf"
    assert [child["name"] for child in by_name["pkg"]["children"]] == ["module.py"]


def test_explorer_prunes_files_named_by_the_ignore_file(client, repo):
    (repo / ".astraignore").write_text("*.log\n", encoding="utf-8")
    (repo / "debug.log").write_text("noise\n", encoding="utf-8")
    (repo / "keep.py").write_text("x = 1\n", encoding="utf-8")
    assert _add(client, repo).status_code == 200

    tree = client.get("/api/explorer", params={"path": str(repo)}).json()["tree"]
    names = [child["name"] for child in tree["children"]]
    assert "keep.py" in names
    assert "debug.log" not in names, "an ignored file must not appear in the tree"
    assert not any(name.startswith(".") for name in names), "dotfiles stay hidden"


def test_explorer_prunes_directories_named_by_the_ignore_file(client, repo):
    (repo / ".astraignore").write_text("build/\n", encoding="utf-8")
    (repo / "build").mkdir()
    (repo / "build" / "artifact.js").write_text("x\n", encoding="utf-8")
    (repo / "keep.py").write_text("x = 1\n", encoding="utf-8")
    assert _add(client, repo).status_code == 200

    tree = client.get("/api/explorer", params={"path": str(repo)}).json()["tree"]
    names = [child["name"] for child in tree["children"]]
    assert "keep.py" in names
    assert "build" not in names, "an ignored directory must not be descended into"


def test_explorer_skips_symlinks(client, repo, monkeypatch):
    (repo / "link.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "real.py").write_text("y = 2\n", encoding="utf-8")
    assert _add(client, repo).status_code == 200

    real_islink = os.path.islink
    monkeypatch.setattr(
        repos_routes.os.path,
        "islink",
        lambda candidate: os.path.basename(str(candidate)) == "link.py" or real_islink(candidate),
    )

    tree = client.get("/api/explorer", params={"path": str(repo)}).json()["tree"]
    names = [child["name"] for child in tree["children"]]
    assert "real.py" in names
    assert "link.py" not in names, "a symlink can point outside the repo; it is skipped"


def test_explorer_reports_an_unreadable_directory_as_a_leaf(client, repo, monkeypatch):
    locked = repo / "locked"
    locked.mkdir()
    (locked / "secret.py").write_text("x = 1\n", encoding="utf-8")
    assert _add(client, repo).status_code == 200

    real_listdir = os.listdir

    def flaky_listdir(path):
        if os.path.basename(str(path)) == "locked":
            raise OSError("access denied")
        return real_listdir(path)

    monkeypatch.setattr(repos_routes.os, "listdir", flaky_listdir)

    tree = client.get("/api/explorer", params={"path": str(repo)}).json()["tree"]
    node = next(child for child in tree["children"] if child["name"] == "locked")
    assert node["children"] is None, "a directory that cannot be listed is reported as a leaf"


def test_explorer_stops_at_the_entry_budget(client, repo, monkeypatch):
    for index in range(4):
        (repo / f"file{index}.py").write_text(f"x = {index}\n", encoding="utf-8")
    assert _add(client, repo).status_code == 200

    monkeypatch.setattr(repos_routes, "_EXPLORER_MAX_ENTRIES", 2)

    tree = client.get("/api/explorer", params={"path": str(repo)}).json()["tree"]
    assert len(tree["children"]) == 2, "the budget caps the tree at two entries"


def test_explorer_stops_descending_at_the_depth_limit(client, repo, monkeypatch):
    nested = repo / "one" / "two"
    nested.mkdir(parents=True)
    (nested / "deep.py").write_text("x = 1\n", encoding="utf-8")
    assert _add(client, repo).status_code == 200

    monkeypatch.setattr(repos_routes, "_EXPLORER_MAX_DEPTH", 0)

    tree = client.get("/api/explorer", params={"path": str(repo)}).json()["tree"]
    one = next(child for child in tree["children"] if child["name"] == "one")
    assert one["children"] is None, "a directory past the depth limit is not descended into"


# ── /api/execution and /api/context ────────────────────────────────────


def test_execution_reports_the_record_for_a_registered_repository(client, repo):
    (repo / "main.py").write_text("x = 1\n", encoding="utf-8")
    added = _add(client, repo).json()

    response = client.get("/api/execution", params={"path": str(repo)})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"repo", "status", "last_indexed", "files", "nodes", "edges"}
    assert body["repo"] == added["name"]
    assert body["status"] == "active"
    assert body["files"] == 1
    assert body["nodes"] == added["nodes"]


def test_execution_is_404_for_an_unregistered_repository(client, repo):
    response = client.get("/api/execution", params={"path": str(repo)})
    assert response.status_code == 404
    assert "repository not registered" in response.json()["detail"]


def test_context_honours_the_token_budget_query_parameter(client, repo):
    (repo / "main.py").write_text("def main():\n    return 1\n", encoding="utf-8")
    assert _add(client, repo).status_code == 200

    response = client.get(
        "/api/context",
        params={"path": str(repo), "query": "main", "max_tokens": 300},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_budget"] == 300
    assert body["truncated"] is (body["estimated_tokens"] > 300)
    assert body["estimated_tokens"] == body["total_tokens"]
    assert isinstance(body["node_count"], int)
    assert body["node_count"] >= 1
    assert len(body["nodes"]) <= 30
    assert len(body["required_files"]) <= 30
    assert len(body["hidden_risks"]) <= 10
    assert body["score"] == body["confidence"]
    for node in body["nodes"]:
        assert set(node) == {"id", "name", "type", "file_path", "relevance"}
