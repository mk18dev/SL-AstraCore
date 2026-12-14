"""Adopting the shipped graph snapshot: the step after `restore` succeeds.

`test_dashboard_deferred_index.py` replaces `adopt_snapshot` with a stub and
`test_runtime_snapshot.py` stops at `restore`. So the code that turns a copied
database into an active repository record had never executed in any test: if it
stopped marking the record active, or stopped loading the manifest, the only
symptom would be production quietly re-indexing a tree it already had.

These tests run the real pipeline end to end on a two-file repository: build a
snapshot, restore it the way a cold hosted instance does, adopt it, and check
what the record now promises.
"""

from __future__ import annotations

import os

from astra.runtime import snapshot
from astra.runtime.models import RepoStatus
from astra.runtime.orchestrator import RuntimeOrchestrator
from astra.storage.backend import StorageProvider

FILES = {
    "a.py": "from b import h\n\ndef f():\n    return h()\n",
    "b.py": "def h():\n    return 1\n",
}


def _repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    for name, text in FILES.items():
        (root / name).write_text(text, encoding="utf-8")
    return root


def _runtime(tmp_path) -> RuntimeOrchestrator:
    return RuntimeOrchestrator(metadata_db_path=str(tmp_path / "state" / "runtime.db"))


def _build(repo, tmp_path) -> dict:
    return snapshot.build_snapshot(repo, tmp_path / snapshot.SNAPSHOT_DIR)


def _adopted(tmp_path):
    """A registered repo whose database is the shipped snapshot, adopted."""
    repo = _repo(tmp_path)
    _build(repo, tmp_path)
    runtime = _runtime(tmp_path)
    record = runtime.register_repo(str(repo), backend="sqlite")
    counts = snapshot.restore(str(tmp_path), record.root_path, record.db_path, record.storage_backend)
    assert counts is not None, "the snapshot built a moment ago was not restorable"
    adopted = runtime.adopt_snapshot(record.root_path, **counts)
    return runtime, adopted, counts, repo


def _node_count(db_path: str) -> int:
    storage = StorageProvider(backend="sqlite", db_path=db_path).create()
    storage.connect()
    try:
        return storage.node_count()
    finally:
        storage.close()


def _incremental_lines(record) -> list[str]:
    return [warning for warning in record.warnings if warning.startswith("incremental:")]


def test_an_adopted_snapshot_is_active_with_the_counts_it_restored(tmp_path):
    _runtime, adopted, counts, _repo = _adopted(tmp_path)

    assert adopted.status is RepoStatus.ACTIVE
    assert adopted.error is None
    assert adopted.node_count == counts["node_count"]
    assert adopted.edge_count == counts["edge_count"]
    assert adopted.file_count == counts["file_count"]
    assert adopted.last_indexed, "an active record without a timestamp reads as never indexed"
    assert _node_count(adopted.db_path) == counts["node_count"], "the record describes a graph that is not there"


def test_the_first_refresh_after_adoption_is_incremental(tmp_path):
    """The manifest is loaded, not rescanned, so the next run can skip the files.

    Without it every cold instance would rebuild the graph it just adopted,
    which is the cost the snapshot exists to avoid.
    """
    runtime, adopted, _counts, repo = _adopted(tmp_path)

    refreshed = runtime.index_repo(str(repo))

    assert refreshed.status is RepoStatus.ACTIVE, refreshed.error
    assert _incremental_lines(refreshed) == ["incremental: 0 of 2 files changed"], (
        "adoption did not hand the manifest over, so the refresh rescanned everything"
    )


def test_adoption_drops_caches_that_describe_the_previous_graph(tmp_path):
    repo = _repo(tmp_path)
    _build(repo, tmp_path)
    runtime = _runtime(tmp_path)
    record = runtime.register_repo(str(repo), backend="sqlite")
    runtime._graph_cache[record.root_path] = ("stale",)
    runtime._document_frequency[record.root_path] = {"stale": 1}

    counts = snapshot.restore(str(tmp_path), record.root_path, record.db_path, record.storage_backend)
    assert counts is not None
    runtime.adopt_snapshot(record.root_path, **counts)

    assert record.root_path not in runtime._graph_cache
    assert record.root_path not in runtime._document_frequency


def test_a_snapshot_built_for_a_different_tree_is_not_adopted(tmp_path):
    """The refusal path, from the caller's side: no counts, no adoption, no exception."""
    repo = _repo(tmp_path)
    _build(repo, tmp_path)
    runtime = _runtime(tmp_path)
    record = runtime.register_repo(str(repo), backend="sqlite")
    (repo / "b.py").write_text("def h():\n    return 99\n", encoding="utf-8")

    counts = snapshot.restore(str(tmp_path), record.root_path, record.db_path, record.storage_backend)

    assert counts is None
    assert not os.path.exists(record.db_path), "a rejected snapshot must not leave a database at the live path"
