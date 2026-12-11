"""Request bounds and the rate limiter.

Both live in HTTP middleware, so a broken bound is not a wrong answer — it is a
process that reads a 500 MB body, or a dashboard that 429s every visitor behind
one proxy address. The tests drive the real middleware through the app where
possible and call the limiter directly where the state it keeps (the sliding
window) can only be inspected in-process.
"""

from __future__ import annotations

import asyncio
import json
from collections import deque

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

import dashboard_app as da
from astra.dashboard import security


def _request(path: str = "/api/status", headers: dict[str, str] | None = None, client=("127.0.0.1", 1234)) -> Request:
    raw = [(b"host", b"testserver")]
    for name, value in (headers or {}).items():
        raw.append((name.lower().encode(), value.encode()))
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": path,
            "root_path": "",
            "query_string": b"",
            "headers": raw,
            "client": client,
            "server": ("testserver", 80),
            "scheme": "http",
            "http_version": "1.1",
        }
    )


def _call_next(record: list[str]):
    async def call_next(request: Request):
        record.append(request.url.path)
        return "handler-ran"

    return call_next


# ── Declared body size ─────────────────────────────────────────────────


def test_guard_refuses_an_unparsable_content_length():
    seen: list[str] = []
    response = asyncio.run(security.guard_requests(_request(headers={"content-length": "twelve"}), _call_next(seen)))

    assert response.status_code == 400
    assert json.loads(response.body) == {"detail": "invalid Content-Length"}
    assert seen == [], "a refused request must not reach the handler"


def test_guard_refuses_a_body_over_the_declared_limit():
    too_big = security._MAX_BODY_BYTES + 1
    seen: list[str] = []
    response = asyncio.run(
        security.guard_requests(_request(headers={"content-length": str(too_big)}), _call_next(seen))
    )

    assert response.status_code == 413
    detail = json.loads(response.body)["detail"]
    assert f"{too_big} bytes" in detail
    assert f"the limit is {security._MAX_BODY_BYTES} bytes" in detail
    assert seen == []


def test_guard_lets_a_body_of_exactly_the_limit_through():
    seen: list[str] = []
    response = asyncio.run(
        security.guard_requests(
            _request(headers={"content-length": str(security._MAX_BODY_BYTES)}),
            _call_next(seen),
        )
    )

    assert response == "handler-ran"
    assert seen == ["/api/status"]


def test_guard_lets_an_undeclared_body_through():
    seen: list[str] = []
    assert asyncio.run(security.guard_requests(_request(), _call_next(seen))) == "handler-ran"
    assert seen == ["/api/status"]


# ── Token fallback and caller keys ─────────────────────────────────────


def test_a_process_without_a_pinned_token_still_mints_one(monkeypatch):
    monkeypatch.delenv("ASTRA_TOKEN", raising=False)

    token, required = security.resolve_token()
    assert required is True
    assert len(token) >= 24
    assert token != security.resolve_token()[0], "a minted token must be random"


def test_the_rate_key_hashes_the_token_instead_of_storing_it():
    key = security._rate_key(_request(headers={"authorization": "Bearer super-secret-value"}))

    assert key.startswith("token:")
    assert len(key) == len("token:") + 32
    assert "super-secret-value" not in key


def test_the_rate_key_prefers_the_forwarded_hop_for_anonymous_traffic():
    forwarded = security._rate_key(_request(headers={"x-forwarded-for": "203.0.113.7, 10.0.0.1"}))
    direct = security._rate_key(_request(client=("198.51.100.9", 5000)))

    assert forwarded == "ip:203.0.113.7"
    assert direct == "ip:198.51.100.9"


# ── Rate limiting over HTTP ────────────────────────────────────────────


def test_a_caller_gets_429_once_the_ceiling_is_reached(auth_client, monkeypatch):
    monkeypatch.setenv(security._RATE_LIMIT_ENV, "2")
    security._rate_hits.clear()
    try:
        assert auth_client.get("/api/status").status_code == 200
        assert auth_client.get("/api/status").status_code == 200

        refused = auth_client.get("/api/status")
        assert refused.status_code == 429
        assert refused.json() == {"detail": "rate limit exceeded: 2 requests per minute"}
        retry_after = int(refused.headers["retry-after"])
        assert 1 <= retry_after <= 60
    finally:
        security._rate_hits.clear()


