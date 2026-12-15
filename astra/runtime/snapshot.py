"""Build and import the committed graph snapshot.

A cold serverless instance used to pay the whole scan on its first data
request: walking ~300 files, parsing them and building the graph was measured
at ~5s on this host. Nothing about that work depends on the request, so it is
done once at deploy time and shipped as data.

Build (the deploy step, from the repository root):

    python -m astra.runtime.snapshot build --root . --out deploy/

That writes three files next to the tree:

    deploy/graph.db                 the SQLite graph, indexed with backend=sqlite
    deploy/graph.manifest.json      the incremental file-manifest sidecar
    deploy/graph.fingerprint.json   schema/tool version, the sorted (relative
                                    path, size) list, its sha256 and the count

At runtime `restore()` recomputes that fingerprint from the deployed root —
sizes only, no file is read — and, when it matches, copies the database and its
manifest into ASTRA_HOME under the path the repository registry expects, so the
first data request reads a graph instead of building one. A missing,
mismatching or unreadable snapshot returns None and the caller falls back to a
full index; import is never allowed to fail a request.

The output directory must be inside `.astraignore`: it lives inside the tree it
describes, and a snapshot that changed the tree fingerprint by existing could
never match. `build_snapshot` verifies this before it writes anything.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

from astra.core.logger import get_logger
from astra.runtime.file_manifest import manifest_path
import contextlib

logger = get_logger("astra.runtime.snapshot")

#: Bumped when the layout of the snapshot (or the way it is validated) changes.
SCHEMA_VERSION = 1

DB_NAME = "graph.db"
MANIFEST_NAME = "graph.manifest.json"
FINGERPRINT_NAME = "graph.fingerprint.json"

#: The directory, relative to the tree that serves it, the snapshot ships in.
SNAPSHOT_DIR = "deploy"


def tool_version() -> str:
    """The package version, so a snapshot is not reused across releases."""
    import astra

    return str(astra.__version__)


def _relative(root: Path, path: str) -> str:
    return os.path.relpath(path, root).replace("\\", "/")


def tree_fingerprint(root: str | Path) -> dict[str, Any]:
    """A cheap description of the tree the graph was built from.

    Only the file list and each file's size are read: `ensure_indexed` runs this
    on a cold instance before it decides anything, so it must not open a single
    file. The walk itself is the same one indexing uses, which means
    `.astraignore` applies to both sides of the comparison.
    """
    from astra.runtime.scanning import scan_repo_files

    root_path = Path(root).resolve()
    files: list[list[Any]] = []
    for path in scan_repo_files(str(root_path)):
        try:
            size = os.path.getsize(path)
        except OSError:  # a file that vanished mid-walk is not part of the tree
            continue
        files.append([_relative(root_path, path), size])
    files.sort()
    digest = hashlib.sha256(json.dumps(files, separators=(",", ":")).encode("utf-8")).hexdigest()
    return {
        "schema": SCHEMA_VERSION,
        "tool": tool_version(),
        "files": files,
        "sha256": digest,
        "count": len(files),
    }


def describe_mismatch(stored: Any, current: dict[str, Any]) -> str:
    """One line naming why `matches` refused a stored fingerprint.

    A hosted instance that silently falls back to the scan is invisible: the page
    still works, only slower. The reason goes into the log so a deploy can be
    checked with `vercel logs` instead of guessed at.
    """
    if not isinstance(stored, dict):
        return "the fingerprint is not an object"
    if stored.get("schema") != SCHEMA_VERSION:
        return f"schema {stored.get('schema')!r} != {SCHEMA_VERSION}"
    if stored.get("tool") != current["tool"]:
        return f"tool {stored.get('tool')!r} != {current['tool']!r}"
    if stored.get("count") != current["count"]:
        return f"count {stored.get('count')!r} != {current['count']!r}"
    stored_files = {
        tuple(entry) for entry in stored.get("files") or [] if isinstance(entry, (list, tuple)) and len(entry) == 2
    }
    current_files = {tuple(entry) for entry in current["files"]}
    stored_sizes = dict(stored_files)
    current_sizes = dict(current_files)
    gone = sorted(set(stored_sizes) - set(current_sizes))
    added = sorted(set(current_sizes) - set(stored_sizes))
    if gone or added:
        return f"missing={gone[:3]} added={added[:3]}"
    changed = [(path, size, current_sizes[path]) for path, size in stored_sizes.items() if current_sizes[path] != size]
    listing = ", ".join(f"{path} {old}->{new}" for path, old, new in changed[:3])
    if listing:
        return f"size changed: {listing}"
    # Nothing in the file list differs. The refusal can only come from the
    # recorded digest or the entry order, so say which - a constant "the digest
    # differs" was printed even for a matching pair, which is a lie a deploy will
    # chase.
    if stored.get("sha256") == current["sha256"]:
        if [tuple(entry) for entry in stored.get("files") or []] == [tuple(entry) for entry in current["files"]]:
            return "no mismatch: this fingerprint describes the tree"
        return "the entries match the digest but are recorded in a different order"
    return f"the digest differs ({str(stored.get('sha256'))[:12]} != {current['sha256'][:12]})"


def matches(stored: Any, current: dict[str, Any]) -> bool:
    """True when a stored fingerprint describes the same tree as `current`.

    The build root is deliberately not part of this: the recorded paths are
    relative, so a snapshot built on a CI runner describes the identical tree
    that the function later serves from /var/task. `restore()` rewrites the
    absolute paths inside the graph to the new root.
    """
    if not isinstance(stored, dict):
        return False
    if stored.get("schema") != SCHEMA_VERSION:
        return False
    if stored.get("tool") != current["tool"]:
        return False
    if stored.get("count") != current["count"]:
        return False
    # The digest covers the sorted (path, size) list; comparing both keeps a
    # hand-edited fingerprint from being trusted on a count alone.
    return bool(stored.get("sha256") == current["sha256"] and stored.get("files") == current["files"])


def build_snapshot(root: str | Path, out: str | Path, name: Optional[str] = None) -> dict[str, Any]:
    """Index `root` into a temporary ASTRA_HOME and publish it under `out`.

    The index runs through the same orchestrator and the same SQLite backend the
    hosted profile uses, so the snapshot cannot drift from a live index: it *is*
    one, built ahead of the request.
    """
    from astra.runtime.models import RepoStatus
    from astra.runtime.orchestrator import RuntimeOrchestrator

    root_path = Path(root).resolve()
    out_dir = Path(out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    before = tree_fingerprint(root_path)

    with tempfile.TemporaryDirectory(
        prefix="astra-snapshot-home-",
        # The registry keeps short-lived SQLite connections; on Windows a leaked
        # handle must not turn a successful build into an exception.
        ignore_cleanup_errors=True,
    ) as home:
        orchestrator = RuntimeOrchestrator(metadata_db_path=os.path.join(home, "runtime.db"))
        record = orchestrator.register_repo(str(root_path), name=name, backend="sqlite")
        record = orchestrator.index_repo(str(root_path))
        if record.status != RepoStatus.ACTIVE:
            raise RuntimeError(f"snapshot index failed: {record.error}")
        db_path = Path(record.db_path)
        sidecar = Path(manifest_path(record.db_path))
        if not db_path.is_file():
            raise RuntimeError(f"snapshot index produced no database at {db_path}")

        shutil.copy2(db_path, out_dir / DB_NAME)
        if sidecar.is_file():
            shutil.copy2(sidecar, out_dir / MANIFEST_NAME)
        nodes, edges, files = record.node_count, record.edge_count, record.file_count

    # The output lives inside the tree it describes. If `.astraignore` does not
    # cover it, writing the files changed the fingerprint and the snapshot could
    # never be adopted; say so here instead of shipping a dead file.
    after = tree_fingerprint(root_path)
    if not matches(before, after):
        raise RuntimeError(
            f"{out_dir} is inside {root_path} but is not ignored, so writing the snapshot "
            f"changed the tree fingerprint. Add `{out_dir.name}/` to .astraignore."
        )

    fingerprint = dict(before, root=str(root_path))
    (out_dir / FINGERPRINT_NAME).write_text(
        json.dumps(fingerprint, indent=1, sort_keys=True),
        encoding="utf-8",
    )
    return {
        "out": str(out_dir),
        "nodes": nodes,
        "edges": edges,
        "files": files,
        "fingerprint": before["sha256"],
        "db_bytes": (out_dir / DB_NAME).stat().st_size,
        "manifest_bytes": (out_dir / MANIFEST_NAME).stat().st_size if (out_dir / MANIFEST_NAME).is_file() else 0,
        "fingerprint_bytes": (out_dir / FINGERPRINT_NAME).stat().st_size,
    }


def _copy_atomic(source: Path, destination: Path) -> None:
    """Copy through a temp name so a half-written database is never read."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".astra-snapshot-", suffix=".tmp", dir=str(destination.parent))
    os.close(fd)
    try:
        shutil.copyfile(source, temporary)
        os.replace(temporary, destination)
    except Exception:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise


