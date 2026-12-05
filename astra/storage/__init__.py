"""Storage backends.

Backends are imported on first access, not here, because importing this package
must not require every backend's dependency. A hosted instance runs SQLite only:
DuckDB's Linux build alone is larger than Vercel's 225 MB function limit, so a
module-level `import duckdb` here made the whole function fail to start.

`from astra.storage import DuckDBBackend` still works; it imports on demand.
"""

from importlib import import_module
from typing import Any

from astra.storage.backend import StorageBackend, StorageProvider
from astra.storage.repository_index_store import RepositoryIndexStore

__all__ = [
    "DuckDBBackend",
    "RepositoryIndexStore",
    "SQLiteBackend",
    "StorageBackend",
    "StorageProvider",
]

_LAZY = {
    "DuckDBBackend": "astra.storage.duckdb_backend",
    "SQLiteBackend": "astra.storage.sqlite_backend",
}


def __getattr__(name: str) -> Any:
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(import_module(module), name)


def __dir__() -> list[str]:
    return sorted(__all__)
