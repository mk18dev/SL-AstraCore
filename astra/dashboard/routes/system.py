"""System, shell, telemetry and streaming endpoints."""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import os
import time
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, HTMLResponse, Response

from astra.dashboard.services import ensure_indexed, health
from astra.dashboard.state import PROJECT_ROOT, state

router = APIRouter()


@router.get("/api/status")
def status():
    # The shell is served before the scan starts; the first data call pays it.
    ensure_indexed()
    repos = state.orchestrator.list_repos()
    parser_registry = state.orchestrator.parser_registry
    return {
        "status": "healthy",
        "repos": len(repos),
        "nodes": sum(r.node_count for r in repos),
        "edges": sum(r.edge_count for r in repos),
        "runtime": "active",
        "memory_mb": health.system_metrics().get("memory_rss_mb", 0),
        # Read from the live registry, not a number in the template: the
        # dashboard used to claim a fixed adapter count that drifted whenever
        # a language was added.
        "parsers": {
            "languages": list(parser_registry.supported_languages()),
            "extensions": list(parser_registry.supported_extensions()),
        },
        "repos_detail": [
            {
                "name": r.name,
                "path": r.root_path,
                "status": r.status.value,
                "nodes": r.node_count,
                "edges": r.edge_count,
                "files": r.file_count,
                "backend": r.storage_backend,
                "last_indexed": r.last_indexed,
                "error": r.error,
                "warnings": list(r.warnings)[:20],
            }
            for r in repos
        ],
        "metrics": {
            "counters": state.metrics.counters(),
            "snapshots": [
                {"name": s.name, "value": s.value, "tags": s.tags, "timestamp": s.timestamp}
                for s in state.metrics.export_snapshots()[-50:]
            ],
        },
        "events": [
            {
                "event_type": e.event_type,
                "payload": e.payload,
                "source": e.source,
                "span_id": e.span_id,
                "tags": e.tags,
                "timestamp": e.timestamp.isoformat(),
            }
            for e in state.event_bus.log()[-20:]
        ],
    }


@router.get("/api/health")
def health_check():
    return {"status": health.overall_status(), "checks": health.export_health(), "system": health.system_metrics()}


@router.get("/api/metrics/snapshot")
def metrics_snapshot():
    return state.metrics.export_snapshots()


@router.get("/api/logs")
def recent_logs(limit: int = 30):
    return [
        {"timestamp": e.timestamp.isoformat(), "event": e.event_type, "data": e.payload}
        for e in state.event_bus.log()[-limit:]
    ]


@router.get("/api/timeline")
def cognitive_timeline(limit: int = 20):
    """Cognitive Timeline — chronological event trace."""
    events = state.event_bus.log()[-limit:]
    return [
        {
            "timestamp": e.timestamp.isoformat(),
            "event": e.event_type,
            "detail": e.payload,
            "source": e.source,
        }
        for e in events
    ]


# A serverless function is killed at its maximum duration (60s on Vercel), and
# the kill is logged as a runtime error: every open dashboard tab produced
# "Vercel Runtime Timeout Error: Task timed out after 60 seconds" in production.
# Ending the stream below that limit turns the kill into a normal reconnect - the
# page's reader loop already reopens /api/stream after a clean EOF.
STREAM_LIFETIME_SECONDS = 50.0


def _stream_lifetime() -> float:
    """How long one connection may stay open. 0 means no limit (local server)."""
    raw = os.environ.get("ASTRA_STREAM_MAX_SECONDS")
    if raw is not None:
        try:
            return max(0.0, float(raw))
        except ValueError:
            return 0.0
    return STREAM_LIFETIME_SECONDS if os.environ.get("VERCEL") else 0.0


@router.get("/api/stream")
async def event_stream(request: Request):
    """Server-Sent Events stream for live dashboard updates."""
    from sse_starlette.sse import EventSourceResponse

    lifetime = _stream_lifetime()

    async def event_generator():
        deadline = time.monotonic() + lifetime if lifetime else None
        # Start at the absolute cursor, not len(log): after more than max_log
        # events the two differ, and the stream would replay the retained
        # window on every new tab.
        last_idx = state.event_bus.cursor
        try:
            while True:
                if await request.is_disconnected():
                    break
                if deadline is not None and time.monotonic() >= deadline:
                    break
                events, last_idx = state.event_bus.log_since(last_idx)
                if events:
                    for event in events:
                        yield {
                            "event": event.event_type,
                            "data": json.dumps(
                                {
                                    "timestamp": event.timestamp.isoformat(),
                                    "type": event.event_type,
                                    "detail": event.payload,
                                    "source": event.source,
                                }
                            ),
                        }
                await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            pass

    return EventSourceResponse(event_generator())


