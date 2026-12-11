"""System surfaces: status/health shapes, snapshot/log/timeline limits, SSE end.

The dashboard reads these on a timer, so their contract is what the page draws:
counters and timestamped points from the collector, the last N events from the
bus in both the raw and the timeline shape, and a stream that starts at the
current cursor (never replaying the retained window) and stops when the client
goes away.
"""

from __future__ import annotations

import asyncio
import json

import pytest

import dashboard_app as da
from astra.dashboard.routes import system as system_routes
from astra.runtime.event_bus import EventBus, RuntimeEvent
from astra.runtime.metrics import MetricsCollector


@pytest.fixture
def client(auth_client):
    return auth_client


# ── /api/status and /api/health ────────────────────────────────────────


def test_status_describes_the_runtime_and_the_parser_registry(client):
    body = client.get("/api/status").json()

    assert body["status"] == "healthy"
    assert body["runtime"] == "active"
    assert isinstance(body["repos"], int)
    assert isinstance(body["nodes"], int)
    assert isinstance(body["edges"], int)
    assert isinstance(body["memory_mb"], (int, float))
    assert body["parsers"]["languages"], "the live registry must name its languages"
    assert body["parsers"]["extensions"]
    assert all(isinstance(language, str) for language in body["parsers"]["languages"])
    assert isinstance(body["repos_detail"], list)
    assert set(body["metrics"]) == {"counters", "snapshots"}
    assert isinstance(body["metrics"]["counters"], dict)
    assert isinstance(body["metrics"]["snapshots"], list)
    assert isinstance(body["events"], list)
    assert len(body["events"]) <= 20


def test_status_events_are_json_safe(client):
    da.state.event_bus.emit(RuntimeEvent(event_type="status_probe", payload={"n": 1}, source="tests"))

    events = client.get("/api/status").json()["events"]
    matching = [event for event in events if event["event_type"] == "status_probe"]
    assert matching, "the event that was just emitted must be in the last 20"
    assert set(matching[-1]) == {"event_type", "payload", "source", "span_id", "tags", "timestamp"}
    assert matching[-1]["payload"] == {"n": 1}
    assert matching[-1]["source"] == "tests"


def test_health_reports_each_component_and_the_process(client):
    body = client.get("/api/health").json()

    assert body["status"] in {"healthy", "degraded", "unhealthy"}
    assert set(body["checks"]) == {"status", "components", "system"}
    assert body["checks"]["status"] == body["status"]
    assert body["checks"]["system"]["pid"] == body["system"]["pid"]
    assert body["checks"]["system"]["threads"] == body["system"]["threads"]
    for component in body["checks"]["components"].values():
        assert set(component) == {"status", "message", "latency_ms", "last_check"}
    assert "memory_rss_mb" in body["system"]
    assert body["system"]["pid"] > 0


# ── /api/metrics/snapshot ──────────────────────────────────────────────


def test_metrics_snapshot_returns_timestamped_points(client, monkeypatch):
    collector = MetricsCollector()
    monkeypatch.setattr(da.state, "metrics", collector)
    collector.increment("probe", tags={"suite": "coverage"})
    collector.gauge("resident_mb", 12.5)

    body = client.get("/api/metrics/snapshot").json()
    assert [point["name"] for point in body] == ["counter:probe", "gauge:resident_mb"]
    for point in body:
        assert set(point) == {"name", "value", "tags", "timestamp"}
        assert isinstance(point["timestamp"], (int, float))
    assert body[0]["value"] == 1
    assert body[0]["tags"] == {"suite": "coverage"}
    assert body[1]["value"] == 12.5
    assert body[1]["tags"] == {}


def test_metrics_snapshot_is_empty_before_any_activity(client, monkeypatch):
    monkeypatch.setattr(da.state, "metrics", MetricsCollector())

    assert client.get("/api/metrics/snapshot").json() == []
    status = client.get("/api/status").json()
    assert status["metrics"] == {"counters": {}, "snapshots": []}


# ── /api/logs and /api/timeline ────────────────────────────────────────


def test_logs_and_timeline_honour_the_limit_and_keep_their_shape(client, monkeypatch):
    bus = EventBus()
    monkeypatch.setattr(da.state, "event_bus", bus)
    for index in range(5):
        bus.emit(RuntimeEvent(event_type=f"probe_{index}", payload={"n": index}, source="tests"))

    logs = client.get("/api/logs", params={"limit": 2}).json()
    assert [entry["event"] for entry in logs] == ["probe_3", "probe_4"]
    assert set(logs[0]) == {"timestamp", "event", "data"}
    assert logs[0]["data"] == {"n": 3}

    timeline = client.get("/api/timeline", params={"limit": 3}).json()
    assert [entry["event"] for entry in timeline] == ["probe_2", "probe_3", "probe_4"]
    assert set(timeline[0]) == {"timestamp", "event", "detail", "source"}
    assert timeline[0]["detail"] == {"n": 2}
    assert timeline[0]["source"] == "tests"


