"""The file fingerprint manifest: the memory that makes a re-index incremental.

A wrong answer here is not a small one. Reading a manifest that lies deletes
nodes for files the run never opened, and losing it re-parses the tree on every
start. So the tests are about the two failure paths as much as the happy one.
"""

import json

import pytest

from astra.runtime import file_manifest
from astra.runtime.file_manifest import load_stamps, manifest_path, save_stamps

STAMPS = {
    "a.py": (1_700_000_000_000_000_000, 120, "a" * 64),
    "src/b.py": (1_700_000_000_000_000_001, 340, "b" * 64),
}


def test_a_round_trip_keeps_every_stamp(tmp_path):
    db = str(tmp_path / "repo.db")
    save_stamps(db, STAMPS)
    assert load_stamps(db) == STAMPS


def test_the_manifest_lives_next_to_the_graph_it_describes(tmp_path):
    db = str(tmp_path / "repo.db")
    assert manifest_path(db) == f"{db}.manifest.json"
    save_stamps(db, STAMPS)
    assert (tmp_path / "repo.db.manifest.json").is_file()


def test_a_missing_manifest_means_index_everything(tmp_path):
    assert load_stamps(str(tmp_path / "nothing.db")) == {}


def test_a_corrupt_manifest_means_index_everything(tmp_path):
    """Half a manifest is worse than none: it would call the rest of the tree "gone"."""
    db = str(tmp_path / "repo.db")
    path = manifest_path(db)
    with open(path, "w", encoding="utf-8") as stream:
        stream.write('{"version": 1, "files": {"a.py": ')
    assert load_stamps(db) == {}


def test_a_manifest_from_another_layout_is_ignored(tmp_path):
    db = str(tmp_path / "repo.db")
    path = manifest_path(db)
    with open(path, "w", encoding="utf-8") as stream:
        json.dump({"version": 99, "files": {}}, stream)
    assert load_stamps(db) == {}


def test_an_unusable_entry_is_dropped_and_the_rest_are_read(tmp_path):
    db = str(tmp_path / "repo.db")
    path = manifest_path(db)
    payload = {
        "version": 1,
        "files": {
            "good.py": {"mtime_ns": 1, "size": 2, "sha256": "c" * 64},
            "old.py": {"mtime_ns": 1, "size": 2},  # no hash
            "junk.py": "not a mapping",
            "bad.py": {"mtime_ns": "x", "size": 2, "sha256": "d" * 64},
        },
    }
    with open(path, "w", encoding="utf-8") as stream:
        json.dump(payload, stream)
    assert load_stamps(db) == {"good.py": (1, 2, "c" * 64)}


def test_a_failed_save_leaves_the_previous_manifest_and_no_temporary(tmp_path, monkeypatch):
    db = str(tmp_path / "repo.db")
    save_stamps(db, STAMPS)

    def exploding_replace(source, destination):
        raise OSError("disk full")

    monkeypatch.setattr(file_manifest.os, "replace", exploding_replace)
    with pytest.raises(OSError):
        save_stamps(db, {"c.py": (1, 1, "e" * 64)})

    monkeypatch.undo()
    assert load_stamps(db) == STAMPS, "the old fingerprints must survive a failed write"
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".astra-manifest-")] == []
