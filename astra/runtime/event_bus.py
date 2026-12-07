from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Any
from collections import defaultdict, deque
import contextlib


@dataclass
class RuntimeEvent:
    event_type: str
    payload: Any
    source: str = ""
    span_id: str = ""
    tags: dict[str, str] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class EventBus:
    """Pub/sub event bus for runtime events."""

    def __init__(self, max_log: int = 1000) -> None:
        self._subscribers: dict[str, list[Callable[[RuntimeEvent], None]]] = defaultdict(list)
        # Bounded: the SSE endpoint polls this twice a second for the life of
        # the dashboard, so an unbounded list grew forever and every poll copied
        # it in full.
        self._event_log: deque[RuntimeEvent] = deque(maxlen=max_log)
        # A monotonic total, because len() of a bounded deque stops growing:
        # using it as the cursor made the stream fall permanently silent after
        # `max_log` events (the cursor equalled the length forever).
        self._emitted = 0

    def subscribe(self, event_type: str, handler: Callable[[RuntimeEvent], None]) -> None:
        self._subscribers[event_type].append(handler)

    def unsubscribe(self, event_type: str, handler: Callable[[RuntimeEvent], None]) -> None:
        self._subscribers[event_type] = [h for h in self._subscribers[event_type] if h is not handler]

    def emit(self, event: RuntimeEvent) -> None:
        self._event_log.append(event)
        self._emitted += 1
        for handler in self._subscribers.get(event.event_type, ()):
            with contextlib.suppress(Exception):
                handler(event)

    def log(self) -> list[RuntimeEvent]:
        return list(self._event_log)

    @property
    def cursor(self) -> int:
        """The absolute position a new consumer should start from."""
        return self._emitted

    def log_since(self, index: int) -> tuple[list[RuntimeEvent], int]:
        """Events after absolute cursor `index`, plus the new cursor.

        The cursor counts every event ever emitted, not the length of the
        retained window. A cursor that has fallen behind the trimmed window (or
        past the end after a flush) gets the whole retained window once so the
        stream recovers instead of stalling.
        """
        events = list(self._event_log)
        window_start = self._emitted - len(events)
        cursor = self._emitted
        if index < window_start or index > cursor:
            return events, cursor
        if index == cursor:
            return [], cursor
        return events[index - window_start :], cursor

    def flush(self) -> None:
        self._event_log.clear()
