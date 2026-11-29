"""Ignore rules and checkpoint bookkeeping.

Both are small and easy to assume: the ignore engine decides what is invisible,
and the checkpoint decides what a resume can skip. Their unreadable-file paths
and part-of-path matches were the only untested branches left.
"""

from __future__ import annotations

import json

from astra.scanner.checkpoint_engine import CheckpointEngine
from astra.scanner.ignore_engine import IgnoreEngine


class FakeFile:
    def __init__(self, rel_path, hash_value="h", size_bytes=3):
        self.rel_path = rel_path
        self.id = f"file:{rel_path}"
        self.hash_value = hash_value
        self.hash_algorithm = "sha256"
        self.size_bytes = size_bytes
        self.modified_at = 0.0


# ── ignore engine ─────────────────────────────────────────────────────────

def test_default_directories_and_extensions_are_ignored(tmp_path):
    engine = IgnoreEngine(str(tmp_path))
    assert engine.is_ignored_dir("node_modules")
    assert engine.is_ignored_extension(".exe")
    assert engine.is_ignored("pkg/__pycache__/mod.pyc")
    assert not engine.is_ignored("src/app.py")


def test_a_custom_pattern_matches_a_path_component(tmp_path):
    (tmp_path / ".gitignore").write_text("generated\n", encoding="utf-8")
    engine = IgnoreEngine(str(tmp_path), respect_astraignore=False, respect_gitignore=True)
    assert engine.is_ignored("pkg/generated/output.py")
    assert engine.is_ignored_dir("generated")
    assert not engine.is_ignored("pkg/real/output.py")


def test_a_custom_pattern_matches_a_whole_path(tmp_path):
    (tmp_path / ".astraignore").write_text("*.tmp\n", encoding="utf-8")
    engine = IgnoreEngine(str(tmp_path))
    assert engine.is_ignored("notes.tmp")


def test_blank_and_negated_lines_are_skipped(tmp_path):
    (tmp_path / ".astraignore").write_text(
        "\n# a comment\n!important.log\n*.log\n", encoding="utf-8"
    )
    engine = IgnoreEngine(str(tmp_path))
    assert engine._custom_patterns == ["*.log"]


def test_an_unreadable_ignore_file_is_a_warning_not_a_crash(tmp_path):
    # A directory where the file should be: open() raises OSError.
    (tmp_path / ".astraignore").mkdir()
    engine = IgnoreEngine(str(tmp_path))
    assert engine._custom_patterns == []


def test_a_missing_ignore_file_leaves_the_defaults(tmp_path):
    engine = IgnoreEngine(str(tmp_path), respect_astraignore=True, respect_gitignore=True)
    assert engine._custom_patterns == []


# ── checkpoint ────────────────────────────────────────────────────────────

def test_marking_a_path_writes_a_checkpoint_on_its_interval(tmp_path):
    path = tmp_path / "checkpoint.json"
    engine = CheckpointEngine(str(path), every=1)
    engine.mark_file_path("a.py", 1)

    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["files"]["a.py"]["rel_path"] == "a.py"


def test_marking_without_a_path_is_a_no_op():
    engine = CheckpointEngine(None)
    engine.mark_file_path("a.py", 1)
    engine.mark_file(FakeFile("a.py"), 1)
    assert engine._files == {}


def test_mark_file_records_the_hash_and_saves(tmp_path):
    path = tmp_path / "checkpoint.json"
    engine = CheckpointEngine(str(path), every=1)
    engine.mark_file(FakeFile("a.py"), 1)

    state = json.loads(path.read_text(encoding="utf-8"))["files"]["a.py"]
    assert state["hash_value"] == "h"
    assert state["hash_algorithm"] == "sha256"


def test_an_unchanged_file_is_recognised_after_a_reload(tmp_path):
    path = tmp_path / "checkpoint.json"
    CheckpointEngine(str(path), every=1).mark_file(FakeFile("a.py"), 1)

    reloaded = CheckpointEngine(str(path))
    reloaded.load_state()
    assert reloaded.is_unchanged(FakeFile("a.py"))
    assert not reloaded.is_unchanged(FakeFile("a.py", hash_value="different"))


def test_deleted_and_retained_paths(tmp_path):
    engine = CheckpointEngine(str(tmp_path / "cp.json"), every=100)
    engine.mark_file_path("a.py", 1)
    engine.mark_file_path("b.py", 2)

    assert engine.deleted_paths({"a.py"}) == ["b.py"]
    engine.retain_only({"a.py"})
    assert set(engine._files) == {"a.py"}
