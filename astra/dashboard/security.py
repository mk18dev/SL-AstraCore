"""Dashboard security: bearer roles, request bounds, rate limiting, headers."""

from __future__ import annotations

import hashlib
import math
import os
import secrets
import threading
import time
import uuid
from collections import deque
from typing import Any, Callable, Optional

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from astra.core.logger import get_logger

logger = get_logger("astra.dashboard")

# Bounds for a single request. The dashboard is a local, single-user tool, but
# "local" is not a defence against a buggy client sending a 500 MB JSON body,
# and the process would die holding it. 16 MiB still fits a whole-file patch.
_MAX_BODY_BYTES = 16 * 1024 * 1024
_MAX_PATCH_TEXT_CHARS = 2_000_000
_MAX_REPLY_CHARS = 1_000_000

# The dashboard is public to read and private to write. Anyone who can reach
# the server may see the graph, status, context, explorer and event stream for
# the repositories already registered; changing state - registering a
# repository, applying a patch, running the agent, editing provider settings -
# needs a bearer token. Reads never ask for one, so a shared link just opens.
#
# Set ASTRA_TOKEN to pin the write token; otherwise one is generated per
# process and printed to the console. ASTRA_DISABLE_AUTH=1 is ignored: writes
# stay gated, because that is the whole point of the token.
_ALLOWED_ORIGIN_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}

# Requests per minute, per token (or per client IP when unauthenticated).
# ASTRA_RATE_LIMIT_PER_MINUTE <= 0 disables the limiter.
_RATE_LIMIT_ENV = "ASTRA_RATE_LIMIT_PER_MINUTE"
_DEFAULT_RATE_LIMIT = 600
_RATE_WINDOW_SECONDS = 60.0
_RATE_MAX_TRACKED_KEYS = 4096


def resolve_token() -> tuple[str, bool]:
    """A token always exists; it gates writes, never reads."""
    pinned = os.environ.get("ASTRA_TOKEN", "").strip()
    if pinned:
        return pinned, True
    return secrets.token_urlsafe(24), True


def bearer_of(request: Request) -> str:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return ""


def _token_registry():
    """Build the role map from the current token and the environment.

    Rebuilt per request (three dictionary inserts) because tests and embedding
    code assign ``state.token`` after import; a registry frozen at import would
    keep accepting the old token.
    """
    from astra.auth import TokenRegistry
    from astra.dashboard.state import state

    return TokenRegistry.from_environment(state.token)


async def guard_requests(request: Request, call_next: Callable[[Request], Any]):
    """Token + role gate for writes, plus body-size and Origin bounds."""
    from astra.auth import needs_token, required_role

    path = request.url.path
    identity = _token_registry().identify(bearer_of(request))
    if needs_token(request.method, path) and identity is None:
        return JSONResponse(
            status_code=401,
            content={"detail": ("this request changes state and needs an operator token; reads are public")},
        )
    if identity is not None:
        needed = required_role(request.method, path)
        if not identity.allows(needed):
            return JSONResponse(
                status_code=403,
                content={
                    "detail": f"this token has the {identity.role} role; "
                    f"{needed} is required for {request.method} {path}"
                },
            )

    # A body is read into memory before any handler validates its fields, so a
    # single oversized request could exhaust the process. Refusing on the
    # declared length is cheap and covers every browser and HTTP client; the
    # per-field caps in the handlers cover what a chunked body would slip past.
    declared = request.headers.get("content-length")
    if declared:
        try:
            size = int(declared)
        except ValueError:
            return JSONResponse(status_code=400, content={"detail": "invalid Content-Length"})
        if size > _MAX_BODY_BYTES:
            return JSONResponse(
                status_code=413,
                content={"detail": (f"request body is {size} bytes; the limit is {_MAX_BODY_BYTES} bytes")},
            )

    origin = request.headers.get("origin")
    if origin:
        host = origin.split("//", 1)[-1].split("/", 1)[0]
        hostname = host.rsplit(":", 1)[0] if ":" in host else host
        # Same-origin is the rule, not "localhost": behind a tunnel or a real
        # hostname the browser sends Origin for every POST, and the request's own
        # Host is what defines this origin. A foreign origin still fails both.
        request_host = request.headers.get("host", "")
        request_hostname = (request_host.rsplit(":", 1)[0] if ":" in request_host else request_host).lower()
        if hostname.lower() not in _ALLOWED_ORIGIN_HOSTS and hostname.lower() != request_hostname:
            return JSONResponse(
                status_code=403,
                content={"detail": "cross-origin request refused"},
            )
    return await call_next(request)


