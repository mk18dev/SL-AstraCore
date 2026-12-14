"""Rebuilding the skipped files of an incremental run, and why it is load-bearing.

An incremental index re-parses only the files whose fingerprint changed; the
rest come back from storage. That rebuild is the only thing keeping the import
edges of an untouched file alive, because the edge writer prunes edges it did
not see in this run's parse results. If the rebuild quietly returns nothing,
the graph starts reporting fewer imports than the source has, and nothing
raises - it just answers questions off a graph that forgot.

The rest of the file covers the shapes a stored row can arrive in: a role
string written by an older build, a path the manifest kept but the graph no
longer has, and a dependency recorded without a target module.
"""

import pytest

from astra.ir.models import (
    EdgeType,
    FileRole,
    IRDependency,
    IRNode,
    IREdge,
    NodeType,
)
from astra.runtime.orchestrator import RuntimeOrchestrator
from astra.runtime.reconstruction import reconstruct_parse_results
from astra.storage.backend import StorageProvider


def _edge_pairs(db_path: str) -> set[tuple[str, str, str]]:
    storage = StorageProvider(backend="duckdb", db_path=db_path).create()
    storage.connect()
    try:
        return {
            (
                edge.from_node.replace("\\", "/").rsplit("/", 1)[-1],
                edge.to_node.replace("\\", "/").rsplit("/", 1)[-1],
                edge.type.name,
            )
            for edge in storage.get_all_edges()
        }
    finally:
        storage.close()


@pytest.fixture
def importing_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("from b import h\n\ndef f():\n    return h()\n", encoding="utf-8")
    (repo / "b.py").write_text("def h():\n    return 1\n", encoding="utf-8")
    (repo / "c.py").write_text("VALUE = 1\n", encoding="utf-8")
    runtime = RuntimeOrchestrator(metadata_db_path=str(tmp_path / "state" / "runtime.db"))
    runtime.register_repo(str(repo))
    record = runtime.index_repo(str(repo))
    return repo, runtime, record


def test_a_skipped_files_import_edge_survives_the_incremental_run(importing_repo):
    repo, runtime, record = importing_repo
    assert ("a.py", "b.py", "IMPORTS") in _edge_pairs(record.db_path)

    # Only b.py changes, so a.py is skipped and comes back from the graph.
    (repo / "b.py").write_text("def h():\n    return 2\n", encoding="utf-8")
    updated = runtime.index_repo(str(repo))

    assert "incremental: 1 of 3 files changed" in updated.warnings
    assert ("a.py", "b.py", "IMPORTS") in _edge_pairs(record.db_path), (
        "the import of an unchanged file vanished because its parse result was not rebuilt"
    )


def test_without_the_rebuild_that_edge_is_lost(importing_repo, monkeypatch):
    """The counterfactual that makes the test above worth something.

    With the rebuild stubbed out the edge disappears and nothing reports it, so
    the survival asserted above is the rebuild's doing, not an incidental.
    """
    repo, runtime, record = importing_repo
    monkeypatch.setattr(runtime, "_reconstruct_for_resolution", lambda storage, paths: [])

    (repo / "b.py").write_text("def h():\n    return 2\n", encoding="utf-8")
    runtime.index_repo(str(repo))

    assert ("a.py", "b.py", "IMPORTS") not in _edge_pairs(record.db_path)


def _storage_with(rows, edges=()) -> StorageProvider:
    storage = StorageProvider(backend="duckdb", db_path=":memory:").create()
    storage.connect()
    storage.add_nodes(list(rows))
    if edges:
        storage.add_edges(list(edges))
    return storage


def _file_row(node_id: str, **metadata) -> IRNode:
    return IRNode(id=node_id, type=NodeType.FILE, name=node_id, source="", metadata=dict(metadata))


def _belongs_to(symbol_id: str, file_id: str) -> IREdge:
    return IREdge(from_node=symbol_id, to_node=file_id, type=EdgeType.BELONGS_TO)


def test_no_skipped_paths_asks_storage_nothing():
    """A full run skips nothing, so the rebuild must not touch the graph."""

    class ExplodingStorage:
        def get_all_nodes(self):
            raise AssertionError("a full run must not read the graph to rebuild nothing")

        def get_all_edges(self):
            raise AssertionError("a full run must not read the graph to rebuild nothing")

    assert reconstruct_parse_results(ExplodingStorage(), []) == []


def test_a_path_the_graph_does_not_know_is_skipped_not_fatal():
    storage = _storage_with([_file_row("file:a.py", file_path="a.py", language="python")])
    try:
        rebuilt = reconstruct_parse_results(storage, ["a.py", "gone.py"])
    finally:
        storage.close()

    assert [result.file_path for result in rebuilt] == ["a.py"]


def test_an_unrecognised_stored_role_falls_back_to_unknown():
    storage = _storage_with([_file_row("file:a.py", file_path="a.py", role="generated")])
    try:
        (result,) = reconstruct_parse_results(storage, ["a.py"])
    finally:
        storage.close()

    assert result.file_node is not None
    assert result.file_node.role is FileRole.UNKNOWN


def test_a_stored_role_is_read_back_by_name():
    storage = _storage_with([_file_row("file:a.py", file_path="a.py", role="ENTRYPOINT")])
    try:
        (result,) = reconstruct_parse_results(storage, ["a.py"])
    finally:
        storage.close()

    assert result.file_node.role is FileRole.ENTRYPOINT


def test_a_recorded_dependency_becomes_a_typed_dependency():
    storage = _storage_with(
        [
            _file_row(
                "file:a.py",
                file_path="a.py",
                language="python",
                dependencies=[
                    {"target_module": "b", "kind": "import", "line": 1, "level": 0},
                    {"target_module": "", "kind": "import", "line": 9, "level": 0},
                ],
            )
        ]
    )
    try:
        (result,) = reconstruct_parse_results(storage, ["a.py"])
    finally:
        storage.close()

    assert result.dependencies == (IRDependency(source_file="a.py", target_module="b", kind="import", line=1, level=0),)


def test_the_file_path_falls_back_to_the_node_id():
    storage = _storage_with([_file_row("file:a.py")])
    try:
        (result,) = reconstruct_parse_results(storage, ["a.py"])
    finally:
        storage.close()

    assert result.file_path == "a.py"
    assert result.file_node.language == ""
