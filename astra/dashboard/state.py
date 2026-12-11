"""Process-wide dashboard state, created once at import.

Everything mutable that the HTTP layer shares lives here, so the route modules
receive the same orchestrator, journal, bus and metric collector the assembly
module and the deployment entry point see.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from astra.core.paths import astra_home
from astra.runtime.event_bus import EventBus, RuntimeEvent
from astra.runtime.journal import ExecutionJournal
from astra.runtime.metrics import MetricsCollector
from astra.runtime.orchestrator import RuntimeOrchestrator

#: Repository root: dashboard_real.html, static/, favicon and manifest ship here.
PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass
class DashboardState:
    """The singletons a dashboard request may touch."""

    orchestrator: RuntimeOrchestrator
    token: str
    journal: ExecutionJournal
    event_bus: EventBus
    metrics: MetricsCollector
    started_at: datetime


def _build_state() -> DashboardState:
    # Imported here: security reads this module's ``state`` at request time, so
    # a module-level import in both directions would close a cycle.
    from astra.dashboard.security import resolve_token

    token, _auth_required = resolve_token()
    # The orchestrator builds the default registry (Python, JS/TS, Markdown plus
    # the tree-sitter grammars that are installed) on first use. Hand-rolling a
    # registry here silently dropped Go/Rust/Java/C/C++/C#/Ruby/PHP from every
    # index the dashboard made; building it at import time instead paid for
    # loading those grammars on every cold start that only served the shell.
    home = astra_home()
    return DashboardState(
        orchestrator=RuntimeOrchestrator(),
        token=token,
        journal=ExecutionJournal(str(home / "dashboard_journal.jsonl")),
        event_bus=EventBus(),
        metrics=MetricsCollector(),
        started_at=datetime.now(timezone.utc),
    )


state = _build_state()


def emit(event_type: str, payload: dict, source: str = "dashboard") -> None:
    """Publish a runtime event on the shared bus."""
    state.event_bus.emit(RuntimeEvent(event_type=event_type, payload=payload, source=source))