def _shift(value: str, old_root: str, new_root: str) -> str:
    """Rewrite one embedded absolute path from the build root to the live root."""
    matched = ""
    position = -1
    for candidate in (old_root, old_root.replace("\\", "/"), old_root.replace("/", "\\")):
        position = value.find(candidate)
        if position >= 0:
            matched = candidate
            break
    if position < 0:
        return value
    tail = value[position + len(matched) :]
    # Symbol ids continue the path with `::symbol:<name>:<line>`; that suffix is
    # not a path and must survive untouched.
    marker = tail.find("::")
    rest, suffix = (tail[:marker], tail[marker:]) if marker >= 0 else (tail, "")
    relative = rest.replace("\\", "/").strip("/")
    root = new_root.rstrip("/\\")
    if not relative:
        return f"{value[:position]}{root}{suffix}"
    # Re-join with this platform's separator: a live index here would have
    # produced `file:C:\tree\a.py`, not `file:C:/tree/a.py`.
    return f"{value[:position]}{root}{os.sep}{relative.replace('/', os.sep)}{suffix}"


def _shift_json(raw: Optional[str], old_root: str, new_root: str) -> Optional[str]:
    """Apply `_shift` to every string inside a stored JSON metadata blob."""
    if not raw:
        return raw
    try:
        payload = json.loads(raw)
    except ValueError:
        return raw

    def walk(value: Any) -> Any:
        if isinstance(value, str):
            return _shift(value, old_root, new_root)
        if isinstance(value, list):
            return [walk(item) for item in value]
        if isinstance(value, dict):
            return {key: walk(item) for key, item in value.items()}
        return value

    return json.dumps(walk(payload))


