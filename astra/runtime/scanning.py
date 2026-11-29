"""The filesystem walk shared by runtime indexing and standalone scans.

The orchestrator and the repository scanner must agree on what is indexable,
otherwise `astra index` and a dashboard refresh disagree about the same tree.
They share the ignore engine and the walker; this module is the one call site
that turns them into a sorted list of absolute paths.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Sequence

from astra.scanner.filesystem_walker import FilesystemWalker
from astra.scanner.ignore_engine import IgnoreEngine


def scan_repo_files(
    root_path: str,
    file_extensions: Optional[Sequence[str]] = None,
) -> list[str]:
    """Enumerate indexable paths through the shared scanner pipeline.

    Both .astraignore and the supported root .gitignore patterns are applied
    consistently, and hidden directories are skipped.
    """
    root = Path(root_path)
    ignore = IgnoreEngine(
        str(root),
        respect_astraignore=True,
        respect_gitignore=True,
    )
    walker = FilesystemWalker(
        str(root),
        ignore,
        follow_symlinks=False,
        include_hidden=False,
    )
    suffixes = tuple(file_extensions or ())
    files = []
    for event in walker.walk():
        if event["type"] != "file":
            continue
        rel_path = event["rel_path"].replace("\\", "/")
        if suffixes and not rel_path.endswith(suffixes):
            continue
        files.append(event["path"])
    return sorted(files)