# ── API index (no Swagger bundle, no external assets, no token needed) ──
def render_api_index(routes) -> str:
    """The `/docs` page for a list of routes.

    Shared with `scripts/export_api_docs.py`, which writes the same HTML as a
    static asset: the page lists routes, it does not read data, so serving it
    from the function made every first visitor of a cold instance pay the Python
    import (measured 6.8 s for `/docs` on 2026-12-11).
    """
    import html as html_module

    rows: list[str] = []
    for route in sorted(routes, key=lambda item: getattr(item, "path", "")):
        path = getattr(route, "path", "")
        methods = getattr(route, "methods", None)
        if not path.startswith("/api/"):
            continue
        summary = getattr(route, "summary", "") or ""
        verb = "/".join(sorted(methods - {"HEAD", "OPTIONS"})) if methods else ""
        rows.append(
            "<tr><td><code>{verb}</code></td><td><code>{path}</code></td><td>{summary}</td></tr>".format(
                verb=html_module.escape(verb),
                path=html_module.escape(path),
                summary=html_module.escape(summary),
            )
        )
    return (
        "<!doctype html><html lang='en'><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>SL-AstraCore API</title>"
        "<style>body{font:14px/1.6 ui-sans-serif,system-ui,sans-serif;margin:2rem;"
        "color:#1b1b1b}h1{font-size:1.2rem}table{border-collapse:collapse;width:100%}"
        "td,th{border-bottom:1px solid #ddd;padding:.35rem .6rem;text-align:left}"
        "code{font-family:ui-monospace,monospace}"
        "p{max-width:60ch;color:#444}</style>"
        "<h1>SL-AstraCore API</h1>"
        "<p>The OpenAPI document is at <code>/openapi.json</code>. Every "
        "endpoint listed as <code>GET</code> is public. Endpoints that change "
        "state require <code>Authorization: Bearer &lt;token&gt;</code>; the "
        "token is printed by <code>astra serve</code> or read from "
        "<code>ASTRA_TOKEN</code>.</p>"
        "<table><thead><tr><th>Method</th><th>Path</th><th>Summary</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></html>"
    )


@router.get("/docs", response_class=HTMLResponse, include_in_schema=False)
def api_docs(request: Request):
    """A readable list of every route. Reads are public; writes need the token."""
    return HTMLResponse(content=render_api_index(request.app.routes))


# ── SPA (read on every request so edits hot-reload) ───────────────────
# The page is one ~380 KB file that CI already budgets by its gzip size (see
# tests/test_bundle_budget.py), but the server used to send it raw and
# `no-store`, so every navigation re-downloaded all of it: 384,017 bytes at
# 2.1.4 instead of 115,267. Both halves are fixed here, without giving up the
# hot-reload the `no-store` header was there for: the body is cached in memory
# keyed by the file's stat, the response carries a content-hash ETag, and
# `no-cache` lets a browser keep the copy while still asking every time.
_SHELL_CACHE: tuple[tuple[int, int], bytes, bytes, str] | None = None


def _shell_payload(path: Path) -> tuple[bytes, bytes, str]:
    """The shell as (raw, gzipped, etag), recompressed only when the file changes."""
    global _SHELL_CACHE
    stat = path.stat()
    key = (stat.st_mtime_ns, stat.st_size)
    if _SHELL_CACHE is not None and _SHELL_CACHE[0] == key:
        return _SHELL_CACHE[1], _SHELL_CACHE[2], _SHELL_CACHE[3]
    raw = path.read_bytes()
    packed = gzip.compress(raw, compresslevel=9)
    etag = '"' + hashlib.sha256(raw).hexdigest()[:32] + '"'
    _SHELL_CACHE = (key, raw, packed, etag)
    return raw, packed, etag


def _accepts_gzip(header: str) -> bool:
    """True when the client lists gzip (or `*`) with a non-zero q-value."""
    for part in header.split(","):
        name, _, params = part.strip().partition(";")
        name = name.strip().lower()
        if name not in {"gzip", "*"}:
            continue
        q = 1.0
        for param in params.split(";"):
            key, _, value = param.partition("=")
            if key.strip().lower() == "q":
                try:
                    q = float(value)
                except ValueError:
                    q = 0.0
        if q > 0:
            return True
    return False


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    raw, packed, etag = _shell_payload(Path(PROJECT_ROOT) / "dashboard_real.html")
    headers = {
        # Revalidate, do not reuse blindly: a rebuilt page has a new ETag.
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
        "ETag": etag,
        "Vary": "Accept-Encoding",
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    if _accepts_gzip(request.headers.get("accept-encoding", "")):
        headers["Content-Encoding"] = "gzip"
        return Response(content=packed, media_type="text/html; charset=utf-8", headers=headers)
    return Response(content=raw, media_type="text/html; charset=utf-8", headers=headers)


# ── Brand assets: favicon, PWA icons, manifest ─────────────────────────
@router.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(Path(PROJECT_ROOT) / "favicon.ico", media_type="image/x-icon")


@router.get("/manifest.webmanifest", include_in_schema=False)
def web_manifest():
    return FileResponse(
        Path(PROJECT_ROOT) / "manifest.webmanifest",
        media_type="application/manifest+json",
    )
