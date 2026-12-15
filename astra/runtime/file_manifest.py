"""Durable per-file fingerprints that make an index incremental.

The manifest is the only memory of what the graph was built from. Without it a
restart re-parses every file; with a manifest that lies, a run deletes nodes for
a file it never read. Both rules the rest of the runtime depends on live here:

* A manifest that cannot be understood is treated as absent. A partial read
  would report a handful of ``previous`` stamps, which turns a full rebuild into
  a silent "everything else changed" run against a graph nobody verified.
* A write is atomic and fsynced. An interrupted save leaves the previous
  fingerprints in place instead of a truncated file that reads as "absent" and
  throws away the whole incremental history.

It lives outside the orchestrator so the snapshot builder, which needs the same
path, does not have to reach into a private static method to compute it.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile

from astra.core.logger import get_logger

logger = get_logger("astra.runtime.file_manifest")

#: ``(mtime_ns, size, sha256)`` per repository-relative file path.
Stamp = tuple[int, int, str]

#: Bumped when the on-disk shape changes; an older payload is ignored, not guessed at.
MANIFEST_VERSION = 1


def manifest_path(db_path: str) -> str:
    """The manifest that belongs to a repo's graph database."""
    return f"{db_path}.manifest.json"


def load_stamps(db_path: str) -> dict[str, Stamp]:
    """Load file fingerprints; a missing or corrupt manifest safely means "re-index"."""
    path = manifest_path(db_path)
    try:
        with open(path, "r", encoding="utf-8") as stream:
            payload = json.load(stream)
        if payload.get("version") != MANIFEST_VERSION or not isinstance(payload.get("files"), dict):
            return {}
        stamps: dict[str, Stamp] = {}
        for file_path, item in payload["files"].items():
            if not isinstance(item, dict):
                continue
            try:
                stamps[file_path] = (
                    int(item["mtime_ns"]),
                    int(item["size"]),
                    str(item["sha256"]),
                )
            except (KeyError, TypeError, ValueError):
                continue
        return stamps
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, TypeError) as exc:
        logger.warning("could not read incremental manifest %s: %s", path, exc)
        return {}


def save_stamps(db_path: str, stamps: dict[str, Stamp]) -> None:
    """Atomically persist fingerprints for the graph that was just committed."""
    path = manifest_path(db_path)
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(
        prefix=".astra-manifest-",
        suffix=".tmp",
        dir=directory,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(
                {
                    "version": MANIFEST_VERSION,
                    "files": {
                        file_path: {
                            "mtime_ns": stamp[0],
                            "size": stamp[1],
                            "sha256": stamp[2],
                        }
                        for file_path, stamp in sorted(stamps.items())
                    },
                },
                stream,
                sort_keys=True,
                separators=(",", ":"),
            )
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except Exception:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise
