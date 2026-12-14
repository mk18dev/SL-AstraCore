"""The excerpt reader must never read outside the repository it was given.

A context pack is sent to a model, so a node whose `file_path` points at
`../../outside.py` or at an absolute path elsewhere would turn a graph query
into an arbitrary file read. `_source_excerpt` answers with an empty string
instead of opening it.
"""

from pathlib import Path

from astra.context.seed_engine import SeededContextEngine


def _engine(root: Path) -> SeededContextEngine:
    return SeededContextEngine(storage=None, repo_root=str(root))


def test_a_relative_path_that_escapes_the_repository_yields_no_excerpt(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (tmp_path / "outside.py").write_text("SECRET = 1\n", encoding="utf-8")

    excerpt = _engine(root)._source_excerpt(None, "file:outside.py", "../outside.py", 200)

    assert excerpt == ""


def test_an_absolute_path_outside_the_repository_yields_no_excerpt(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("SECRET = 1\n", encoding="utf-8")

    assert _engine(root)._source_excerpt(None, "file:outside.py", str(outside), 200) == ""


def test_a_file_inside_the_repository_is_excerpted(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "app.py").write_text("def handler():\n    return 1\n", encoding="utf-8")

    excerpt = _engine(root)._source_excerpt(None, "file:app.py", "app.py", 200)

    assert "def handler()" in excerpt


def test_a_file_that_vanished_yields_no_excerpt(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()

    assert _engine(root)._source_excerpt(None, "file:gone.py", "gone.py", 200) == ""
