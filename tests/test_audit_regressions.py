"""Regression tests for the defects the read-only audit found and verified.

Each test names the failure it pins, because every one of these was invisible
from the outside: the dashboard answered 200, the graph indexed "successfully",
and the stream simply stopped.
"""

from __future__ import annotations

import pytest

import dashboard_app as da
from astra.context import ranking
from astra.models.graph_node import NodeType
from astra.runtime.orchestrator import RuntimeOrchestrator
from astra.scanner.hash_engine import HashEngine
from astra.scanner.metadata_extractor import MetadataExtractor
from astra.storage.backend import StorageProvider


def _edge_names(db_path: str) -> set[tuple[str, str, str]]:
    storage = StorageProvider(backend="duckdb", db_path=db_path).create()
    storage.connect()
    try:
        return {
            (
                e.from_node.replace("\\", "/"),
                e.to_node.replace("\\", "/"),
                e.type.name,
            )
            for e in storage.get_all_edges()
        }
    finally:
        storage.close()


def _node_ids(db_path: str) -> set[str]:
    storage = StorageProvider(backend="duckdb", db_path=db_path).create()
    storage.connect()
    try:
        return {node.id for node in storage.get_all_nodes()}
    finally:
        storage.close()


# ── Relative imports ─────────────────────────────────────────────────────


def test_relative_imports_resolve_to_the_module_they_name(tmp_path):
    """`from ..utils import a` used to arrive at the resolver as the absolute
    module "utils", so it resolved to the *sibling* package's utils.py; and
    `from . import sibling` produced an empty module name and was dropped.
    Both produced a graph that silently described the wrong dependency."""
    package = tmp_path / "pkg"
    (package / "sub").mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "utils.py").write_text("def a():\n    return 1\n", encoding="utf-8")
    (package / "sub" / "__init__.py").write_text("", encoding="utf-8")
    (package / "sub" / "utils.py").write_text(
        "def a():\n    return 2\n", encoding="utf-8"
    )
    (package / "sub" / "sibling.py").write_text("VALUE = 3\n", encoding="utf-8")
    (package / "sub" / "mod.py").write_text(
        "from ..utils import a\nfrom . import sibling\n\nVALUE = a() + sibling.VALUE\n",
        encoding="utf-8",
    )

    runtime = RuntimeOrchestrator(metadata_db_path=str(tmp_path / "state" / "runtime.db"))
    runtime.register_repo(str(tmp_path))
    record = runtime.index_repo(str(tmp_path))
    assert record.status.value == "active"

    edges = _edge_names(record.db_path)
    mod = next(
        frm
        for frm, _to, kind in edges
        if kind == "IMPORTS" and frm.endswith("/pkg/sub/mod.py")
    )
    targets = {to for frm, to, kind in edges if kind == "IMPORTS" and frm == mod}

    assert any(t.endswith("/pkg/utils.py") for t in targets), (
        "the parent package's utils.py was never recorded as a dependency"
    )
    assert not any(t.endswith("/pkg/sub/utils.py") for t in targets), (
        "the relative import resolved to the sibling package's file"
    )
    assert any(t.endswith("/pkg/sub/sibling.py") for t in targets), (
        "`from . import sibling` was dropped"
    )


# ── Incremental indexing keeps repository-wide analysis ──────────────────


@pytest.fixture
def analysed_repo(tmp_path):
    repositories = tmp_path / "repositories"
    repositories.mkdir()
    (repositories / "user_repository.py").write_text(
        "class UserRepository:\n    pass\n", encoding="utf-8"
    )
    (repositories / "item_repository.py").write_text(
        "class ItemRepository:\n    pass\n", encoding="utf-8"
    )
    (tmp_path / "services").mkdir()
    (tmp_path / "services" / "handler.py").write_text(
        "def handle():\n    return 1\n", encoding="utf-8"
    )
    (tmp_path / "api").mkdir()
    (tmp_path / "api" / "handler.py").write_text(
        "def handle():\n    return 2\n", encoding="utf-8"
    )
    runtime = RuntimeOrchestrator(metadata_db_path=str(tmp_path / "state" / "runtime.db"))
    runtime.register_repo(str(tmp_path))
    record = runtime.index_repo(str(tmp_path))
    return tmp_path, runtime, record


def test_incremental_reindex_keeps_patterns_from_unchanged_files(analysed_repo):
    """Enrichment ran only over the files re-parsed by the incremental run, so
    editing one file shrank the analysis to that file and deleted every
    repository-level pattern and conflict with it."""
    repo, runtime, record = analysed_repo
    before = {nid for nid in _node_ids(record.db_path) if nid.startswith("pattern:")}
    assert before, "the fixture should detect at least one design pattern"
    assert any(nid.startswith("conflict:") for nid in _node_ids(record.db_path)), (
        "the fixture should detect at least one naming conflict"
    )

    (repo / "services" / "handler.py").write_text(
        "def handle():\n    return 10\n", encoding="utf-8"
    )
    runtime.index_repo(str(repo))

    after = _node_ids(record.db_path)
    assert before <= after, (
        "an incremental index deleted repository-wide pattern nodes: "
        f"{sorted(before - after)}"
    )
    assert any(nid.startswith("conflict:") for nid in after), (
        "an incremental index deleted repository-wide conflict nodes"
    )
    edges = _edge_names(record.db_path)
    assert any(frm.startswith("pattern:") for frm, _to, _kind in edges), (
        "the pattern nodes survived but their edges did not"
    )


