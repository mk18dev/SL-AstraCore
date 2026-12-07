"""Repository lifecycle: the durable registry and its failure tolerances.

A repo list that lives only in memory forced a full re-index on every process.
The registry is now durable, so the interesting behaviour is what happens when
it is missing, stale, or cannot be written.
"""

from __future__ import annotations

import pytest

from astra.runtime import orchestrator as orchestrator_module
from astra.runtime.models import RepoRecord, RepoStatus
from astra.runtime.orchestrator import RuntimeOrchestrator
from astra.runtime.repo_registry import RepoRegistry


def db_path(tmp_path):
    return str(tmp_path / "meta" / "runtime.db")


def a_repo(tmp_path, name="repo"):
    root = tmp_path / name
    root.mkdir(parents=True, exist_ok=True)
    return root


def record_for(root, status=RepoStatus.ACTIVE, db="graph.db"):
    return RepoRecord(
        root_path=str(root),
        name=root.name,
        storage_backend="duckdb",
        db_path=str(root / db),
        status=status,
        last_indexed="2026-01-01",
    )


# ── a registry that cannot be opened ──────────────────────────────────────


def test_a_broken_registry_does_not_stop_the_orchestrator(tmp_path, monkeypatch):
    def broken(_path):
        raise RuntimeError("cannot open database")

    monkeypatch.setattr(orchestrator_module, "RepoRegistry", broken)
    orch = RuntimeOrchestrator(metadata_db_path=db_path(tmp_path))

    assert orch._registry is None
    assert orch.list_repos() == []
    # Persisting without a registry is a no-op, not an error.
    orch._persist(record_for(a_repo(tmp_path)))


def test_a_failing_upsert_is_only_a_warning(tmp_path, monkeypatch):
    orch = RuntimeOrchestrator(metadata_db_path=db_path(tmp_path))

    def fail(_record):
        raise RuntimeError("disk full")

    monkeypatch.setattr(orch._registry, "upsert", fail)
    orch._persist(record_for(a_repo(tmp_path)))
    assert orch.list_repos() == []


# ── restore ───────────────────────────────────────────────────────────────


def test_records_are_restored_in_a_new_process(tmp_path):
    root = a_repo(tmp_path)
    first = RuntimeOrchestrator(metadata_db_path=db_path(tmp_path))
    first._persist(record_for(root))

    second = RuntimeOrchestrator(metadata_db_path=db_path(tmp_path))
    restored = second.get_repo(str(root))
    assert restored is not None
    assert restored.name == "repo"


def test_a_record_whose_directory_is_gone_is_not_restored(tmp_path):
    root = a_repo(tmp_path)
    registry = RepoRegistry(db_path(tmp_path))
    registry.upsert(record_for(root))
    (root / "graph.db").write_text("x", encoding="utf-8")

    root.rmdir() if not any(root.iterdir()) else None
    import shutil

    shutil.rmtree(root)

    orch = RuntimeOrchestrator(metadata_db_path=db_path(tmp_path))
    assert orch.list_repos() == []


def test_an_active_record_without_its_database_becomes_registered(tmp_path):
    root = a_repo(tmp_path)
    registry = RepoRegistry(db_path(tmp_path))
    registry.upsert(record_for(root))  # db file does not exist

    orch = RuntimeOrchestrator(metadata_db_path=db_path(tmp_path))
    restored = orch.get_repo(str(root))
    assert restored is not None
    assert restored.status == RepoStatus.REGISTERED


# ── lookups ───────────────────────────────────────────────────────────────


def test_an_unknown_repository_is_a_value_error(tmp_path):
    orch = RuntimeOrchestrator(metadata_db_path=db_path(tmp_path))
    with pytest.raises(ValueError, match="not registered"):
        orch.query_context(str(tmp_path / "nowhere"), seed_node_ids=[], query_intent="x")


def test_a_repository_that_never_became_active_is_refused(tmp_path, monkeypatch):
    root = a_repo(tmp_path)
    orch = RuntimeOrchestrator(metadata_db_path=db_path(tmp_path))
    orch.register_repo(str(root))
    # Simulate an index that ended without activating the record.
    monkeypatch.setattr(orch, "index_repo", lambda _path: orch.get_repo(str(root)))
    with pytest.raises(RuntimeError, match="not active"):
        orch.query_context(str(root), seed_node_ids=[], query_intent="x")


def test_a_failed_index_is_recorded_not_raised(tmp_path, monkeypatch):
    root = a_repo(tmp_path)
    orch = RuntimeOrchestrator(metadata_db_path=db_path(tmp_path))
    orch.register_repo(str(root))

    def explode(*_args, **_kwargs):
        raise RuntimeError("scan exploded")

    monkeypatch.setattr("astra.scanner.filesystem_walker.FilesystemWalker.walk", explode)
    record = orch.index_repo(str(root))
    assert record.status == RepoStatus.FAILED
    assert record.error == "RuntimeError: scan exploded"


def test_a_repository_can_be_removed(tmp_path):
    root = a_repo(tmp_path)
    orch = RuntimeOrchestrator(metadata_db_path=db_path(tmp_path))
    orch.register_repo(str(root))

    assert orch.remove_repo(str(root)) is True
    assert orch.get_repo(str(root)) is None
    assert orch.remove_repo(str(root)) is False


def test_the_parser_registry_is_visible_for_status_reports(tmp_path):
    orch = RuntimeOrchestrator(metadata_db_path=db_path(tmp_path))
    assert "python" in orch.parser_registry.supported_languages()
