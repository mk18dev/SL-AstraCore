"""The path policy every file read and write is scoped by.

`resolve_repo_file` is the single gate between a caller-supplied relative path
and a file inside a repository. Each rejection below is a way that gate has to
hold: absolute paths, traversal, device names, alternate data streams, and —
after lexical normalisation — a symlink that points outside the root anyway.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

from astra.core import paths as paths_module
from astra.core.paths import UnsafeRepositoryPath, astra_home, resolve_repo_file


@pytest.fixture
def root(tmp_path):
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    (repo / "src.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "pkg" / "mod.py").write_text("y = 2\n", encoding="utf-8")
    return repo


@pytest.mark.parametrize(
    ("relative", "message"),
    [
        (42, "file path must be a string"),
        ("", "file path cannot be empty"),
        ("   ", "file path cannot be empty"),
        ("src\x00.py", "file path contains a NUL byte"),
        ("C:\\Windows\\system.ini", "absolute paths are not allowed"),
        ("D:file.txt", "absolute paths are not allowed"),
        ("/etc/passwd", "absolute paths and alternate data streams are not allowed"),
        ("src.py:stream", "absolute paths and alternate data streams are not allowed"),
        (".", "a file path must identify a file inside the repository"),
        ("./", "a file path must identify a file inside the repository"),
        ("../sibling.py", "parent-directory traversal is not allowed"),
        ("pkg/../../escape.py", "parent-directory traversal is not allowed"),
        ("folder./file.py", "path components cannot end with a space or dot"),
        ("CON", "reserved device names are not allowed"),
        ("pkg/lpt1.txt", "reserved device names are not allowed"),
    ],
)
def test_unsafe_paths_are_rejected(root, relative, message):
    with pytest.raises(UnsafeRepositoryPath) as excinfo:
        resolve_repo_file(root, relative)

    assert message in str(excinfo.value)


def test_a_relative_path_resolves_into_the_repository(root):
    resolved = resolve_repo_file(root, "src.py")

    assert resolved == (root / "src.py").resolve()
    assert resolved.is_file()


def test_a_windows_style_separator_is_accepted_on_any_host(root):
    resolved = resolve_repo_file(root, "pkg\\mod.py")

    assert resolved == (root / "pkg" / "mod.py").resolve()


def test_a_file_that_does_not_exist_yet_still_resolves(root):
    resolved = resolve_repo_file(root, "pkg/new_module.py")

    assert resolved.parent == (root / "pkg").resolve()
    assert not resolved.exists(), "writes create the file; resolution only names it"


def test_a_lexically_escaped_candidate_is_rejected(root, monkeypatch):
    real_normpath = os.path.normpath

    def normpath(candidate):
        if str(candidate).endswith("escape.py"):
            return str(root.parent / "escape.py")
        return real_normpath(candidate)

    monkeypatch.setattr(paths_module.os.path, "normpath", normpath)

    with pytest.raises(UnsafeRepositoryPath) as excinfo:
        resolve_repo_file(root, "escape.py")
    assert "path resolves outside the repository" in str(excinfo.value)


def test_a_symlink_that_points_outside_the_repository_is_rejected(root, tmp_path, monkeypatch):
    outside = tmp_path / "outside.py"
    outside.write_text("secret\n", encoding="utf-8")
    real_realpath = os.path.realpath
    outside_resolved = str(outside.resolve())

    def redirected(candidate, **kwargs):
        if os.path.basename(str(candidate)) == "link.py":
            return outside_resolved
        return real_realpath(candidate, **kwargs)

    monkeypatch.setattr(paths_module.os.path, "realpath", redirected)

    with pytest.raises(UnsafeRepositoryPath) as excinfo:
        resolve_repo_file(root, "link.py")
    assert "path resolves outside the repository" in str(excinfo.value)


def test_a_candidate_that_resolves_to_the_root_itself_is_rejected(root, monkeypatch):
    real_realpath = os.path.realpath

    def redirected(candidate, **kwargs):
        if os.path.basename(str(candidate)) == "loop.py":
            return str(root.resolve())
        return real_realpath(candidate, **kwargs)

    monkeypatch.setattr(paths_module.os.path, "realpath", redirected)

    with pytest.raises(UnsafeRepositoryPath) as excinfo:
        resolve_repo_file(root, "loop.py")
    assert "must identify a file inside the repository" in str(excinfo.value)


# ── astra_home ─────────────────────────────────────────────────────────


def test_astra_home_uses_an_absolute_astra_home(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_HOME", str(tmp_path))

    assert astra_home() == tmp_path


def test_astra_home_ignores_a_relative_astra_home(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_HOME", "relative/state")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

    assert astra_home() == tmp_path / ".astra"


def test_astra_home_falls_back_to_the_temporary_directory(monkeypatch):
    monkeypatch.setenv("ASTRA_HOME", "")

    def explode(cls):
        raise RuntimeError("no home directory")

    monkeypatch.setattr(Path, "home", classmethod(explode))

    assert astra_home() == Path(tempfile.gettempdir()) / "astra"


def test_astra_home_rejects_a_home_spelled_as_a_tilde(monkeypatch):
    monkeypatch.setenv("ASTRA_HOME", "")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: Path("~")))

    assert astra_home() == Path(tempfile.gettempdir()) / "astra"
