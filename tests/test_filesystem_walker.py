"""The filesystem walker's pruning rules.

The walker decides which directories and files the scanner ever sees, so the
three ways it can hide something — a repeat visit, a symlink loop, an
unreadable directory — are the ones worth pinning.
"""

from __future__ import annotations

import os

import pytest

from astra.scanner.filesystem_walker import FilesystemWalker


class Ignore:
    def __init__(self, files=(), dirs=()):
        self._files = set(files)
        self._dirs = set(dirs)

    def is_ignored(self, rel_path):
        return rel_path in self._files

    def is_ignored_dir(self, dirname):
        return dirname in self._dirs


def walk(root, **kwargs):
    return list(FilesystemWalker(root, Ignore(), **kwargs).walk())


def paths(entries):
    return {entry["rel_path"] for entry in entries if entry["type"] == "file"}


def test_every_file_and_directory_is_visited(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "top.py").write_text("y = 2\n", encoding="utf-8")

    entries = walk(tmp_path)

    assert paths(entries) == {"top.py", os.path.join("pkg", "mod.py")}
    assert any(e["type"] == "directory" for e in entries)


def test_ignored_directories_are_not_descended_into(tmp_path):
    (tmp_path / "keep").mkdir()
    (tmp_path / "keep" / "a.py").write_text("a = 1\n", encoding="utf-8")
    (tmp_path / "junk").mkdir()
    (tmp_path / "junk" / "b.py").write_text("b = 1\n", encoding="utf-8")

    walker = FilesystemWalker(tmp_path, Ignore(dirs={"junk"}))
    found = paths(list(walker.walk()))

    assert found == {os.path.join("keep", "a.py")}


def test_ignored_files_are_skipped(tmp_path):
    (tmp_path / "keep.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "skip.py").write_text("y = 1\n", encoding="utf-8")

    walker = FilesystemWalker(tmp_path, Ignore(files={"skip.py"}))
    assert paths(list(walker.walk())) == {"keep.py"}


def test_hidden_entries_are_skipped_when_not_included(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("x\n", encoding="utf-8")
    (tmp_path / ".hidden.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "visible.py").write_text("x = 1\n", encoding="utf-8")

    found = paths(walk(tmp_path, include_hidden=False))

    assert found == {"visible.py"}


def test_hidden_entries_are_walked_by_default(tmp_path):
    (tmp_path / ".hidden.py").write_text("x = 1\n", encoding="utf-8")
    assert paths(walk(tmp_path)) == {".hidden.py"}


def test_a_revisited_directory_is_not_walked_twice(tmp_path, monkeypatch):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text("x = 1\n", encoding="utf-8")

    # Both os.walk and the walker identify a directory by (dev, inode); forcing
    # the same identity for every directory proves the second visit is pruned.
    real_identity = FilesystemWalker._dir_identity

    def same_identity(self, path):
        if os.path.abspath(path) == self._root or path.endswith("pkg"):
            return ("same", 1)
        return real_identity(self, path)

    monkeypatch.setattr(FilesystemWalker, "_dir_identity", same_identity)
    found = paths(walk(tmp_path))
    assert found == set(), "the pruned second visit must not yield files"


def test_a_symlinked_child_that_points_at_a_visited_directory_is_pruned(tmp_path):
    (tmp_path / "loop").mkdir()
    (tmp_path / "loop" / "a.py").write_text("x = 1\n", encoding="utf-8")

    class FakeWalker(FilesystemWalker):
        def _dir_identity(self, path):
            # Every directory looks like the root: a link back to it.
            return ("root", 1)

    walker = FakeWalker(tmp_path, Ignore(), follow_symlinks=True)
    entries = list(walker.walk())

    assert [e["rel_path"] for e in entries if e["type"] == "directory"] == [""]
    assert paths(entries) == set(), "the linked child must not be descended into"


def test_an_unstatable_directory_falls_back_to_its_real_path(tmp_path, monkeypatch):
    (tmp_path / "gone").mkdir()

    real_stat = os.stat

    def failing_stat(path, *args, **kwargs):
        if str(path).endswith("gone"):
            raise OSError("vanished")
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", failing_stat)
    walker = FilesystemWalker(tmp_path, Ignore())
    assert walker._dir_identity(str(tmp_path / "gone")) == os.path.realpath(
        str(tmp_path / "gone")
    )


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