def test_each_forwarded_hop_gets_its_own_ceiling(monkeypatch):
    monkeypatch.setenv(security._RATE_LIMIT_ENV, "1")
    security._rate_hits.clear()
    plain = TestClient(da.app, raise_server_exceptions=False)
    try:
        first = plain.get("/api/status", headers={"x-forwarded-for": "203.0.113.1"})
        second = plain.get("/api/status", headers={"x-forwarded-for": "203.0.113.2"})
        repeated = plain.get("/api/status", headers={"x-forwarded-for": "203.0.113.1"})

        assert first.status_code == 200
        assert second.status_code == 200, "a second visitor must not be blocked by the first"
        assert repeated.status_code == 429
    finally:
        security._rate_hits.clear()


@pytest.mark.parametrize("limit", ["0", "-5"])
def test_a_disabled_ceiling_never_refuses(monkeypatch, limit):
    monkeypatch.setenv(security._RATE_LIMIT_ENV, limit)
    security._rate_hits.clear()
    plain = TestClient(da.app, raise_server_exceptions=False)
    try:
        for _ in range(3):
            assert plain.get("/api/status").status_code == 200
        assert security._rate_hits == {}, "a disabled limiter must not record hits"
    finally:
        security._rate_hits.clear()


def test_pages_outside_the_api_are_not_rate_limited(monkeypatch):
    monkeypatch.setenv(security._RATE_LIMIT_ENV, "1")
    security._rate_hits.clear()
    plain = TestClient(da.app, raise_server_exceptions=False)
    try:
        for _ in range(3):
            assert plain.get("/").status_code == 200
        assert security._rate_hits == {}
    finally:
        security._rate_hits.clear()


# ── Limiter internals ──────────────────────────────────────────────────


def test_the_ceiling_falls_back_to_the_default_when_the_env_is_malformed(monkeypatch):
    monkeypatch.setenv(security._RATE_LIMIT_ENV, "lots")
    assert security.rate_limit_per_minute() == security._DEFAULT_RATE_LIMIT

    monkeypatch.setenv(security._RATE_LIMIT_ENV, "45")
    assert security.rate_limit_per_minute() == 45

    monkeypatch.delenv(security._RATE_LIMIT_ENV)
    assert security.rate_limit_per_minute() == security._DEFAULT_RATE_LIMIT


def test_retry_after_reports_the_remaining_window():
    security._rate_hits.clear()
    try:
        assert security._retry_after("ip:unit", 1, 100.0) is None
        assert security._retry_after("ip:unit", 1, 100.0) == 60
        assert security._retry_after("ip:unit", 1, 130.0) == 30
        # A hit that has left the window makes room again.
        assert security._retry_after("ip:unit", 1, 161.0) is None
    finally:
        security._rate_hits.clear()


def test_pruning_drops_stale_and_empty_buckets():
    now = 1000.0
    security._rate_hits.clear()
    security._rate_hits["ip:stale"] = deque([now - security._RATE_WINDOW_SECONDS - 1])
    security._rate_hits["ip:empty"] = deque()
    security._rate_hits["ip:fresh"] = deque([now - 1])
    try:
        security._prune_rate_keys(now)
        assert set(security._rate_hits) == {"ip:fresh"}
    finally:
        security._rate_hits.clear()


def test_pruning_caps_the_number_of_tracked_callers():
    now = 10_000.0
    security._rate_hits.clear()
    overflow = 5
    try:
        for index in range(security._RATE_MAX_TRACKED_KEYS + overflow):
            security._rate_hits[f"ip:{index}"] = deque([now - index / 1000.0])

        security._prune_rate_keys(now)

        assert len(security._rate_hits) == security._RATE_MAX_TRACKED_KEYS
        assert "ip:0" in security._rate_hits, "the most recently active bucket survives the cap"
        assert f"ip:{security._RATE_MAX_TRACKED_KEYS + overflow - 1}" not in security._rate_hits
    finally:
        security._rate_hits.clear()
