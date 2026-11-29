"""Edge cases in import resolution.

`resolve_imports_into_edges` is driven through the orchestrator in the main
resolver tests; these call the pieces directly so each refusal — a result with
no file node, a repo rooted on a drive letter, an import that climbs above the
repository, an unresolvable JS path — is asserted rather than assumed.
"""

from __future__ import annotations

import os

import pytest

from astra.ir.models import IRDependency, IRFileParseResult
from astra.resolver import import_resolver as ir


def _dep(target, level=0, line=1, source="src/main.py"):
    return IRDependency(source_file=source, target_module=target, kind="import",
                        line=line, level=level)


def _result(path, deps=(), language="python"):
    from tests.test_import_resolver import _make_result

    return _make_result(path, list(deps))


# ── results without a file node ───────────────────────────────────────────

def test_a_result_without_a_file_node_is_skipped():
    empty = IRFileParseResult(language="unknown", dependencies=())
    assert empty.file_node is None

    resolved, edges = ir.resolve_imports_into_edges([empty, _result("src/a.py")])
    assert edges == ()
    assert resolved == {}


def test_a_result_without_a_file_node_contributes_no_imports():
    empty = IRFileParseResult(language="unknown", dependencies=(_dep("x"),))
    resolved, edges = ir.resolve_imports_into_edges([empty])
    assert edges == ()
    assert resolved == {}


# ── common root ───────────────────────────────────────────────────────────

def test_a_common_path_that_cannot_be_computed_is_not_a_root(monkeypatch):
    def boom(_paths):
        raise ValueError("different drives")

    monkeypatch.setattr(os.path, "commonpath", boom)
    results = [_result("C:/a/x.py"), _result("D:/b/y.py")]
    assert ir._common_root(results) is None


def test_a_root_on_the_filesystem_anchor_is_refused(monkeypatch):
    monkeypatch.setattr(os.path, "commonpath", lambda _paths: os.sep)
    results = [_result(f"{os.sep}one/x.py"), _result(f"{os.sep}two/y.py")]
    assert ir._common_root(results) is None


def test_a_root_inside_a_dependency_directory_is_refused(tmp_path):
    a = tmp_path / "node_modules" / "pkg" / "a.py"
    b = tmp_path / "node_modules" / "pkg" / "b.py"
    a.parent.mkdir(parents=True)
    a.write_text("", encoding="utf-8")
    b.write_text("", encoding="utf-8")
    assert ir._common_root([_result(str(a)), _result(str(b))]) is None


def test_a_single_directory_repository_is_rooted_one_level_up(tmp_path):
    a = tmp_path / "pkg" / "a.py"
    b = tmp_path / "pkg" / "b.py"
    a.parent.mkdir(parents=True)
    a.write_text("", encoding="utf-8")
    b.write_text("", encoding="utf-8")

    assert ir._common_root([_result(str(a)), _result(str(b))]) == str(tmp_path)


def test_one_absolute_path_is_not_enough_for_a_root(tmp_path):
    assert ir._common_root([_result(str(tmp_path / "a.py"))]) is None


# ── relativize ────────────────────────────────────────────────────────────

def test_a_path_outside_the_prefix_is_returned_unchanged(tmp_path):
    prefix = tmp_path / "repo"
    elsewhere = (tmp_path / "other" / "m.py").as_posix()
    assert ir._relativize(elsewhere, str(prefix)) == elsewhere


def test_a_relative_path_passes_through(tmp_path):
    assert ir._relativize("src/m.py", str(tmp_path)) == "src/m.py"


# ── resolved by exact path ────────────────────────────────────────────────

def test_an_import_that_names_a_parsed_file_resolves_to_it():
    files = {"src/util.py": "src/util.py"}
    resolved = ir._resolve_one_import(_dep("src/util.py"), "src/main.py", {}, files)
    assert resolved == "src/util.py"


# ── python relative climbing above the repo ───────────────────────────────

def test_a_relative_import_cannot_climb_above_the_repository():
    dep = _dep("....too", level=5, source="main.py")
    assert ir._resolve_python_relative(dep, "", {}, {}) is None


def test_a_bare_dot_import_resolves_to_the_package_init():
    dep = _dep(".", level=1, source="main.py")
    files = {"__init__.py": "__init__.py"}
    assert ir._resolve_python_relative(dep, "", {}, files) == "__init__.py"


def test_a_relative_module_falls_back_to_a_unique_module_name():
    dep = _dep(".helpers", level=1, source="pkg/main.py")
    modules = {"pkg.helpers": {"pkg/helpers.py"}}
    assert ir._resolve_python_relative(dep, "pkg", modules, {}) == "pkg/helpers.py"


def test_a_relative_module_with_no_unique_candidate_is_unresolved():
    dep = _dep(".helpers", level=1, source="pkg/main.py")
    modules = {"pkg.helpers": {"a/helpers.py", "b/helpers.py"}}
    assert ir._resolve_python_relative(dep, "pkg", modules, {}) is None


# ── JS ────────────────────────────────────────────────────────────────────

def test_an_unresolvable_js_import_has_no_edge():
    resolved, edges = ir.resolve_imports_into_edges(
        [_result("src/app.js", [_dep("./missing")], language="javascript")]
    )
    assert edges == ()
    assert resolved == {"./missing": ""}


def test_a_js_index_file_is_found():
    files = {"src/components/index.ts": "src/components/index.ts"}
    assert ir._resolve_js_relative("./components", "src", files) == (
        "src/components/index.ts"
    )


def test_an_ambiguous_bare_module_is_left_to_the_relative_check():
    modules = {"helpers": {"a/helpers.py", "b/helpers.py"}}
    files = {"a/helpers.py": "a/helpers.py"}
    assert ir._resolve_one_import(_dep("helpers"), "a/main.py", modules, files) == (
        "a/helpers.py"
    )


def test_a_package_import_resolves_through_the_init_file():
    files = {"pkg/__init__.py": "pkg/__init__.py"}
    assert ir._resolve_one_import(_dep("pkg"), "", {}, files) == "pkg/__init__.py"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