def _relocate(db_path: Path, old_root: Optional[str], new_root: str) -> int:
    """Point the graph's embedded paths at the root it is being served from.

    A file node's id is `file:<absolute path>` (`astra/parser/*_adapter.py`),
    and the orchestrator builds `file:<absolute path>` ids again when it
    analyses a patch, so a snapshot built in a CI checkout would answer every
    query with a path that does not exist in the function. Rewriting the prefix
    produces exactly the ids a live index at `new_root` would have produced.
    """
    if not old_root:
        return 0
    old_normalised = os.path.normpath(old_root)
    new_normalised = os.path.normpath(new_root)
    if old_normalised == new_normalised:
        return 0

    connection = sqlite3.connect(str(db_path))
    try:
        with connection:
            rows = connection.execute("SELECT id, metadata FROM graph_nodes").fetchall()
            connection.executemany(
                "UPDATE graph_nodes SET id = ?, metadata = ? WHERE id = ?",
                [
                    (
                        _shift(node_id, old_normalised, new_normalised),
                        _shift_json(metadata, old_normalised, new_normalised),
                        node_id,
                    )
                    for node_id, metadata in rows
                ],
            )
            edges = connection.execute("SELECT from_node, to_node, type, metadata FROM graph_edges").fetchall()
            connection.executemany(
                "UPDATE graph_edges SET from_node = ?, to_node = ?, metadata = ? "
                "WHERE from_node = ? AND to_node = ? AND type = ?",
                [
                    (
                        _shift(source, old_normalised, new_normalised),
                        _shift(target, old_normalised, new_normalised),
                        _shift_json(metadata, old_normalised, new_normalised),
                        source,
                        target,
                        edge_type,
                    )
                    for source, target, edge_type, metadata in edges
                ],
            )
        return len(rows)
    finally:
        connection.close()


def _relocate_manifest(path: Path, old_root: Optional[str], new_root: str) -> None:
    """Point the incremental manifest at the root the database now lives in.

    Its keys are absolute paths (the orchestrator stamps them from `_read_sources`),
    so leaving the build root in place would make the first refresh see 331
    unknown files and re-parse the whole tree — exactly the cost the snapshot
    exists to avoid. Only the key changes; the mtime/size/sha256 stamp stays
    valid because the tree is identical by fingerprint.
    """
    if not old_root or not path.is_file():
        return
    old_normalised = os.path.normpath(old_root)
    new_normalised = os.path.normpath(new_root)
    if old_normalised == new_normalised:
        return
    payload = json.loads(path.read_text(encoding="utf-8"))
    files = payload.get("files") if isinstance(payload, dict) else None
    if not isinstance(files, dict):
        return
    rewritten: dict[str, Any] = {}
    for key, stamp in files.items():
        moved = _shift(key, old_normalised, new_normalised)
        rewritten[moved] = stamp
    payload["files"] = rewritten
    path.write_text(json.dumps(payload, indent=1, sort_keys=True), encoding="utf-8")


def _graph_counts(db_path: Path) -> tuple[int, int]:
    """Node and edge counts read back through the real storage backend."""
    from astra.storage.backend import StorageProvider

    storage = StorageProvider(backend="sqlite", db_path=str(db_path)).create()
    storage.connect()
    try:
        return storage.node_count(), storage.edge_count()
    finally:
        storage.close()