# ── Rate limiting ──────────────────────────────────────────────────────

_rate_lock = threading.Lock()
_rate_hits: dict[str, deque[float]] = {}


def rate_limit_per_minute() -> int:
    """The configured ceiling; a malformed value falls back to the default."""
    raw = os.environ.get(_RATE_LIMIT_ENV, str(_DEFAULT_RATE_LIMIT)).strip()
    try:
        return int(raw)
    except ValueError:
        return _DEFAULT_RATE_LIMIT


def _rate_key(request: Request) -> str:
    """Identify the caller by token when present, otherwise by address.

    The token is hashed so a long-lived process never holds the secret itself
    as a dictionary key. Anonymous traffic is the public dashboard's traffic:
    behind a proxy every visitor shares one socket address, and one ceiling for
    the whole internet would 429 everybody, so the forwarded hop is what
    separates them. It can be spoofed, which only lets a caller exceed its own
    ceiling, never someone else's.
    """
    token = bearer_of(request)
    if token:
        return "token:" + hashlib.sha256(token.encode("utf-8")).hexdigest()[:32]
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    client = request.client
    host = forwarded or (client.host if client is not None else "")
    return "ip:" + (host or "unknown")


def _prune_rate_keys(now: float) -> None:
    cutoff = now - _RATE_WINDOW_SECONDS
    stale = [key for key, hits in _rate_hits.items() if not hits or hits[-1] <= cutoff]
    for key in stale:
        del _rate_hits[key]
    if len(_rate_hits) > _RATE_MAX_TRACKED_KEYS:
        for key in sorted(_rate_hits, key=lambda item: _rate_hits[item][-1])[
            : len(_rate_hits) - _RATE_MAX_TRACKED_KEYS
        ]:
            del _rate_hits[key]


def _retry_after(key: str, limit: int, now: float) -> Optional[int]:
    """Record a hit, or return the seconds until the next one is allowed."""
    with _rate_lock:
        hits = _rate_hits.setdefault(key, deque())
        cutoff = now - _RATE_WINDOW_SECONDS
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if len(hits) >= limit:
            return max(1, math.ceil(hits[0] + _RATE_WINDOW_SECONDS - now))
        hits.append(now)
        _prune_rate_keys(now)
        return None


async def rate_limit_requests(request: Request, call_next: Callable[[Request], Any]):
    """Refuse a burst above the per-token/IP ceiling with 429 + Retry-After."""
    limit = rate_limit_per_minute()
    if limit > 0 and request.url.path.startswith("/api/"):
        wait = _retry_after(_rate_key(request), limit, time.monotonic())
        if wait is not None:
            return JSONResponse(
                status_code=429,
                content={"detail": f"rate limit exceeded: {limit} requests per minute"},
                headers={"Retry-After": str(wait)},
            )
    return await call_next(request)


# ── Request ids and access logging ─────────────────────────────────────

_REQUEST_ID_HEADER = "X-Request-ID"


async def request_id_middleware(request: Request, call_next: Callable[[Request], Any]):
    """Echo or mint a request id, attach it, and log one line per request."""
    request_id = request.headers.get(_REQUEST_ID_HEADER, "").strip() or uuid.uuid4().hex
    started = time.perf_counter()
    response = await call_next(request)
    response.headers.setdefault(_REQUEST_ID_HEADER, request_id)
    duration_ms = (time.perf_counter() - started) * 1000.0
    logger.info(
        "request_id=%s method=%s path=%s status=%s duration_ms=%.1f",
        request_id,
        request.method,
        request.url.path,
        response.status_code,
        duration_ms,
    )
    return response


_SECURITY_HEADERS = {
    # The SPA is one file with inline styles and handlers, so 'unsafe-inline'
    # is required; everything else is locked to this origin. If the page is
    # ever split into modules, drop 'unsafe-inline' and use a nonce.
    "Content-Security-Policy": (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "font-src 'self' data:; "
        "connect-src 'self'; "
        "object-src 'none'; "
        "base-uri 'none'; "
        "form-action 'self'; "
        "frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}


async def add_security_headers(request: Request, call_next: Callable[[Request], Any]):
    response = await call_next(request)
    for name, value in _SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


def install_middleware(application: FastAPI) -> None:
    """Install the HTTP middleware in their original order.

    Starlette treats the last registered middleware as the outermost one, so
    the security headers wrap everything; the request log sees the final
    status, and a 401/429 still carries the headers and the request id.
    """
    application.middleware("http")(rate_limit_requests)
    application.middleware("http")(guard_requests)
    application.middleware("http")(request_id_middleware)
    application.middleware("http")(add_security_headers)
