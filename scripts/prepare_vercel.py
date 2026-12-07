#!/usr/bin/env python
"""Assemble the directory that is deployed to Vercel.

The hosted dashboard is the real FastAPI app in one Python function, and two
things about a socket host differ from a checkout:

* DuckDB's Linux build alone is larger than the 225 MB function limit, so the
  hosted instance runs the SQLite backend and must not install duckdb. That means
  a different requirements file, not a different application.
* Everything in the deployed tree is also the tree the cold start indexes, so the
  staging directory carries the source, docs and tests but none of the local
  build output, virtualenv or node_modules.

Usage::

    python scripts/prepare_vercel.py --out ../vercel-stage
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Directories that are local build state or bulk dependencies. None of them is
# needed to import the app or to give the dashboard something to index.
SKIP_DIRS = {
    ".git",
    ".venv",
    ".vercel",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    "dist",
    "build",
    "ui-artifacts",
    ".agents",
    ".claude",
}
SKIP_FILES = {
    # Vercel prefers pyproject.toml when it exists and installs with uv; the
    # function only imports the source tree, and requirements.txt is what CI
    # installs, so the hosted environment is built from the same list.
    "pyproject.toml",
    ".vercelignore",
}
SKIP_SUFFIXES = {".pyc", ".pyo", ".bak", ".log", ".orig", ".rej"}
SKIP_PREFIXES = ("coverage",)

# The dependency set that actually fits in a function. Same pins as
# requirements.txt minus duckdb, whose backend the hosted profile does not use.
SERVERLESS_REQUIREMENTS = """\
# Hosted profile: the SQLite storage backend, because DuckDB's Linux build alone
# is larger than Vercel's 225 MB function limit. Pins match requirements.txt.
tree-sitter==0.27.0
tree-sitter-language-pack==1.27.4
watchdog==7.1.1
PyYAML==6.0.4
psutil==7.2.2
fastapi==0.165.0
opentelemetry-api==1.45.2
uvicorn==0.54.0
sse-starlette==3.7.1
"""


def _wanted(path: Path) -> bool:
    relative = path.relative_to(ROOT)
    if any(part in SKIP_DIRS for part in relative.parts):
        return False
    if path.name in SKIP_FILES or path.suffix in SKIP_SUFFIXES:
        return False
    if path.name.startswith(SKIP_PREFIXES):
        return False
    return path.is_file()


def _tracked() -> set[Path]:
    """Files git knows about, or an empty set outside a checkout.

    Copying the working tree shipped local litter - a Windows `desktop.ini` and
    a screenshot a test left behind - into the deployed tree, where they turned
    up in the explorer next to the real source. The index and the deployment
    should describe the repository, so stage what is tracked.
    """
    try:
        raw = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=ROOT,
            capture_output=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return set()
    names = [name for name in raw.decode("utf-8", "replace").split("\0") if name]
    return {ROOT / name for name in names}


def prepare(out: Path) -> dict[str, int]:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    copied = 0
    total = 0
    tracked = _tracked()
    candidates = tracked if tracked else set(ROOT.rglob("*"))
    for path in sorted(candidates):
        if not _wanted(path):
            continue
        target = out / path.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        copied += 1
        total += path.stat().st_size
    (out / "requirements.txt").write_text(SERVERLESS_REQUIREMENTS, encoding="utf-8")
    return {"files": copied, "bytes": total}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, help="staging directory to create")
    args = parser.parse_args()
    stats = prepare(Path(args.out).resolve())
    print(f"staged {stats['files']} files, {stats['bytes'] / 1_048_576:.1f} MiB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
