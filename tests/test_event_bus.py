"""The event log used to grow without bound.

The SSE endpoint polls it twice a second for as long as a dashboard tab is
open, and each poll copied the whole list, so a long session grew the log
without limit and made every poll more expensive.
"""

import logging

from astra.runtime.event_bus import EventBus, RuntimeEvent


def _event(name: str = "index.started") -> RuntimeEvent:
    return RuntimeEvent(event_type=name, payload={}, source="test")


def test_the_log_is_bounded():
    logging.disable(logging.CRITICAL)
    bus = EventBus(max_log=50)
    for i in range(500):
        bus.emit(_event(f"e{i}"))
    assert len(bus.log()) == 50
    # The newest survive, the oldest are dropped.
    assert bus.log()[-1].event_type == "e499"
    assert bus.log()[0].event_type == "e450"


def test_log_since_returns_only_new_events():
    logging.disable(logging.CRITICAL)
    bus = EventBus()
    bus.emit(_event("first"))
    cursor = len(bus.log())

    bus.emit(_event("second"))
    bus.emit(_event("third"))

    new_events, new_cursor = bus.log_since(cursor)
    assert [e.event_type for e in new_events] == ["second", "third"]
    assert new_cursor == 3

    # Polling again with the new cursor yields nothing, not a repeat.
    again, _ = bus.log_since(new_cursor)
    assert again == []


def test_the_cursor_keeps_advancing_after_the_window_is_full():
    """The bug this pins: the cursor was len(deque), which stops growing once
    the deque is full, so after max_log events every poll returned nothing and
    the realtime panel went permanently silent."""
    logging.disable(logging.CRITICAL)
    bus = EventBus(max_log=10)
    for i in range(50):
        bus.emit(_event(f"e{i}"))

    assert bus.cursor == 50
    # A consumer that was already caught up still gets the events that arrive
    # after the window filled, which is what the old implementation lost.
    bus.emit(_event("e50"))
    fresh, cursor = bus.log_since(50)
    assert [e.event_type for e in fresh] == ["e50"]
    assert cursor == 51


def test_a_cursor_left_past_the_trim_point_does_not_hide_events():
    """After a flush or a trim the old cursor is out of range. Returning the
    whole retained window is correct; returning nothing would silently stall
    the stream."""
    logging.disable(logging.CRITICAL)
    bus = EventBus(max_log=10)
    for i in range(50):
        bus.emit(_event(f"e{i}"))

    new_events, cursor = bus.log_since(999)
    assert len(new_events) == 10
    assert cursor == 50

    # A cursor inside the retained window is an absolute position, so it
    # slices only the events after it.
    windowed, _ = bus.log_since(45)
    assert [e.event_type for e in windowed] == [f"e{i}" for i in range(45, 50)]

    # A cursor older than the window has lost events; the whole window comes
    # back once rather than a silently empty response.
    ancient, _ = bus.log_since(5)
    assert [e.event_type for e in ancient] == [f"e{i}" for i in range(40, 50)]


def test_flush_empties_the_log():
    logging.disable(logging.CRITICAL)
    bus = EventBus()
    bus.emit(_event())
    bus.flush()
    assert bus.log() == []
    # The cursor is monotonic: flushing drops the retained events but must not
    # rewind the positions a connected consumer has already seen.
    assert bus.cursor == 1
    assert bus.log_since(1) == ([], 1)
    assert bus.log_since(0) == ([], 1)


if __name__ == "__main__":
    import pytest

    raise SystemExit(pytest.main([__file__, "-q"]))