def test_logs_and_timeline_are_empty_before_any_event(client, monkeypatch):
    monkeypatch.setattr(da.state, "event_bus", EventBus())

    assert client.get("/api/logs").json() == []
    assert client.get("/api/timeline").json() == []


# ── /api/stream ────────────────────────────────────────────────────────


class _DisconnectingRequest:
    """A request that reports the client gone after `alive` checks."""

    def __init__(self, alive: int = 1):
        self.alive = alive
        self.checks = 0

    async def is_disconnected(self) -> bool:
        self.checks += 1
        return self.checks > self.alive


def test_the_stream_never_replays_events_that_precede_it(monkeypatch):
    """/api/stream starts at the absolute cursor, not at len(retained window)."""
    bus = EventBus()
    monkeypatch.setattr(da.state, "event_bus", bus)
    bus.emit(RuntimeEvent(event_type="already_happened", payload={"n": 0}, source="tests"))

    request = _DisconnectingRequest(alive=1)

    async def drain():
        response = await system_routes.event_stream(request)  # type: ignore[arg-type]
        return [frame async for frame in response.body_iterator]

    frames = asyncio.run(drain())
    assert frames == [], "a new stream must not resend the event it started after"
    assert request.checks >= 2


def test_the_stream_stops_when_the_client_disconnects(monkeypatch):
    bus = EventBus()
    monkeypatch.setattr(da.state, "event_bus", bus)
    request = _DisconnectingRequest(alive=0)

    async def drain():
        response = await system_routes.event_stream(request)  # type: ignore[arg-type]
        return [frame async for frame in response.body_iterator]

    assert asyncio.run(drain()) == []
    assert request.checks == 1, "one disconnect check is enough to end a silent stream"


class _ConnectedRequest:
    """A request that stays open until the stream decides to stop."""

    async def is_disconnected(self) -> bool:
        return False


def test_the_hosted_stream_ends_before_the_function_timeout(monkeypatch):
    """Vercel kills a function at 60s and logs that kill as a runtime error.

    Production showed one such error per open tab. The stream now ends itself a
    little before the limit, which the page's reader loop treats as a normal EOF
    and reconnects.
    """
    monkeypatch.setenv("ASTRA_STREAM_MAX_SECONDS", "0.05")
    monkeypatch.setattr(da.state, "event_bus", EventBus())

    async def drain():
        response = await system_routes.event_stream(_ConnectedRequest())  # type: ignore[arg-type]
        return [frame async for frame in response.body_iterator]

    assert asyncio.run(drain()) == [], "an idle stream ends instead of holding the function"


def test_the_local_stream_has_no_deadline_and_the_hosted_one_has(monkeypatch):
    monkeypatch.delenv("ASTRA_STREAM_MAX_SECONDS", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    assert system_routes._stream_lifetime() == 0.0

    monkeypatch.setenv("VERCEL", "1")
    assert system_routes._stream_lifetime() == system_routes.STREAM_LIFETIME_SECONDS
    assert system_routes.STREAM_LIFETIME_SECONDS < 60, "the kill happens at 60s"

    # An unparseable override must not turn into an accidental infinite stream on
    # the host, and must not raise on the way to serving the request.
    monkeypatch.setenv("ASTRA_STREAM_MAX_SECONDS", "forever")
    assert system_routes._stream_lifetime() == 0.0


def test_the_stream_frames_each_event_with_its_type_and_detail(monkeypatch):
    """The frame is `event: <type>` plus a JSON data line the page can parse."""
    bus = EventBus()
    monkeypatch.setattr(da.state, "event_bus", bus)

    async def drain():
        response = await system_routes.event_stream(_DisconnectingRequest(alive=3))  # type: ignore[arg-type]
        frames = []
        async for frame in response.body_iterator:
            frames.append(frame)
            if "probe_frame" in str(frame):
                break
        return frames

    async def emit_soon():
        await asyncio.sleep(0.05)
        bus.emit(RuntimeEvent(event_type="probe_frame", payload={"n": 7}, source="tests"))

    async def run():
        pump = asyncio.create_task(emit_soon())
        try:
            return await drain()
        finally:
            pump.cancel()

    frames = asyncio.run(run())
    assert frames, "the stream must forward the event it saw"
    frame = frames[-1]
    assert isinstance(frame, dict), f"the generator yields frame dicts, not {type(frame)!r}"
    assert frame["event"] == "probe_frame"
    payload = json.loads(frame["data"])
    assert payload["type"] == "probe_frame"
    assert payload["detail"] == {"n": 7}
    assert payload["source"] == "tests"
    assert payload["timestamp"]
