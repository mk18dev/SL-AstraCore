"""The patch analyser was inline in dashboard_app.py, so its risk arithmetic
had no test that could reach it. astra.patch.analyzer holds it now.
"""

import logging

import pytest

from astra.patch.analyzer import (
    AstDiff,
    diff_ast,
    diff_source,
    score_risk,
    top_level_names,
)

BEFORE = """\
class Service:
    def start(self):
        return 1

def helper():
    return 2
"""

AFTER_REMOVED = """\
class Service:
    def start(self):
        return 1
"""

AFTER_ADDED = """\
class Service:
    def start(self):
        return 1

def helper():
    return 2

def extra():
    return 3
"""


def test_removed_symbol_is_reported():
    logging.disable(logging.CRITICAL)
    diff = diff_ast(BEFORE, AFTER_REMOVED)
    assert diff.removed == {"helper"}
    assert diff.added == set()
    assert diff.modified == {"Service", "start"}


def test_added_symbol_cannot_be_breaking():
    logging.disable(logging.CRITICAL)
    diff = diff_ast(BEFORE, AFTER_ADDED)
    assert diff.added == {"extra"}
    assert diff.removed == set()
    report = score_risk(diff)
    assert not report.is_breaking
    assert report.score < 20


def test_nested_definitions_count_as_symbols():
    logging.disable(logging.CRITICAL)
    # Moving a helper inside a class must not look like "nothing changed".
    nested = diff_ast("def inner():\n    pass\n", "class C:\n    def inner(self):\n        pass\n")
    assert "inner" in nested.modified


def test_removing_a_symbol_scores_far_higher_than_adding_one():
    logging.disable(logging.CRITICAL)
    removed = score_risk(AstDiff(removed={"a", "b", "c"}))
    added = score_risk(AstDiff(added={"a", "b", "c"}))
    assert removed.score > added.score * 5
    assert removed.is_breaking
    assert not added.is_breaking


def test_downstream_dependents_raise_the_score():
    logging.disable(logging.CRITICAL)
    diff = AstDiff(modified={"a"})
    assert score_risk(diff, downstream=10).score > score_risk(diff, downstream=0).score


def test_score_is_capped_at_100():
    logging.disable(logging.CRITICAL)
    report = score_risk(AstDiff(removed={f"s{i}" for i in range(50)}))
    assert report.score == 100
    assert report.level == "high"


def test_invalid_syntax_raises_rather_than_scoring_zero():
    logging.disable(logging.CRITICAL)
    with pytest.raises(SyntaxError):
        diff_ast("def ok():\n    pass\n", "def broken(:\n")


def test_top_level_names_reads_functions_and_classes():
    logging.disable(logging.CRITICAL)
    import ast

    names = top_level_names(ast.parse(BEFORE))
    assert names == {"Service", "start", "helper"}


# ── non-Python edits ──────────────────────────────────────────────────────


def test_a_broken_python_file_is_still_compared_line_by_line():
    """The UI shows a diff for every language, not only the ones with a grammar."""
    diff = diff_source(
        "app.js",
        "function a() {\n  return 1;\n}\n",
        "function a() {\n  return 2;\n}\n",
    )
    assert diff.mode == "lines"
    assert diff.added_lines == 1
    assert diff.removed_lines == 1
    assert diff.total_changes == 2
    assert "return 2;" in diff.added


def test_a_python_diff_reports_symbols_and_line_counts():
    diff = diff_source("m.py", BEFORE, AFTER_REMOVED)
    assert diff.mode == "symbols"
    assert diff.removed == {"helper"}
    assert diff.removed_lines >= 1
    assert diff.total_changes == len(diff.added) + len(diff.removed) + len(diff.modified)


def test_a_large_line_deletion_is_scored_as_high_risk():
    diff = AstDiff(mode="lines", removed_lines=25, added_lines=1)
    report = score_risk(diff)
    assert report.score > 50
    assert report.level == "high"
    assert 0.1 <= report.confidence <= 1.0


def test_a_small_line_addition_is_low_risk():
    report = score_risk(AstDiff(mode="lines", added_lines=2))
    assert report.level == "low"


def test_a_medium_symbol_change_lands_in_the_middle():
    report = score_risk(AstDiff(modified={"a", "b", "c", "d", "e", "f", "g", "h"}))
    assert report.level == "medium"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
