"""SL-AstraCore Dashboard — application assembly.

The HTTP surface is split across ``astra/dashboard/routes/`` by domain; this
module creates the app, installs the middleware and keeps the historical
module-level names (``app``, ``state``, ``_orchestrator``, ...) importable by
the CLI, the deployment entry point and the tests.
"""

from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from astra.dashboard.routes import (
    agent,
    graph,
    patch,
    providers,
    repos,
    system,
)
from astra.dashboard.security import (
    _MAX_BODY_BYTES,
    _MAX_PATCH_TEXT_CHARS,
    _token_registry,
    install_middleware,
    resolve_token as _resolve_token,
)
from astra.dashboard.state import PROJECT_ROOT, state
from astra.graph.sampling import connected_sample as _connected_sample
from astra.graph.sampling import is_annotation as _is_annotation
from astra.graph.sampling import is_generated as _is_generated
from astra.runtime.journal import ExecutionJournal

# The names below are the module's historical surface: the CLI, the deploy
# entry point and the route-audit tests import them from here even though the
# routes now live in astra.dashboard.*. Keeping them listed makes the re-export
# intentional for linters instead of looking like a leftover import.
__all__ = [
    "ExecutionJournal",
    "_ACCESS_TOKEN",
    "_AUTH_REQUIRED",
    "_MAX_BODY_BYTES",
    "_MAX_PATCH_TEXT_CHARS",
    "_connected_sample",
    "_event_bus",
    "_is_annotation",
    "_is_generated",
    "_journal",
    "_metrics",
    "_orchestrator",
    "_resolve_token",
    "app",
    "state",
]

app = FastAPI(
    title="SL-AstraCore",
    docs_url=None,
    redoc_url=None,
    openapi_url="/openapi.json",
)

# ── State, re-exported for the CLI, the deploy entry point and the tests ──
_orchestrator = state.orchestrator
_journal = state.journal
_metrics = state.metrics
_event_bus = state.event_bus
_ACCESS_TOKEN = state.token
# Reads are public; every write still needs a token. The name is historical and
# kept because the CLI and the deploy entry point import it.
_AUTH_REQUIRED = True

install_middleware(app)


def _attach_router(router) -> None:
    """Add a domain router's routes to the app, eagerly.

    ``app.include_router`` has been lazy since FastAPI 0.165: it appends an
    ``_IncludedRouter`` placeholder and only flattens it while routing. The
    dashboard's own /docs page and the route-audit tests read ``app.routes``
    to enumerate the API, so the routes are attached directly here. They carry
    their full ``/api/...`` paths and need no prefix, dependencies or response
    defaults, which is the only work ``include_router`` would have done.
    """
    for route in router.routes:
        app.router.routes.append(route)


for _router in (system.router, repos.router, graph.router, patch.router, agent.router, providers.router):
    _attach_router(_router)

app.mount("/static", StaticFiles(directory=str(PROJECT_ROOT / "static")), name="static")


def _server_host() -> str:
    """Bind to loopback by default; opt into network exposure explicitly."""
    return os.environ.get("ASTRA_HOST", "127.0.0.1")


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8780"))
    print("\n  SL-AstraCore Observatory")
    print(f"  Open  http://127.0.0.1:{port}/")
    if not os.environ.get("ASTRA_TOKEN"):
        print(f"  Write token: {_ACCESS_TOKEN}")
    else:
        print("  Write token: loaded from ASTRA_TOKEN")
    roles = _token_registry().roles
    print("  Roles: " + ", ".join(sorted(roles)) + " (ASTRA_OPERATOR_TOKEN / ASTRA_READONLY_TOKEN optional)")
    print("  (reads are public; writes need the token)\n")
    uvicorn.run(app, host=_server_host(), port=port)
