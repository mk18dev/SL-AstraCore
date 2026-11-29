"""Semantic analysis of a proposed source edit.

Kept out of dashboard_app.py so it can be tested without an HTTP client, and
so the AST handling has one obvious home. The caller is responsible for
confining the path to a registered repository before calling in — this module
reads whatever it is handed.
"""

from __future__ import annotations

import ast
import difflib
import os
from dataclasses import dataclass, field
from pathlib import Path

_MAX_PREVIEW_LINES = 40


@dataclass
class AstDiff:
    added: set[str] = field(default_factory=set)
    removed: set[str] = field(default_factory=set)
    modified: set[str] = field(default_factory=set)
    mode: str = "symbols"
    added_lines: int = 0
    removed_lines: int = 0

    @property
    def total_changes(self) -> int:
        if self.mode == "lines":
            return self.added_lines + self.removed_lines
        return len(self.added) + len(self.removed) + len(self.modified)



def top_level_names(tree: ast.AST) -> set[str]:
    """Function, class and async-function names anywhere in the tree.

    Nested definitions count: a helper moved inside a class is still a symbol
    a caller may depend on.
    """
    definition = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    return {node.name for node in ast.walk(tree) if isinstance(node, definition)}


def diff_ast(before: str, after: str) -> AstDiff:
    """Symbols gained, lost and kept between two Python source strings.

    Raises SyntaxError if either side does not parse; the caller decides
    whether that is a user error or a bug.
    """
    old_names = top_level_names(ast.parse(before))
    new_names = top_level_names(ast.parse(after))
    return AstDiff(
        added=new_names - old_names,
        removed=old_names - new_names,
        modified=old_names & new_names,
    )


def diff_source(path: str, before: str, after: str) -> AstDiff:
    """A diff that works for every indexed language.

    Python has a real symbol diff. Other languages fall back to a line diff:
    the symbol names are not available without walking a grammar, but the
    size and direction of the change still drive the risk score and the UI.
    """
    if os.path.splitext(path)[1].lower() == ".py":
        diff = diff_ast(before, after)
        # Symbols answer "what breaks", lines answer "how big is this". A
        # symbol diff alone reported 0 changed lines for every Python edit,
        # which left the dashboard's diff summary blank for the commonest
        # language in the repository.
        diff.added_lines, diff.removed_lines = _line_counts(before, after)
        return diff

    added: list[str] = []
    removed: list[str] = []
    added_lines = removed_lines = 0
    matcher = difflib.SequenceMatcher(None, before.splitlines(), after.splitlines())
    for tag, start_a, end_a, start_b, end_b in matcher.get_opcodes():
        if tag in {"replace", "delete"}:
            removed_lines += end_a - start_a
            removed.extend(
                line.strip()
                for line in before.splitlines()[start_a:end_a]
                if line.strip()
            )
        if tag in {"replace", "insert"}:
            added_lines += end_b - start_b
            added.extend(
                line.strip()
                for line in after.splitlines()[start_b:end_b]
                if line.strip()
            )

    return AstDiff(
        added=set(added[:_MAX_PREVIEW_LINES]),
        removed=set(removed[:_MAX_PREVIEW_LINES]),
        modified=set(),
        mode="lines",
        added_lines=added_lines,
        removed_lines=removed_lines,
    )


def _line_counts(before: str, after: str) -> tuple[int, int]:
    """Added and removed non-blank line counts, for any language."""
    added = removed = 0
    matcher = difflib.SequenceMatcher(None, before.splitlines(), after.splitlines())
    for tag, start_a, end_a, start_b, end_b in matcher.get_opcodes():
        if tag in {"replace", "delete"}:
            removed += sum(
                1 for line in before.splitlines()[start_a:end_a] if line.strip()
            )
        if tag in {"replace", "insert"}:
            added += sum(
                1 for line in after.splitlines()[start_b:end_b] if line.strip()
            )
    return added, removed



@dataclass
class RiskReport:
    score: int
    level: str
    confidence: float
    ast_diff: AstDiff

    @property
    def is_breaking(self) -> bool:
        return bool(self.ast_diff.removed)


def score_risk(diff: AstDiff, downstream: int = 0) -> RiskReport:
    """Weigh a diff by what it removes, what it touches, and what depends on it.

    Removing a symbol is what breaks callers, so it dominates; a new symbol
    cannot break anything that already existed. A line diff has no symbols,
    so a removed line is treated as the weaker evidence it is.
    """
    if diff.mode == "lines":
        score = (
            diff.removed_lines * 4
            + diff.added_lines
            + downstream * 2
            + (20 if diff.removed_lines > 20 else 0)
        )
    else:
        score = (
            len(diff.removed) * 10
            + len(diff.modified) * 3
            + downstream * 2
            + len(diff.added)
        )
    score = min(100, score)
    level = "high" if score > 50 else "medium" if score > 20 else "low"
    return RiskReport(
        score=score,
        level=level,
        confidence=round(max(0.1, 1.0 - score / 100), 2),
        ast_diff=diff,
    )


def read_source(path: str) -> str:
    return Path(path).read_text(encoding="utf-8", errors="replace")


if __name__ == "__main__":
    before, after = "def a():\n    pass\n", "def b():\n    pass\n"
    report = score_risk(diff_ast(before, after))
    assert report.ast_diff.removed == {"a"}, report.ast_diff
    assert report.ast_diff.added == {"b"}, report.ast_diff
    assert report.is_breaking
    print("ok", report.level, report.score)
