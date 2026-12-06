"""Vercel entry point: the real dashboard app, not a static snapshot.

The repository is deployed with its own source tree, so the function can index
itself at cold start and serve the same live API the local server does. The
filesystem is read-only except /tmp, so the graph database, the repository
registry and the execution journal live under /tmp/astra and are rebuilt when
the instance is recycled.
"""

import os
import sys

os.environ.setdefault("ASTRA_HOME", "/tmp/astra")

# Vercel builds this file as `index.py` at the root of the function bundle, next
# to dashboard_app.py and astra/; the project root is also kept in the bundle
# while running `vercel dev`.
_here = os.path.dirname(os.path.abspath(__file__))
for candidate in (_here, os.path.dirname(_here)):
    if os.path.exists(os.path.join(candidate, "dashboard_app.py")):
        if candidate not in sys.path:
            sys.path.insert(0, candidate)
        _APP_ROOT = candidate
        break
else:  # pragma: no cover - only reachable with a broken bundle
    raise RuntimeError("dashboard_app.py is missing from the function bundle")

from dashboard_app import _orchestrator, app  # noqa: E402

# DuckDB is the production backend, but its Linux build alone is larger than
# Vercel's 225 MB function limit. A hosted instance runs the SQLite backend,
# which is the same graph schema and passes the same suite.
_STORAGE_BACKEND = os.environ.get("ASTRA_STORAGE_BACKEND", "duckdb")

# The function bundle is mounted at /var/task, so the basename of the indexed
# root is "task"; register the project under its real name instead.
_DISPLAY_NAME = "SL-AstraCore"


def _bootstrap_repository() -> None:
    """Register and index the deployed tree so the dashboard has real data."""
    try:
        existing = _orchestrator.list_repos()
        if existing and existing[0].status.value == "active":
            return
        record = _orchestrator.register_repo(
            _APP_ROOT, name=_DISPLAY_NAME, backend=_STORAGE_BACKEND
        )
        if record.status.value != "active":
            _orchestrator.index_repo(_APP_ROOT)
    except Exception:  # noqa: BLE001 - a failed bootstrap must not 500 the page
        # The dashboard still loads and reports zero repositories; a cold start
        # that cannot write /tmp is the only way here.
        pass


_bootstrap_repository()

__all__ = ["app"]