def test_context_pack_returns_the_patterns_and_conflicts_it_detected(analysed_repo):
    """IRContextPack has fields for patterns/conflicts/decisions/vault context,
    and the selector computed them, but the builder never filled them — every
    caller saw empty tuples for a repository that has all of them."""
    repo, runtime, _record = analysed_repo
    pack = runtime.query_context(
        str(repo),
        seed_node_ids=[],
        query_intent="where is the repository pattern and the handler conflict",
    )
    assert pack.patterns, "patterns were detected but the pack dropped them"
    assert all(pattern.locations for pattern in pack.patterns), (
        "a pattern without its locations cannot be acted on"
    )
    assert pack.conflicts, "conflicts were detected but the pack dropped them"
    conflict = pack.conflicts[0]
    assert conflict.source_a and conflict.source_b
    assert "services" in conflict.source_a.replace("\\", "/") or (
        "api" in conflict.source_a.replace("\\", "/")
    )


# ── Ranking caches follow the file ───────────────────────────────────────


def test_invalidate_file_caches_drops_only_the_changed_file():
    ranking._SOURCE_TERMS_CACHE["/repo/a.py"] = {"alpha"}
    ranking._SOURCE_TERMS_CACHE["/repo/b.py"] = {"beta"}
    ranking._VECTOR_CACHE[("/repo/a.py", NodeType.FILE, "a.py")] = (1.0, 2.0)
    ranking._VECTOR_CACHE[("/repo/b.py", NodeType.FILE, "b.py")] = (3.0, 4.0)
    try:
        ranking.invalidate_file_caches("/repo/a.py")
        assert "/repo/a.py" not in ranking._SOURCE_TERMS_CACHE
        assert "/repo/b.py" in ranking._SOURCE_TERMS_CACHE, (
            "an unrelated file's cache was thrown away"
        )
        assert ("/repo/a.py", NodeType.FILE, "a.py") not in ranking._VECTOR_CACHE
        assert ("/repo/b.py", NodeType.FILE, "b.py") in ranking._VECTOR_CACHE
    finally:
        ranking.invalidate_file_caches()


def test_a_reindex_invalidates_the_ranking_cache(tmp_path, monkeypatch):
    """Nothing called the invalidation, so a file that gained the word the user
    asked about kept its old vocabulary until the process restarted."""
    calls: list[tuple] = []
    monkeypatch.setattr(
        ranking, "invalidate_file_caches", lambda *paths: calls.append(paths)
    )
    (tmp_path / "a.py").write_text("VALUE = 1\n", encoding="utf-8")
    runtime = RuntimeOrchestrator(metadata_db_path=str(tmp_path / "state" / "runtime.db"))
    runtime.register_repo(str(tmp_path))
    runtime.index_repo(str(tmp_path))
    assert calls, "indexing never invalidated the ranking caches"


# ── Request limits ───────────────────────────────────────────────────────


def test_replay_rejects_a_non_integer_sequence(auth_client):
    response = auth_client.post(
        "/api/executions/replay", json={"from_sequence": "not-a-number"}
    )
    assert response.status_code == 400
    assert "from_sequence" in response.json()["detail"]


def test_replay_rejects_a_negative_sequence(auth_client):
    response = auth_client.post("/api/executions/replay", json={"from_sequence": -1})
    assert response.status_code == 400


def test_a_declared_oversized_body_is_refused(auth_client):
    body = b"x" * (da._MAX_BODY_BYTES + 1)
    response = auth_client.post("/api/executions/replay", content=body)
    assert response.status_code == 413
    assert "limit" in response.json()["detail"]


def test_a_patch_larger_than_the_cap_is_refused(auth_client, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("VALUE = 1\n", encoding="utf-8")
    da._orchestrator.register_repo(str(repo))
    response = auth_client.post(
        "/api/patch/apply",
        json={
            "path": str(repo),
            "file_path": "a.py",
            "old_text": "x" * (da._MAX_PATCH_TEXT_CHARS + 1),
            "new_text": "VALUE = 2\n",
        },
    )
    assert response.status_code == 413
    assert "old_text" in response.json()["detail"]


# ── Stable ids for dotfiles ──────────────────────────────────────────────


def test_a_dotfile_and_a_dotless_name_get_different_ids(tmp_path):
    """`lstrip("./")` strips characters, not the prefix, so ".env" became
    "env" and shared an id with the plain file of that name."""
    extractor = MetadataExtractor(
        str(tmp_path), None, None, HashEngine(), max_file_size_kb=64
    )
    assert extractor.deterministic_id(".env") != extractor.deterministic_id("env")
    # The actual normalisation the id depends on still happens.
    assert extractor.deterministic_id("./a.py") == extractor.deterministic_id("a.py")
    assert extractor.deterministic_id("A.PY") == extractor.deterministic_id("a.py")
