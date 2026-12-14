"""The deploy-time graph snapshot: build it, validate it, adopt it.

The snapshot is what lets a cold hosted instance answer its first data request
from a committed database instead of re-scanning the tree. The parts that can
silently rot are the fingerprint (must ignore nothing the walker would index),
the path relocation (a CI checkout's absolute ids must become the live root's),
and the refusal path (a snapshot that does not match must never fail a request).

The end-to-end tests build a real snapshot of a two-file repository and restore
it from a different absolute root, which is the deployment shape.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
from pathlib import Path

import pytest

from astra.runtime import snapshot as snap
from astra.runtime.snapshot import (
    DB_NAME,
    FINGERPRINT_NAME,
    MANIFEST_NAME,
    SCHEMA_VERSION,
    _copy_atomic,
    _count_file_nodes,
    _manifest_entries,
    _relocate,
    _relocate_manifest,
    _shift,
    _shift_json,
    build_snapshot,
    describe_mismatch,
    main,
    matches,
    restore,
    tree_fingerprint,
)

IGNORE = "deploy/\n"


def make_repo(tmp_path: Path, *, ignored_out: bool = True) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    if ignored_out:
        (repo / ".astraignore").write_text(IGNORE, encoding="utf-8")
    (repo / "app.py").write_text("def main():\n    return 1\n", encoding="utf-8")
    (repo / "util.py").write_text("def helper():\n    return 2\n", encoding="utf-8")
    return repo


def clone_tree(source: Path, destination: Path, *, skip: str = "deploy") -> Path:
    """The same files at a different absolute path: what a deploy checkout is."""
    destination.mkdir()
    for entry in source.iterdir():
        if entry.name == skip:
            continue
        shutil.copy2(entry, destination / entry.name)
    return destination


def graph_database(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(str(path))
    connection.execute("CREATE TABLE IF NOT EXISTS graph_nodes (id TEXT PRIMARY KEY, metadata TEXT)")
    connection.execute(
        "CREATE TABLE IF NOT EXISTS graph_edges (from_node TEXT, to_node TEXT, type TEXT, metadata TEXT)"
    )
    return connection


# ── fingerprints ───────────────────────────────────────────────────────────


def test_the_fingerprint_counts_and_hashes_the_sorted_relative_files(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "secret.py").write_text("x = 1\n", encoding="utf-8")
    (repo / ".astraignore").write_text(IGNORE + "secret.py\n", encoding="utf-8")

    fingerprint = tree_fingerprint(repo)

    assert fingerprint["schema"] == SCHEMA_VERSION
    assert fingerprint["tool"] == snap.tool_version()
    assert [entry[0] for entry in fingerprint["files"]] == ["app.py", "util.py"]
    assert fingerprint["count"] == 2
    assert all(entry[1] > 0 for entry in fingerprint["files"])
    assert len(fingerprint["sha256"]) == 64

    again = tree_fingerprint(repo)
    assert again["sha256"] == fingerprint["sha256"], "the fingerprint is stable across walks"


def test_a_file_that_vanishes_mid_walk_is_not_part_of_the_fingerprint(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    real_getsize = os.path.getsize

    def flaky(path):
        if os.path.basename(str(path)) == "util.py":
            raise OSError("file removed while walking")
        return real_getsize(path)

    monkeypatch.setattr(snap.os.path, "getsize", flaky)

    fingerprint = tree_fingerprint(repo)

    assert [entry[0] for entry in fingerprint["files"]] == ["app.py"]
    assert fingerprint["count"] == 1


@pytest.mark.parametrize(
    "mutation",
    [
        lambda stored: "not a dict",
        lambda stored: dict(stored, schema=SCHEMA_VERSION + 1),
        lambda stored: dict(stored, tool="0.0.0"),
        lambda stored: dict(stored, count=stored["count"] + 1),
        lambda stored: dict(stored, sha256="0" * 64),
        lambda stored: dict(stored, files=[]),
    ],
)
def test_a_stored_fingerprint_that_describes_another_tree_is_rejected(tmp_path, mutation):
    current = tree_fingerprint(make_repo(tmp_path))

    assert matches(mutation(dict(current)), current) is False


def test_a_matching_fingerprint_is_adopted_despite_a_different_absolute_root(tmp_path):
    current = tree_fingerprint(make_repo(tmp_path))
    stored = dict(current, root=str(tmp_path / "somewhere-else"))

    assert matches(stored, current) is True


def test_a_refusal_names_the_file_that_changed(tmp_path):
    """A silent fallback to the scan is invisible in production; the log is not."""
    repo = make_repo(tmp_path)
    current = tree_fingerprint(repo)
    (repo / "app.py").write_text("def main():\n    return 9999999\n", encoding="utf-8")
    after = tree_fingerprint(repo)

    reason = describe_mismatch(current, after)

    assert "app.py" in reason
    assert "size changed" in reason


def test_a_refusal_names_a_tool_or_count_change(tmp_path):
    current = tree_fingerprint(make_repo(tmp_path))

    assert "tool" in describe_mismatch(dict(current, tool="0.0.0-old"), current)
    assert "count" in describe_mismatch(dict(current, count=1), current)
    assert "object" in describe_mismatch(None, current)


def test_a_matching_pair_is_not_described_as_a_digest_mismatch(tmp_path):
    """This used to print "the digest differs" for two identical fingerprints.

    `matches()` returned True while the diagnostic claimed a mismatch, which sent
    a deploy-looking-for-a-bug in the wrong direction.
    """
    current = tree_fingerprint(make_repo(tmp_path))

    reason = describe_mismatch(current, current)

    assert "digest differs" not in reason
    assert reason == "no mismatch: this fingerprint describes the tree"

    tampered = dict(current, sha256="0" * 64)
    assert "digest differs" in describe_mismatch(tampered, current)


def test_a_refusal_names_a_schema_change_and_a_different_file_set(tmp_path):
    current = tree_fingerprint(make_repo(tmp_path))

    assert "schema" in describe_mismatch(dict(current, schema=SCHEMA_VERSION + 1), current)

    # Same count, so the count check cannot be what refuses it: one file became
    # another, which is exactly the case a deploy sees after a rename.
    swapped = [[f"other-{index}.py", size] for index, (_, size) in enumerate(current["files"])]
    reason = describe_mismatch(dict(current, files=swapped), current)

    assert reason.startswith("missing="), reason
    assert "app.py" in reason


def test_a_reordered_fingerprint_is_named_as_an_order_problem(tmp_path):
    current = tree_fingerprint(make_repo(tmp_path))

    reason = describe_mismatch(dict(current, files=list(reversed(current["files"]))), current)

    assert reason == "the entries match the digest but are recorded in a different order"


def test_the_fingerprint_ignores_the_files_the_host_changes():
    """Vercel adds a pyproject.toml and drops the web lockfile on upload.

    Both were real differences between the staged tree and `/var/task`, and the
    size comparison refused the snapshot because of them. Neither file is worth
    analysing, so both sides of the comparison skip them.
    """
    root = Path(__file__).resolve().parents[1]
    entries = {path for path, _size in tree_fingerprint(root)["files"]}

    assert "pyproject.toml" not in entries
    assert "web/package-lock.json" not in entries
    assert "vercel.json" not in entries


# ── path relocation ────────────────────────────────────────────────────────


def test_a_path_under_the_build_root_is_rejoined_under_the_live_root():
    build = r"C:\ci\work\tree"
    live = r"C:\srv\task"

    moved = _shift(f"file:{build}/astra/app.py", build, live)

    assert moved == "file:" + os.path.join(live, "astra", "app.py")


def test_a_path_that_does_not_contain_the_build_root_is_left_alone():
    assert _shift("/usr/lib/python/os.py", r"C:\ci\tree", r"C:\srv\task") == "/usr/lib/python/os.py"


def test_a_symbol_suffix_survives_the_relocation():
    build = r"C:\ci\tree"
    live = r"C:\srv\task"

    moved = _shift(f"file:{build}\\app.py::symbol:main:3", build, live)

    assert moved.endswith(os.path.join("app.py") + "::symbol:main:3")
    assert moved.startswith(f"file:{live}")


def test_a_path_that_is_only_the_root_loses_its_trailing_separator():
    build = r"C:\ci\tree"
    live = r"C:\srv\task"

    assert _shift(f"file:{build}", build, live) == f"file:{live}"


def test_a_backslashed_root_is_matched_against_a_forward_slashed_value():
    build = r"C:\ci\tree"
    live = r"C:\srv\task"

    moved = _shift("file:C:/ci/tree/pkg/mod.py", build, live)

    assert moved.startswith(f"file:{live}")
    assert moved.endswith(os.path.join("pkg", "mod.py"))


def test_json_metadata_is_shifted_recursively_and_odd_blobs_are_kept():
    build = r"C:\ci\tree"
    live = r"C:\srv\task"
    blob = json.dumps(
        {
            "file_path": f"{build}\\app.py",
            "locations": [f"{build}\\util.py"],
            "nested": {"note": f"{build}\\app.py", "count": 2},
        }
    )

    rewritten = _shift_json(blob, build, live)
    assert rewritten is not None
    shifted = json.loads(rewritten)

    assert shifted["file_path"].startswith(live)
    assert shifted["locations"][0].startswith(live)
    assert shifted["nested"]["note"].startswith(live)
    assert shifted["nested"]["count"] == 2
    assert _shift_json(None, build, live) is None
    assert _shift_json("not json{", build, live) == "not json{"


# ── relocation in the database ─────────────────────────────────────────────


def _seeded_database(path: Path, build: str) -> None:
    connection = graph_database(path)
    connection.execute(
        "INSERT INTO graph_nodes VALUES (?, ?)",
        (f"file:{build}\\app.py", json.dumps({"file_path": f"{build}\\app.py"})),
    )
    connection.execute(
        "INSERT INTO graph_nodes VALUES (?, ?)",
        (f"file:{build}\\app.py::symbol:main:2", None),
    )
    connection.execute(
        "INSERT INTO graph_edges VALUES (?, ?, ?, ?)",
        (
            f"file:{build}\\app.py::symbol:main:2",
            f"file:{build}\\util.py",
            "imports",
            json.dumps({"file_path": f"{build}\\util.py"}),
        ),
    )
    connection.commit()
    connection.close()


def test_relocating_the_database_rewrites_ids_edges_and_metadata(tmp_path):
    build = str(tmp_path / "build")
    live = str(tmp_path / "live")
    path = tmp_path / "graph.db"
    _seeded_database(path, build)

    moved = _relocate(path, build, live)

    assert moved == 2
    connection = sqlite3.connect(str(path))
    try:
        ids = sorted(row[0] for row in connection.execute("SELECT id FROM graph_nodes"))
        edge = connection.execute("SELECT from_node, to_node FROM graph_edges").fetchone()
        metadata = connection.execute("SELECT metadata FROM graph_nodes WHERE id LIKE '%app.py'").fetchone()[0]
    finally:
        connection.close()

    assert all(startswith.startswith("file:" + live) for startswith in ids)
    assert ids[1].endswith("::symbol:main:2")
    assert edge[0].startswith(f"file:{live}")
    assert edge[1].startswith(f"file:{live}")
    assert json.loads(metadata)["file_path"].startswith(live)


def test_relocating_without_a_build_root_or_with_the_same_root_is_a_no_op(tmp_path):
    build = str(tmp_path / "same")
    path = tmp_path / "graph.db"
    _seeded_database(path, build)

    assert _relocate(path, None, "elsewhere") == 0
    assert _relocate(path, build, build) == 0


def test_the_manifest_keys_are_rejoined_to_the_live_root(tmp_path):
    build = str(tmp_path / "build")
    live = str(tmp_path / "live")
    sidecar = tmp_path / "graph.db.manifest.json"
    sidecar.write_text(
        json.dumps({"version": 1, "files": {f"{build}\\app.py": {"size": 27, "sha256": "x"}}}),
        encoding="utf-8",
    )

    _relocate_manifest(sidecar, build, live)

    files = json.loads(sidecar.read_text(encoding="utf-8"))["files"]
    assert list(files) == [os.path.join(live, "app.py")]
    assert files[list(files)[0]]["size"] == 27


def test_the_manifest_relocation_keeps_files_it_cannot_understand(tmp_path):
    build = str(tmp_path / "build")
    sidecar = tmp_path / "graph.db.manifest.json"
    original = {"version": 1, "files": ["not-a-dict"]}
    sidecar.write_text(json.dumps(original), encoding="utf-8")

    _relocate_manifest(sidecar, None, "live")
    assert json.loads(sidecar.read_text(encoding="utf-8")) == original

    _relocate_manifest(sidecar, build, build)
    assert json.loads(sidecar.read_text(encoding="utf-8")) == original

    _relocate_manifest(sidecar, build, "live")
    assert json.loads(sidecar.read_text(encoding="utf-8")) == original

    _relocate_manifest(tmp_path / "absent.json", build, "live")


def test_the_manifest_entries_are_read_sorted_and_bad_sidecars_are_empty(tmp_path):
    sidecar = tmp_path / "graph.db.manifest.json"
    sidecar.write_text(json.dumps({"files": {"b.py": {}, "a.py": {}}}), encoding="utf-8")
    assert _manifest_entries(tmp_path / "graph.db") == ["a.py", "b.py"]

    sidecar.write_text(json.dumps(["not", "a", "dict"]), encoding="utf-8")
    assert _manifest_entries(tmp_path / "graph.db") == []

    sidecar.write_text("{broken", encoding="utf-8")
    assert _manifest_entries(tmp_path / "graph.db") == []

    sidecar.unlink()
    assert _manifest_entries(tmp_path / "graph.db") == []


def test_the_file_count_falls_back_to_the_graph_nodes(tmp_path):
    build = str(tmp_path / "build")
    path = tmp_path / "graph.db"
    _seeded_database(path, build)

    assert _count_file_nodes(path) == 1, "a symbol id is not a file"
    assert _count_file_nodes(tmp_path / "absent.db") == 0

    empty = tmp_path / "empty.db"
    sqlite3.connect(str(empty)).close()
    assert _count_file_nodes(empty) == 0, "a database without the graph table has no files"


# ── atomic copy ────────────────────────────────────────────────────────────


def test_an_atomic_copy_replaces_the_destination(tmp_path):
    source = tmp_path / "source.bin"
    source.write_bytes(b"payload")
    destination = tmp_path / "nested" / "graph.db"

    _copy_atomic(source, destination)

    assert destination.read_bytes() == b"payload"
    assert list(destination.parent.iterdir()) == [destination], "the temporary name is not left behind"


def test_a_failed_atomic_copy_removes_its_temporary_file(tmp_path, monkeypatch):
    source = tmp_path / "source.bin"
    source.write_bytes(b"payload")

    def refuse(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(snap.shutil, "copyfile", refuse)

    with pytest.raises(OSError, match="disk full"):
        _copy_atomic(source, tmp_path / "out" / "graph.db")

    assert not (tmp_path / "out" / "graph.db").exists()
    assert list((tmp_path / "out").iterdir()) == []


def test_a_cleanup_that_cannot_unlink_still_reports_the_original_failure(tmp_path, monkeypatch):
    source = tmp_path / "source.bin"
    source.write_bytes(b"payload")

    def refuse(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(snap.shutil, "copyfile", refuse)
    monkeypatch.setattr(snap.os, "unlink", refuse)

    with pytest.raises(OSError, match="disk full"):
        _copy_atomic(source, tmp_path / "out" / "graph.db")

    # The temporary file could not be removed; pytest owns tmp_path and will.
    assert list((tmp_path / "out").iterdir()), "the undelatable temporary file is all that is left"


def test_removing_a_file_that_is_already_gone_does_not_sleep(tmp_path, monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(snap.time, "sleep", sleeps.append)

    snap._remove(tmp_path / "absent.db")

    assert sleeps == []


def test_removing_a_file_windows_still_holds_retries_then_gives_up(tmp_path, monkeypatch):
    """Windows releases the handle a moment after the writer closes it."""
    leftover = tmp_path / "locked.db"
    leftover.write_bytes(b"payload")
    attempts: list[float] = []
    sleeps: list[float] = []

    def locked(_path):
        attempts.append(1)
        raise PermissionError("still open")

    monkeypatch.setattr(Path, "unlink", locked)
    monkeypatch.setattr(snap.time, "sleep", sleeps.append)

    snap._remove(leftover)

    assert len(attempts) == 5, "it keeps trying, at 50 ms apart"
    assert len(sleeps) == 5
    assert leftover.exists()


# ── end to end ─────────────────────────────────────────────────────────────


def test_a_built_snapshot_is_restored_into_a_different_root(tmp_path):
    repo = make_repo(tmp_path)
    out = repo / "deploy"

    summary = build_snapshot(repo, out)

    assert summary["nodes"] > 0
    assert summary["files"] == 2
    assert summary["db_bytes"] > 0
    assert summary["manifest_bytes"] > 0
    assert summary["fingerprint_bytes"] > 0
    for name in (DB_NAME, MANIFEST_NAME, FINGERPRINT_NAME):
        assert (out / name).is_file()

    fingerprint = json.loads((out / FINGERPRINT_NAME).read_text(encoding="utf-8"))
    assert fingerprint["root"] == str(repo.resolve())
    assert fingerprint["files"] == [[entry[0], entry[1]] for entry in tree_fingerprint(repo)["files"]]

    live = clone_tree(repo, tmp_path / "live")
    destination = tmp_path / "home" / "graph.db"

    restored = restore(repo, str(live), str(destination))

    assert restored == {
        "node_count": summary["nodes"],
        "edge_count": summary["edges"],
        "file_count": 2,
    }
    assert destination.is_file()
    assert Path(f"{destination}.manifest.json").is_file()

    connection = sqlite3.connect(str(destination))
    try:
        ids = [row[0] for row in connection.execute("SELECT id FROM graph_nodes WHERE id LIKE 'file:%'")]
    finally:
        connection.close()
    assert ids, "the restored graph keeps its file nodes"
    assert all(str(live) in node_id for node_id in ids), "ids point at the live root, not the build root"


def test_a_build_into_a_directory_the_tree_does_not_ignore_is_refused(tmp_path):
    repo = make_repo(tmp_path, ignored_out=False)

    with pytest.raises(RuntimeError, match="is not ignored"):
        build_snapshot(repo, repo / "deploy")


def test_restore_falls_back_when_the_snapshot_does_not_match_the_tree(tmp_path):
    repo = make_repo(tmp_path)
    build_snapshot(repo, repo / "deploy")
    live = clone_tree(repo, tmp_path / "live")
    (live / "app.py").write_text("def main():\n    return 999\n", encoding="utf-8")

    destination = tmp_path / "home" / "graph.db"

    assert restore(repo, str(live), str(destination)) is None
    assert not destination.exists(), "a rejected snapshot must not leave a database behind"


@pytest.mark.parametrize("missing", [FINGERPRINT_NAME, DB_NAME])
def test_restore_falls_back_when_a_snapshot_file_is_missing(tmp_path, missing):
    repo = make_repo(tmp_path)
    build_snapshot(repo, repo / "deploy")
    (repo / "deploy" / missing).unlink()
    live = clone_tree(repo, tmp_path / "live")

    assert restore(repo, str(live), str(tmp_path / "home" / "graph.db")) is None


def test_restore_only_adopts_the_sqlite_backend(tmp_path):
    repo = make_repo(tmp_path)

    assert restore(repo, str(repo), str(tmp_path / "graph.db"), backend="duckdb") is None


def test_a_corrupt_snapshot_is_reported_as_no_snapshot(tmp_path):
    repo = make_repo(tmp_path)
    build_snapshot(repo, repo / "deploy")
    (repo / "deploy" / DB_NAME).write_bytes(b"not a database")
    live = clone_tree(repo, tmp_path / "live")
    destination = tmp_path / "home" / "graph.db"

    assert restore(repo, str(live), str(destination)) is None
    assert not destination.exists()
    assert not Path(f"{destination}.manifest.json").exists()


def test_a_restore_whose_relocation_fails_leaves_no_copy_behind(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    build_snapshot(repo, repo / "deploy")
    live = clone_tree(repo, tmp_path / "live")
    destination = tmp_path / "home" / "graph.db"

    def locked(*_args, **_kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(snap, "_relocate", locked)

    assert restore(repo, str(live), str(destination)) is None
    assert not destination.exists(), "a copy the fallback index cannot use must not stay"
    assert not Path(f"{destination}.manifest.json").exists()


def test_a_snapshot_with_no_nodes_is_refused_and_leaves_no_copy(tmp_path):
    """An empty copy beside a valid manifest would make the fallback skip every file."""
    repo = make_repo(tmp_path)
    build_snapshot(repo, repo / "deploy")
    connection = sqlite3.connect(str(repo / "deploy" / DB_NAME))
    try:
        with connection:
            connection.execute("DELETE FROM graph_nodes")
            connection.execute("DELETE FROM graph_edges")
    finally:
        connection.close()
    live = clone_tree(repo, tmp_path / "live")
    destination = tmp_path / "home" / "graph.db"

    assert restore(repo, str(live), str(destination)) is None
    assert not destination.exists()
    assert not Path(f"{destination}.manifest.json").exists()


def test_a_snapshot_shipped_without_its_manifest_is_still_adopted(tmp_path):
    repo = make_repo(tmp_path)
    summary = build_snapshot(repo, repo / "deploy")
    (repo / "deploy" / MANIFEST_NAME).unlink()
    live = clone_tree(repo, tmp_path / "live")
    destination = tmp_path / "home" / "graph.db"

    restored = restore(repo, str(live), str(destination))

    assert restored == {
        "node_count": summary["nodes"],
        "edge_count": summary["edges"],
        "file_count": 2,
    }
    assert not Path(f"{destination}.manifest.json").exists(), "no sidecar is invented"


# ── build failures ─────────────────────────────────────────────────────────


def fake_orchestrator(record):
    """A stand-in whose index result is chosen by the test."""

    class FakeOrchestrator:
        def __init__(self, metadata_db_path):
            self.metadata_db_path = metadata_db_path

        def register_repo(self, *args, **kwargs):
            return record

        def index_repo(self, *args, **kwargs):
            return record

        @staticmethod
        def _manifest_path(db_path):
            return f"{db_path}.manifest.json"

    return FakeOrchestrator


def test_a_build_that_did_not_finish_indexing_reports_the_reason(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import astra.runtime.models as models
    import astra.runtime.orchestrator as orchestrator_module

    record = SimpleNamespace(
        status=models.RepoStatus.FAILED,
        error="parser exploded",
        db_path="",
        node_count=0,
        edge_count=0,
        file_count=0,
    )
    monkeypatch.setattr(orchestrator_module, "RuntimeOrchestrator", fake_orchestrator(record))
    repo = make_repo(tmp_path)

    with pytest.raises(RuntimeError, match="snapshot index failed: parser exploded"):
        build_snapshot(repo, repo / "deploy")


def test_a_build_that_wrote_no_database_reports_it(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import astra.runtime.models as models
    import astra.runtime.orchestrator as orchestrator_module

    record = SimpleNamespace(
        status=models.RepoStatus.ACTIVE,
        error=None,
        db_path=str(tmp_path / "absent.db"),
        node_count=1,
        edge_count=0,
        file_count=1,
    )
    monkeypatch.setattr(orchestrator_module, "RuntimeOrchestrator", fake_orchestrator(record))
    repo = make_repo(tmp_path)

    with pytest.raises(RuntimeError, match="produced no database"):
        build_snapshot(repo, repo / "deploy")


def test_a_build_without_a_manifest_ships_no_sidecar(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import astra.runtime.models as models
    import astra.runtime.orchestrator as orchestrator_module

    database = tmp_path / "built.db"
    database.write_bytes(b"")
    record = SimpleNamespace(
        status=models.RepoStatus.ACTIVE,
        error=None,
        db_path=str(database),
        node_count=1,
        edge_count=0,
        file_count=1,
    )
    monkeypatch.setattr(orchestrator_module, "RuntimeOrchestrator", fake_orchestrator(record))
    repo = make_repo(tmp_path)

    summary = build_snapshot(repo, repo / "deploy")

    assert (repo / "deploy" / DB_NAME).is_file()
    assert not (repo / "deploy" / MANIFEST_NAME).exists()
    assert summary["manifest_bytes"] == 0


# ── CLI ────────────────────────────────────────────────────────────────────


def test_the_cli_requires_a_subcommand():
    with pytest.raises(SystemExit) as excinfo:
        main([])

    assert excinfo.value.code == 2


def test_the_cli_prints_the_build_summary(monkeypatch, capsys):
    captured: dict[str, object] = {}

    def fake_build(root, out, name=None):
        captured.update(root=root, out=out, name=name)
        return {
            "out": str(out),
            "nodes": 6,
            "edges": 6,
            "files": 2,
            "fingerprint": "abc",
            "db_bytes": 4096,
            "manifest_bytes": 2048,
            "fingerprint_bytes": 512,
        }

    monkeypatch.setattr(snap, "build_snapshot", fake_build)

    assert main(["build", "--root", "tree", "--out", "deploy", "--name", "demo"]) == 0

    printed = capsys.readouterr().out
    assert "snapshot: 6 nodes, 6 edges, 2 files" in printed
    assert "(4 KiB db, 2 KiB manifest)" in printed
    assert captured == {"root": "tree", "out": "deploy", "name": "demo"}


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
