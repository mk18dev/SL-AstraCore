"""Durable repository registry.

The in-memory dict was the reason `astra context` re-indexed the whole
repository on every invocation: a fresh process started with no record, saw a
registered path as unknown, and walked the tree again. The graph and its
manifest were already durable; only the list of repositories was not.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timezone
from typing import Sequence

from astra.core.logger import get_logger
from astra.runtime.models import RepoRecord, RepoStatus

logger = get_logger("astra.runtime.repo_registry")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS repos (
    root_path TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    storage_backend TEXT NOT NULL,
    db_path TEXT NOT NULL,
    status TEXT NOT NULL,
    file_count INTEGER NOT NULL DEFAULT 0,
    node_count INTEGER NOT NULL DEFAULT 0,
    edge_count INTEGER NOT NULL DEFAULT 0,
    last_indexed TEXT,
    error TEXT,
    warnings TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
)
"""


class RepoRegistry:
    """Small SQLite table beside the per-repo databases."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        directory = os.path.dirname(db_path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        self._lock = threading.Lock()
        with closing(self._connect()) as connection, connection:
            connection.execute(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path, timeout=30.0)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        return connection

    def load(self) -> list[RepoRecord]:
        try:
            with self._lock, closing(self._connect()) as connection, connection:
                rows = connection.execute(
                    "SELECT root_path, name, storage_backend, db_path, status, "
                    "file_count, node_count, edge_count, last_indexed, error, warnings "
                    "FROM repos ORDER BY updated_at"
                ).fetchall()
        except sqlite3.Error as exc:
            logger.warning("could not read the repository registry: %s", exc)
            return []

        records: list[RepoRecord] = []
        for row in rows:
            try:
                status = RepoStatus(row[4])
            except ValueError:
                status = RepoStatus.REGISTERED
            if status == RepoStatus.INDEXING:
                status = RepoStatus.REGISTERED
            try:
                warnings = json.loads(row[10] or "[]")
            except (TypeError, json.JSONDecodeError):
                warnings = []
            records.append(
                RepoRecord(
                    root_path=str(row[0]),
                    name=str(row[1]),
                    storage_backend=str(row[2]),
                    db_path=str(row[3]),
                    status=status,
                    file_count=int(row[5] or 0),
                    node_count=int(row[6] or 0),
                    edge_count=int(row[7] or 0),
                    last_indexed=row[8],
                    error=row[9],
                    warnings=list(warnings) if isinstance(warnings, list) else [],
                )
            )
        return records

    def upsert(self, record: RepoRecord) -> None:
        if record.status == RepoStatus.INDEXING:
            return
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, closing(self._connect()) as connection, connection:
            connection.execute(
                "INSERT INTO repos (root_path, name, storage_backend, db_path, status, "
                "file_count, node_count, edge_count, last_indexed, error, warnings, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(root_path) DO UPDATE SET "
                "name=excluded.name, storage_backend=excluded.storage_backend, "
                "db_path=excluded.db_path, status=excluded.status, "
                "file_count=excluded.file_count, node_count=excluded.node_count, "
                "edge_count=excluded.edge_count, last_indexed=excluded.last_indexed, "
                "error=excluded.error, warnings=excluded.warnings, updated_at=excluded.updated_at",
                (
                    record.root_path,
                    record.name,
                    record.storage_backend,
                    record.db_path,
                    record.status.value,
                    record.file_count,
                    record.node_count,
                    record.edge_count,
                    record.last_indexed,
                    record.error,
                    json.dumps(list(record.warnings)[:100], ensure_ascii=False),
                    now,
                ),
            )

    def delete(self, root_path: str) -> None:
        with self._lock, closing(self._connect()) as connection, connection:
            connection.execute("DELETE FROM repos WHERE root_path = ?", (root_path,))

    def counts(self) -> Sequence[tuple[str, int]]:
        with self._lock, closing(self._connect()) as connection, connection:
            return connection.execute("SELECT status, COUNT(*) FROM repos GROUP BY status").fetchall()
