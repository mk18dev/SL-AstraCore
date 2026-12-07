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
from astra.parser.registry import build_default_parser_registry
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
    # The default registry wires the Python, JS/TS and Markdown adapters plus the
    # tree-sitter grammars that are installed; hand-rolling one here silently
    # dropped Go/Rust/Java/C/C++/C#/Ruby/PHP from every index the dashboard made.
    registry = build_default_parser_registry()
    home = astra_home()
    return DashboardState(
        orchestrator=RuntimeOrchestrator(parser_registry=registry),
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