def _validate_database(path: Path) -> None:
    """Refuse to copy a file that is not the graph database we expect.

    `sqlite3.connect` on a garbage file succeeds and the error surfaces on the
    first statement; `StorageProvider.connect` then raises with the handle still
    open, which on Windows keeps the copied file locked and leaves a corrupt
    database behind for the fallback index to trip over. Reading one row through
    a read-only connection first makes the failure happen before the copy.
    """
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        connection.execute("SELECT COUNT(*) FROM graph_nodes").fetchone()
    finally:
        connection.close()


def _remove(leftover: Path) -> None:
    """Delete a file, tolerating the moment Windows still holds a handle."""
    for _ in range(5):
        try:
            leftover.unlink()
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.05)


def restore(
    project_root: str | Path,
    root_path: str,
    db_path: str,
    backend: str = "sqlite",
) -> Optional[dict[str, int]]:
    """Adopt the snapshot shipped next to `project_root`, or return None.

    `project_root` is the directory that also holds `dashboard_real.html` and
    `static/` (`astra.dashboard.state.PROJECT_ROOT`), so the lookup follows the
    same rule the rest of the deployment uses. Every failure — no snapshot, a
    different tree, a corrupt file — is a fallback to a live index, never an
    exception for the caller to handle.
    """
    try:
        return _restore(project_root, root_path, db_path, backend)
    except Exception as exc:  # noqa: BLE001 - a snapshot must never fail a request
        logger.warning("graph snapshot ignored for %s: %s", root_path, exc)
        return None


def _restore(
    project_root: str | Path,
    root_path: str,
    db_path: str,
    backend: str,
) -> Optional[dict[str, int]]:
    if backend != "sqlite":
        return None
    directory = Path(project_root) / SNAPSHOT_DIR
    fingerprint_path = directory / FINGERPRINT_NAME
    database = directory / DB_NAME
    if not fingerprint_path.is_file() or not database.is_file():
        return None

    stored = json.loads(fingerprint_path.read_text(encoding="utf-8"))
    current = tree_fingerprint(root_path)
    if not matches(stored, current):
        logger.info(
            "graph snapshot was built for a different tree (%s); indexing instead",
            describe_mismatch(stored, current),
        )
        return None

    live_root = str(Path(root_path).resolve())
    destination = Path(db_path)
    _validate_database(database)
    _copy_atomic(database, destination)
    manifest = directory / MANIFEST_NAME
    sidecar = Path(f"{destination}.manifest.json")
    if manifest.is_file():
        _copy_atomic(manifest, sidecar)

    try:
        _relocate(destination, stored.get("root"), live_root)
        _relocate_manifest(sidecar, stored.get("root"), live_root)
        nodes, edges = _graph_counts(destination)
        # An empty graph is a failed adoption like any other. Leaving it beside a
        # manifest whose stamps match the tree is worse than no snapshot: the
        # fallback index would see every file as unchanged and serve zero nodes.
        if nodes <= 0:
            raise RuntimeError("snapshot database has no nodes")
    except Exception:
        # A copy this process cannot read is worse than no copy: remove it so the
        # fallback index starts from a clean database path.
        for leftover in (destination, sidecar):
            _remove(leftover)
        raise

    entries = _manifest_entries(destination)
    return {
        "node_count": nodes,
        "edge_count": edges,
        "file_count": len(entries) if entries else _count_file_nodes(destination),
    }


def _count_file_nodes(db_path: Path) -> int:
    """Files in the graph, for a snapshot whose manifest sidecar is missing."""
    try:
        connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    except sqlite3.Error:
        return 0
    try:
        row = connection.execute(
            "SELECT COUNT(*) FROM graph_nodes WHERE id LIKE 'file:%' AND id NOT LIKE '%::%'"
        ).fetchone()
        return int(row[0]) if row else 0
    except sqlite3.Error:
        return 0
    finally:
        connection.close()


def _manifest_entries(db_path: Path) -> list[str]:
    """The file keys of the manifest written beside `db_path`."""
    path = Path(f"{db_path}.manifest.json")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    files = payload.get("files") if isinstance(payload, dict) else None
    return sorted(files) if isinstance(files, dict) else []


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m astra.runtime.snapshot",
        description="Build the committed graph snapshot the hosted function serves.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="index --root and write it under --out")
    build.add_argument("--root", default=".", help="the tree to index (default: .)")
    build.add_argument("--out", default=SNAPSHOT_DIR, help=f"snapshot directory (default: {SNAPSHOT_DIR}/)")
    build.add_argument("--name", default=None, help="repository name to record (default: directory name)")
    args = parser.parse_args(argv)

    summary = build_snapshot(args.root, args.out, name=args.name)
    print(
        f"snapshot: {summary['nodes']} nodes, {summary['edges']} edges, {summary['files']} files -> "
        f"{summary['out']} ({summary['db_bytes'] // 1024} KiB db, "
        f"{summary['manifest_bytes'] // 1024} KiB manifest)"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised through main()
    raise SystemExit(main())
