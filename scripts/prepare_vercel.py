#!/usr/bin/env python
"""Assemble the directory that is deployed to Vercel.

The hosted dashboard is the real FastAPI app in one Python function, and two
things about a socket host differ from a checkout:

* DuckDB's Linux build alone is larger than the 225 MB function limit, so the
  hosted instance runs the SQLite backend and must not install duckdb. That means
  a different requirements file, not a different application.
* Everything in the deployed tree is also the tree the cold start indexes, so the
  staging directory carries the source, docs and tests but none of the local
  build output, virtualenv or node_modules - and it is written from `git archive
  HEAD`, not from the working copy, because the graph snapshot ships with the
  tree it describes and a CRLF checkout would change every file's size.

Usage::

    python scripts/prepare_vercel.py --out ../vercel-stage
"""

from __future__ import annotations

import argparse
import io
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import Any, Optional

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
# Coverage reports are local artefacts. This used to be a prefix ("coverage"),
# which also dropped `coverage.py` - the project's own gate script - from the
# staged tree while the commit still had it. The decoded graph is then built from
# 333 files and a checkout fingerprints 334, so the snapshot was refused on every
# cold instance. Name only the generated files.
SKIP_FILES |= {"coverage.json", "coverage-report.json", "coverage-report.txt", ".coverage"}

# The dependency set that actually fits in a function. It is derived from
# requirements.txt instead of being a second pin list: a duplicate list drifted
# (fastapi 0.165.0 vs 0.165.1, opentelemetry 1.45.2 vs 1.45.3, uvicorn 0.54.0 vs
# 0.55.0, tree-sitter-language-pack 1.27.4 vs 1.28.1) while this file claimed the
# pins matched. Only DuckDB is dropped, because its Linux build alone is larger
# than Vercel's 225 MB function limit and the hosted profile runs SQLite.
HOSTED_OMISSIONS = ("duckdb==",)


def serverless_requirements() -> str:
    """requirements.txt minus the storage backend that does not fit."""
    pinned = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    kept = [line for line in pinned if not line.strip().startswith(HOSTED_OMISSIONS)]
    header = (
        "# Hosted profile: the SQLite storage backend, because DuckDB's Linux build\n"
        "# alone is larger than Vercel's 225 MB function limit. Every other pin is\n"
        "# copied verbatim from requirements.txt by scripts/prepare_vercel.py.\n"
    )
    return header + "\n".join(kept).lstrip("\n") + "\n"


def _wanted(path: Path) -> bool:
    relative = path.relative_to(ROOT)
    if any(part in SKIP_DIRS for part in relative.parts):
        return False
    if path.name in SKIP_FILES or path.suffix in SKIP_SUFFIXES:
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
    committed = _committed_tree()
    stats = _extract(committed, out) if committed is not None else _copy_from_disk(out)
    (out / "requirements.txt").write_text(serverless_requirements(), encoding="utf-8")
    # `/docs` and `/openapi.json` describe routes, not data. Writing them here
    # keeps the first cold visitor from paying the Python import for a static
    # page (measured 6.8 s for `/docs`, 2026-12-11).
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        from export_api_docs import build as build_api_docs
    finally:
        sys.path.remove(str(ROOT / "scripts"))
    stats.update(build_api_docs(out))
    return stats


def _committed_tree() -> Optional[bytes]:
    """`git archive HEAD` as a tar, or None outside a checkout.

    The deployed tree must be the commit, byte for byte, and the working copy is
    not: `.gitattributes` says `* text=auto eol=lf`, so a Windows checkout holds
    CRLF while the repository holds LF. The graph snapshot records file sizes,
    so a 37,993-byte CRLF `orchestrator.py` can never match the 35,056-byte file
    a clone or a CI runner checks out - the snapshot would be refused on every
    cold instance and quietly fall back to the scan it exists to avoid.
    """
    try:
        return subprocess.run(
            ["git", "archive", "--format=tar", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return None


def _wanted_relative(relative: Path) -> bool:
    if any(part in SKIP_DIRS for part in relative.parts):
        return False
    return not (relative.name in SKIP_FILES or relative.suffix in SKIP_SUFFIXES)


def _extract(archive_bytes: bytes, out: Path) -> dict[str, int]:
    """Write the archive's blobs exactly as stored, then drop what must not ship."""
    copied = 0
    total = 0
    with tarfile.open(fileobj=io.BytesIO(archive_bytes)) as archive:
        for member in archive.getmembers():
            if not member.isfile():
                continue
            relative = Path(member.name)
            if not _wanted_relative(relative):
                continue
            source = archive.extractfile(member)
            if source is None:  # pragma: no cover - a file member always has data
                continue
            data = source.read()
            target = out / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            copied += 1
            total += len(data)
    return {"files": copied, "bytes": total}


def _copy_from_disk(out: Path) -> dict[str, Any]:
    """Fallback for a directory that is not a checkout: copy tracked files."""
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
