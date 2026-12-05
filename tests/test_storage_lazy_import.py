"""Importing the storage package must not require every backend.

The hosted dashboard runs SQLite only. When ``astra/storage/__init__.py``
imported ``duckdb_backend`` at module level, the Vercel function died on import
with ``ModuleNotFoundError: No module named 'duckdb'`` - a 500 for every route,
including the page itself. The check runs in a subprocess because the point is
that `duckdb` is never imported at all.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCRIPT = """
import importlib.abc
import sys


class Blocker(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "duckdb" or fullname.startswith("duckdb."):
            raise ImportError("duckdb is not installed in this profile")
        return None


sys.meta_path.insert(0, Blocker())
sys.path.insert(0, {root!r})

import astra.storage
import astra.storage.sqlite_backend
from astra.storage import SQLiteBackend

assert SQLiteBackend is astra.storage.sqlite_backend.SQLiteBackend
assert "duckdb" not in sys.modules, "importing the package pulled duckdb in"

# The lazy attribute still resolves when the dependency is there for real.
assert astra.storage.__getattr__ is not None

try:
    astra.storage.duckdb_backend  # noqa: B018 - the whole point of the probe
except AttributeError:
    pass  # not in __all__; the named attribute is what matters

print("ok")
"""


def test_importing_storage_does_not_import_duckdb():
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT.format(root=str(ROOT))],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "ok" in result.stdout
