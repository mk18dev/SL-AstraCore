"""Measure test coverage and enforce the project's coverage gate.

Branch coverage is the number that matters here: a line can be executed by
every test and still leave half its conditions untested, which is exactly the
kind of hole this repository kept shipping. The measurement therefore uses the
``coverage`` package with ``branch=True`` when it is installed.

The package is optional at runtime, so a standard-library line tracer is kept
as a fallback. The fallback prints that it is line-only and reports its own
metric rather than passing a line percentage off as branch coverage.

Usage:
    python coverage.py            # measure, write reports, enforce the gate
    python coverage.py --report   # same, but print every file, not just the tail
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PACKAGE = (ROOT / "astra").resolve()
TESTS = ROOT / "tests"
JSON_REPORT = ROOT / "coverage-report.json"
TEXT_REPORT = ROOT / "coverage-report.txt"

# The benchmark suite is a performance KPI check, not a unit test: it spawns
# subprocesses and waits on wall-clock budgets, so including it in coverage
# would both slow the run down and count its own harness as covered code.
IGNORED_TESTS = (
    # Benchmarks gate timings, not coverage, and are slow on CI runners.
    "tests/test_benchmarks_kpi.py",
    # Needs a real browser and its own job; it adds no statement coverage.
    "tests/test_ui_browser.py",
)

# Set from a measured run, not aspirational: the last full run reported
# 95.7% statements and 90.9% of branches. The gate sits a little below that so
# a minor refactor does not fail CI for noise, but it still demands the level
# the suite actually reaches. See CONTRIBUTING.md for how to raise it.
MIN_TOTAL_PERCENT = 94.0
MIN_BRANCH_PERCENT = 88.0


# ──────────────────────────────────────────────
# Standard-library fallback
# ──────────────────────────────────────────────

def executable_lines(path: Path) -> set[int]:
    """Statement lines: what a test could plausibly exercise."""
    tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    lines = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.stmt):
            continue
        if (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            continue  # a docstring, not code
        lines.add(node.lineno)
    return lines


class _LineCollector:
    def __init__(self, package: Path):
        self.package = package.resolve()
        self.hits: dict[Path, set[int]] = {}
        self._path_cache: dict[str, Path | None] = {}

    def tracer(self, frame, event, _arg):
        raw_filename = frame.f_code.co_filename
        if raw_filename not in self._path_cache:
            try:
                filename = Path(raw_filename).resolve()
                filename.relative_to(self.package)
                self._path_cache[raw_filename] = filename
            except (OSError, ValueError):
                self._path_cache[raw_filename] = None
        filename = self._path_cache[raw_filename]
        if filename is None:
            return None
        if event == "line":
            self.hits.setdefault(filename, set()).add(frame.f_lineno)
        return self.tracer


def _pytest_args() -> list[str]:
    args = [str(TESTS), "-q", "--tb=short", "-p", "no:cacheprovider"]
    for ignored in IGNORED_TESTS:
        args.extend(["--ignore", str(ROOT / ignored)])
    return args


def measure_line_only() -> dict:
    """Fallback: line coverage with nothing but the standard library."""
    import pytest

    collector = _LineCollector(PACKAGE)
    previous = sys.gettrace()
    previous_thread = threading.gettrace()
    threading.settrace(collector.tracer)
    sys.settrace(collector.tracer)
    try:
        exit_code = pytest.main(_pytest_args())
    finally:
        sys.settrace(previous)
        threading.settrace(previous_thread)
    if int(exit_code) != 0:
        raise SystemExit(int(exit_code))

    files = {}
    total_exec = total_hit = 0
    for path in sorted(PACKAGE.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        executable = executable_lines(path)
        hit = collector.hits.get(path.resolve(), set()) & executable
        total_exec += len(executable)
        total_hit += len(hit)
        files[str(path.relative_to(ROOT)).replace("\\", "/")] = {
            "statements": len(executable),
            "covered_lines": len(hit),
            "missing_lines": len(executable) - len(hit),
            "branches": 0,
            "covered_branches": 0,
            "percent": round(100 * len(hit) / max(len(executable), 1), 1),
        }
    return {
        "mode": "line",
        "total": {
            "statements": total_exec,
            "covered_lines": total_hit,
            "branches": 0,
            "covered_branches": 0,
            "percent": round(100 * total_hit / max(total_exec, 1), 1),
            "branch_percent": None,
        },
        "files": files,
    }


# ──────────────────────────────────────────────
# Branch-aware measurement
# ──────────────────────────────────────────────

def _load_coverage_package():
    """Import the installed ``coverage`` package despite this file's name.

    ``python coverage.py`` puts the repository root at ``sys.path[0]``, so a
    plain ``import coverage`` would import this very module. The root is
    removed only for the duration of the import, and any partially imported
    self-module is discarded first.
    """
    shadowing = []
    for entry in list(sys.path):
        try:
            if Path(entry or ".").resolve() == ROOT:
                shadowing.append(entry)
        except OSError:
            continue
    for entry in shadowing:
        sys.path.remove(entry)
    sys.modules.pop("coverage", None)
    try:
        import coverage as coverage_package  # noqa: PLC0415
    except ImportError:
        return None
    finally:
        for entry in shadowing:
            sys.path.insert(0, entry)
    if not hasattr(coverage_package, "Coverage"):
        return None
    return coverage_package


def measure_branch(coverage_package) -> dict:
    import pytest

    data_file = ROOT / ".coverage"
    data_file.unlink(missing_ok=True)
    cov = coverage_package.Coverage(
        branch=True,
        source=[str(PACKAGE)],
        data_file=str(data_file),
        config_file=False,
    )
    cov.erase()
    cov.start()
    try:
        exit_code = pytest.main(_pytest_args())
    finally:
        cov.stop()
        cov.save()
    if int(exit_code) != 0:
        data_file.unlink(missing_ok=True)
        raise SystemExit(int(exit_code))

    json_file = ROOT / ".coverage.json"
    json_file.unlink(missing_ok=True)
    cov.json_report(outfile=str(json_file))
    raw = json.loads(json_file.read_text(encoding="utf-8"))
    json_file.unlink(missing_ok=True)
    totals = raw.get("totals", {})
    files = {}
    for name, entry in raw.get("files", {}).items():
        summary = entry.get("summary", {})
        files[name.replace("\\", "/")] = {
            "statements": summary.get("num_statements", 0),
            "covered_lines": summary.get("covered_lines", 0),
            "missing_lines": summary.get("missing_lines", 0),
            "branches": summary.get("num_branches", 0),
            "covered_branches": summary.get("covered_branches", 0),
            "percent": round(summary.get("percent_covered", 0.0), 1),
            "missing": list(entry.get("missing_lines", []))[:50],
        }
    data_file.unlink(missing_ok=True)
    return {
        "mode": "branch",
        "total": {
            "statements": totals.get("num_statements", 0),
            "covered_lines": totals.get("covered_lines", 0),
            "branches": totals.get("num_branches", 0),
            "covered_branches": totals.get("covered_branches", 0),
            "percent": round(totals.get("percent_covered", 0.0), 1),
            "branch_percent": round(
                100
                * totals.get("covered_branches", 0)
                / max(totals.get("num_branches", 0), 1),
                1,
            ),
        },
        "files": files,
    }


# ──────────────────────────────────────────────
# Reporting and gate
# ──────────────────────────────────────────────

def _format_report(report: dict, show_all: bool) -> str:
    total = report["total"]
    mode = report["mode"]
    lines = []
    if mode == "line":
        lines.append(
            "WARNING: branch coverage needs the 'coverage' package "
            "(pip install coverage); this run measured line coverage only."
        )
    lines.append(
        f"COVERAGE ({mode}): {total['covered_lines']}/{total['statements']} statements"
        f" = {total['percent']}%"
    )
    if mode == "branch":
        lines.append(
            f"BRANCHES: {total['covered_branches']}/{total['branches']} arcs"
            f" = {total['branch_percent']}%"
        )

    rows = sorted(
        report["files"].items(), key=lambda kv: kv[1].get("percent", 100.0)
    )
    if not show_all:
        rows = [row for row in rows if row[1]["statements"] >= 40][:15]
        lines.append("")
        lines.append("lowest covered (40+ statements):")
    else:
        lines.append("")
        lines.append("all measured modules:")
    for name, data in rows:
        bar = "#" * int(data["percent"] / 5)
        lines.append(
            f"  {data['percent']:5.1f}%  {data['covered_lines']:4}/"
            f"{data['statements']:<4} {name:48} {bar}"
        )

    uncovered = [
        name
        for name, data in report["files"].items()
        if data["statements"] >= 15 and data["covered_lines"] == 0
    ]
    lines.append("")
    lines.append(f"modules with no coverage (15+ statements): {len(uncovered)}")
    for name in sorted(uncovered):
        lines.append(f"  {name}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--report",
        action="store_true",
        help="print every measured module instead of the lowest-covered tail",
    )
    args = parser.parse_args(argv)

    coverage_package = _load_coverage_package()
    report = (
        measure_branch(coverage_package)
        if coverage_package is not None
        else measure_line_only()
    )

    text = _format_report(report, show_all=args.report)
    print("\n" + text + "\n")
    TEXT_REPORT.write_text(text + "\n", encoding="utf-8")
    JSON_REPORT.write_text(json.dumps(report, indent=1), encoding="utf-8")

    total = report["total"]
    if total["percent"] < MIN_TOTAL_PERCENT:
        print(
            f"Coverage gate failed: {total['percent']}% is below the required "
            f"{MIN_TOTAL_PERCENT:.1f}%",
            file=sys.stderr,
        )
        return 1
    if report["mode"] == "branch" and total["branch_percent"] < MIN_BRANCH_PERCENT:
        print(
            f"Branch gate failed: {total['branch_percent']}% of branches are "
            f"covered, the required minimum is {MIN_BRANCH_PERCENT:.1f}%",
            file=sys.stderr,
        )
        return 1
    print(f"Coverage gate passed: {total['percent']}% >= {MIN_TOTAL_PERCENT:.1f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
