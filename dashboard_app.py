"""SL-AstraCore Dashboard — Real API backed by Core + Runtime."""

from pathlib import Path
import asyncio
import os
import secrets
from collections import Counter, defaultdict, deque
from functools import partial
from typing import Any, Optional, Sequence

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles

from astra.runtime.orchestrator import RuntimeOrchestrator
from astra.scanner.ignore_engine import IgnoreEngine
from astra.runtime.metrics import MetricsCollector
from astra.runtime.event_bus import EventBus, RuntimeEvent
from astra.runtime.journal import ExecutionJournal
from astra.runtime.replay_engine import ReplayEngine
from astra.runtime.health import HealthDiagnostics
from astra.runtime.telemetry import TelemetryEngine
from astra.runtime.tracing import Tracer
from astra.parser.registry import build_default_parser_registry
from astra.providers import (
    build_provider,
    ProviderConfigStore,
    ProviderConfigurationError,
    ProviderRequestError,
)

app = FastAPI(
    title="SL-AstraCore",
    docs_url=None,
    redoc_url=None,
    openapi_url="/openapi.json",
)

# ── Runtime ────────────────────────────────────────────────────────────
# The default registry wires the Python, JS/TS and Markdown adapters plus the
# tree-sitter grammars that are installed; hand-rolling one here silently
# dropped Go/Rust/Java/C/C++/C#/Ruby/PHP from every index the dashboard made.
_registry = build_default_parser_registry()
_orchestrator = RuntimeOrchestrator(parser_registry=_registry)
_metrics = MetricsCollector()
_event_bus = EventBus()
_health = HealthDiagnostics()
_telemetry = TelemetryEngine(service_name="sl-astracore-dashboard")
_tracer = Tracer()

_EXPLORER_MAX_DEPTH = 12
_EXPLORER_MAX_ENTRIES = 5000

# Bounds for a single request. The dashboard is a local, single-user tool, but
# "local" is not a defence against a buggy client sending a 500 MB JSON body,
# and the process would die holding it. 16 MiB still fits a whole-file patch.
_MAX_BODY_BYTES = 16 * 1024 * 1024
_MAX_PATCH_TEXT_CHARS = 2_000_000
_MAX_REPLY_CHARS = 1_000_000

# Journal for execution mutations (patch applies); replayable via /api/executions/replay.
_astra_home = os.environ.get("ASTRA_HOME") or os.path.join(os.path.expanduser("~"), ".astra")
_journal = ExecutionJournal(os.path.join(_astra_home, "dashboard_journal.jsonl"))


def _emit(event_type: str, payload: dict, source: str = "dashboard") -> None:
    _event_bus.emit(RuntimeEvent(event_type=event_type, payload=payload, source=source))


# ── Access guard: bearer token + CSRF / DNS-rebinding ───────────────────
# "Local" is not a security boundary: any page open in the same browser can
# reach localhost:8780, and this app indexes arbitrary directories and writes
# into registered ones. A token minted at startup and passed in the URL closes
# that; the SPA keeps it in sessionStorage so navigation inside the app is
# seamless.
#
# Set ASTRA_TOKEN to pin it; otherwise one is generated per process and printed
# to the console. ASTRA_DISABLE_AUTH=1 opts out for a trusted single-user setup.
_ALLOWED_ORIGIN_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}
_PUBLIC_PATHS = {"/", "/docs", "/manifest.webmanifest", "/favicon.ico"}


def _resolve_token() -> tuple[str, bool]:
    """Authentication is always enabled; ASTRA_DISABLE_AUTH is intentionally ignored."""
    pinned = os.environ.get("ASTRA_TOKEN", "").strip()
    if pinned:
        return pinned, True
    return secrets.token_urlsafe(24), True


_ACCESS_TOKEN, _AUTH_REQUIRED = _resolve_token()


def _bearer_of(request: Request) -> str:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return ""


def _token_registry():
    """Build the role map from the current token and the environment.

    Rebuilt per request (three dictionary inserts) because tests and embedding
    code assign ``_ACCESS_TOKEN`` after import; a registry frozen at import
    would keep accepting the old token.
    """
    from astra.auth import TokenRegistry

    return TokenRegistry.from_environment(_ACCESS_TOKEN)


@app.middleware("http")
async def _guard_requests(request: Request, call_next):
    from fastapi.responses import JSONResponse

    from astra.auth import required_role

    path = request.url.path
    needs_token = path not in _PUBLIC_PATHS and not path.startswith("/static/")
    identity = _token_registry().identify(_bearer_of(request))
    if needs_token and identity is None:
        return JSONResponse(
            status_code=401,
            content={"detail": "invalid or missing bearer token"},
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
            return JSONResponse(
                status_code=400, content={"detail": "invalid Content-Length"}
            )
        if size > _MAX_BODY_BYTES:
            return JSONResponse(
                status_code=413,
                content={
                    "detail": (
                        f"request body is {size} bytes; the limit is "
                        f"{_MAX_BODY_BYTES} bytes"
                    )
                },
            )

    origin = request.headers.get("origin")
    if origin:
        host = origin.split("//", 1)[-1].split("/", 1)[0]
        hostname = host.rsplit(":", 1)[0] if ":" in host else host
        # Same-origin is the rule, not "localhost": behind a tunnel or a real
        # hostname the browser sends Origin for every POST, and the request's own
        # Host is what defines this origin. A foreign origin still fails both.
        request_host = request.headers.get("host", "")
        request_hostname = (
            request_host.rsplit(":", 1)[0] if ":" in request_host else request_host
        ).lower()
        if (
            hostname.lower() not in _ALLOWED_ORIGIN_HOSTS
            and hostname.lower() != request_hostname
        ):
            from fastapi.responses import JSONResponse
            return JSONResponse(
                status_code=403,
                content={"detail": "cross-origin request refused"},
            )
    return await call_next(request)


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


@app.middleware("http")
async def _add_security_headers(request: Request, call_next):
    response = await call_next(request)
    for name, value in _SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response



def _registered_roots() -> list[str]:
    return [r.root_path for r in _orchestrator.list_repos()]


def _confine_to_registered_repo(candidate: str) -> str:
    """Resolve candidate path and refuse anything outside registered repos.

    All file-read/write endpoints must go through this. Prevents arbitrary
    filesystem read/write from the dashboard. Uses resolve() so symlinks
    pointing outside a registered repo are rejected, not just `..` paths.
    """
    resolved = str(Path(candidate).resolve())
    for root in _registered_roots():
        try:
            Path(resolved).relative_to(str(Path(root).resolve()))
            return resolved
        except ValueError:
            continue
    raise HTTPException(
        status_code=403,
        detail=f"path is outside registered repositories: {os.path.basename(resolved)}",
    )


def _get_or_create(path: str):
    """Look up an already-registered repo. Never registers a new one.

    Registration is an explicit POST (/api/repos/add). Auto-registering here meant
    every read endpoint could pull an arbitrary directory into the graph — and,
    because /api/patch/apply is confined to *registered* roots, hand the caller
    write access to it too.
    """
    root = str(Path(path).resolve())
    rec = _orchestrator.get_repo(root)
    if rec is None:
        raise HTTPException(status_code=404, detail=f"repository not registered: {os.path.basename(root)}")
    if rec.status.value == "registered":
        rec = _orchestrator.index_repo(root)
    return rec


# ── Endpoints ──────────────────────────────────────────────────────────
@app.get("/api/status")
def status():
    repos = _orchestrator.list_repos()
    parser_registry = _orchestrator.parser_registry
    return {
        "status": "healthy",
        "repos": len(repos),
        "nodes": sum(r.node_count for r in repos),
        "edges": sum(r.edge_count for r in repos),
        "runtime": "active",
        "memory_mb": _health.system_metrics().get("memory_rss_mb", 0),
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
            "counters": _metrics.counters(),
            "snapshots": [
                {"name": s.name, "value": s.value, "tags": s.tags, "timestamp": s.timestamp}
                for s in _metrics.export_snapshots()[-50:]
            ],
        },
        "events": [
            {"event_type": e.event_type, "payload": e.payload, "source": e.source,
             "span_id": e.span_id, "tags": e.tags, "timestamp": e.timestamp.isoformat()}
            for e in _event_bus.log()[-20:]
        ],
    }


@app.get("/api/repos")
def list_repos():
    return [
        {"name": r.name, "path": r.root_path, "status": r.status.value,
         "nodes": r.node_count, "edges": r.edge_count, "files": r.file_count}
        for r in _orchestrator.list_repos()
    ]


@app.post("/api/repos/add")
async def add_repo(payload: dict):
    path = (payload or {}).get("path", "") if isinstance(payload, dict) else str(payload or "")
    if not path:
        return {"status": "error", "message": "path is required"}
    if not os.path.isdir(path):
        raise HTTPException(status_code=400, detail=f"path is not an existing directory: {path}")
    rec = _orchestrator.register_repo(path, backend="duckdb")
    _metrics.increment("repos.added", tags={"name": rec.name})
    _emit("repo_registered", {"name": rec.name})

    _emit("scan_started", {"repo": rec.name, "path": rec.root_path})
    # Indexing is CPU/IO bound and can take minutes on a large repo. Running it
    # inline blocked the whole event loop, stalling every other endpoint and the
    # SSE stream for the duration.
    rec = await run_in_threadpool(_orchestrator.index_repo, rec.root_path)
    if rec.status.value == "failed":
        raise HTTPException(status_code=500, detail=f"indexing failed: {rec.error}")
    _emit("graph_updated", {"repo": rec.name, "nodes": rec.node_count, "edges": rec.edge_count})
    return {
        "name": rec.name,
        "path": rec.root_path,
        "status": rec.status.value,
        "nodes": rec.node_count,
        "edges": rec.edge_count,
        "files": rec.file_count,
        "last_indexed": rec.last_indexed,
        "warnings": list(rec.warnings)[:20],
    }


def _is_generated(node: Any) -> bool:
    """True for vendored or minified bundles.

    A 553 KB `tests/vendor/axe.min.js` carries 193 definition edges, so it was
    the highest-degree node in the deployed tree and the chart's neighbourhood
    grew out of it as a dandelion. Generated files stay in the graph and in the
    explorer; they just do not seed the sample.
    """
    name = str(getattr(node, "name", "") or "").lower()
    if name.endswith((".min.js", ".min.mjs", ".min.css")):
        return True
    label = str(getattr(node, "id", "") or "").replace("\\", "/").lower()
    return any(
        marker in label
        for marker in ("/vendor/", "/vendored/", "/node_modules/", "/_vendor/", "/___vc/")
    )


_ANNOTATION_TYPES = frozenset({"vault_concept", "decision", "pattern", "conflict", "config"})


def _is_annotation(node: Any) -> bool:
    """True for the derived nodes the enrichers add to the graph.

    A convention like `naming:snake_case` links to every function that follows
    it, so it out-degrees every real file and the sample turned into another
    dandelion. Annotations stay in the picture as neighbours, not as seeds.
    """
    kind = getattr(node, "type", None)
    return str(getattr(kind, "value", kind) or "").lower() in _ANNOTATION_TYPES


def _connected_sample(
    nodes: Sequence[Any], edges: Sequence[Any], limit: int
) -> tuple[list[Any], list[Any]]:
    """Return up to ``limit`` nodes that are wired together, plus their edges.

    The chart used to take the first N nodes and the first M edges independently
    from storage order. Those are different slices of the graph, so most edges
    pointed outside the sample and the "star chart" was a ring of unconnected
    stars. This grows connected neighbourhoods from the highest-degree nodes
    and keeps only edges whose two ends are in the sample.
    """
    if limit <= 0:
        return [], []
    by_id = {node.id: node for node in nodes}
    degree: Counter[str] = Counter()
    adjacency: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        if edge.from_node in by_id and edge.to_node in by_id:
            degree[edge.from_node] += 1
            degree[edge.to_node] += 1
            adjacency[edge.from_node].append(edge.to_node)
            adjacency[edge.to_node].append(edge.from_node)

    if len(by_id) <= limit:
        chosen = list(by_id.values())
    else:
        seed_pool = [
            node_id
            for node_id in degree
            if not _is_generated(by_id[node_id]) and not _is_annotation(by_id[node_id])
        ]
        if not seed_pool:
            seed_pool = list(degree)
        seeds = sorted(seed_pool, key=lambda node_id: (-degree[node_id], node_id))[
            : max(1, limit // 5)
        ]
        chosen_ids: set[str] = set()
        queue: deque[str] = deque()
        for node_id in seeds:
            chosen_ids.add(node_id)
            queue.append(node_id)
        while queue and len(chosen_ids) < limit:
            current = queue.popleft()
            for neighbour in adjacency[current]:
                if neighbour not in chosen_ids:
                    chosen_ids.add(neighbour)
                    queue.append(neighbour)
                    if len(chosen_ids) >= limit:
                        break
        if not chosen_ids:
            chosen_ids = {node.id for node in nodes[:limit]}
        chosen = [by_id[node_id] for node_id in chosen_ids]

    chosen.sort(key=lambda node: (-degree[node.id], str(node.name), str(node.id)))
    ids = {node.id for node in chosen}
    kept = [
        edge for edge in edges if edge.from_node in ids and edge.to_node in ids
    ]
    return chosen, kept


@app.get("/api/graph/sample")
def graph_sample(path: str, limit: int = 50):
    rec = _get_or_create(path)
    from astra.storage.backend import StorageProvider
    storage = StorageProvider(backend=rec.storage_backend, db_path=rec.db_path).create()
    storage.connect()
    try:
        capped = max(10, min(limit, 600))
        nodes, edges = _connected_sample(
            storage.get_all_nodes(), storage.get_all_edges(), capped
        )
        return {
            "repo": rec.name,
            "nodes": [
                {"id": n.id, "name": n.name,
                 "type": n.type.value if hasattr(n.type, "value") else str(n.type)}
                for n in nodes
            ],
            "edges": [
                {"source": e.from_node, "target": e.to_node,
                 "type": e.type.value if hasattr(e.type, "value") else str(e.type)}
                for e in edges[:2000]
            ],
        }
    finally:
        storage.close()


@app.get("/api/context")
def context_pack(path: str, query: str, max_tokens: int = 8000):
    root = str(Path(path).resolve())
    _get_or_create(root)
    pack = _orchestrator.query_context(
        root,
        seed_node_ids=[],
        query_intent=query,
        max_tokens=max_tokens,
        model=_configured_model(),
    )
    _metrics.increment("context.queries", tags={"repo": root})
    _emit("context_built", {"repo": root, "query": query, "nodes": len(pack.nodes)})
    # "estimated_tokens" is the pack's own estimated size, not the budget.
    # Reporting min(total, budget) made an over-budget pack look exactly as
    # large as the budget, which hid the truncation from the UI.
    estimated = pack.total_tokens
    return {
        "query_intent": pack.query_intent,
        "task_summary": pack.task_summary,
        "node_count": len(pack.nodes),
        "edge_count": len(pack.edges),
        "estimated_tokens": estimated,
        "total_tokens": pack.total_tokens,
        "token_budget": pack.token_budget,
        # Which counter produced the number: an exact tokenizer name, or the
        # conservative estimate. The panel can say so instead of implying
        # exactness it does not have.
        "token_estimator": pack.metadata.get("token_estimator"),
        "truncated": bool(pack.token_budget and estimated > pack.token_budget),
        "confidence": pack.confidence,
        "score": pack.confidence,
        "required_files": list(pack.required_files)[:30],
        "dependency_summary": list(pack.dependency_summary)[:20],
        "hidden_risks": list(pack.hidden_risks)[:10],
        "nodes": [
            {"id": n.node_id if hasattr(n, "node_id") else getattr(n, "id", ""),
             "name": getattr(n, "name", ""),
             "type": n.node_type.name if hasattr(getattr(n, "node_type", None), "name") else "File",
             "file_path": getattr(n, "file_path", ""),
             "relevance": getattr(n, "relevance_score", 1.0)}
            for n in pack.nodes[:30]
        ],
    }


@app.get("/api/execution")
def execution_status(path: str):
    rec = _get_or_create(path)
    return {"repo": rec.name, "status": rec.status.value, "last_indexed": rec.last_indexed,
            "files": rec.file_count, "nodes": rec.node_count, "edges": rec.edge_count}


@app.get("/api/graph/node")
def graph_node(path: str, node_id: str):
    """Node detail with dependency/dependent names for the Execution Engine panel."""
    rec = _get_or_create(path)
    from astra.storage.backend import StorageProvider
    storage = StorageProvider(backend=rec.storage_backend, db_path=rec.db_path).create()
    storage.connect()
    try:
        node = storage.get_node(node_id)
        if node is None:
            return {"error": "node not found", "id": node_id}
        deps = [e.to_node for e in storage.get_edges(from_node=node_id)]
        dependents = [e.from_node for e in storage.get_edges(to_node=node_id)]

        def _name(nid: str) -> str:
            n = storage.get_node(nid)
            # Normalise the separator first, then take the last segment. The
            # previous version split on "\\" then "/" in sequence, so on Linux —
            # where the first split matches nothing — a POSIX path came back
            # whole and the UI rendered "/tmp/pytest-.../lib2.py" as a name.
            if n:
                return n.name
            return nid.replace("\\", "/").rsplit("/", 1)[-1]

        return {
            "id": node.id,
            "name": node.name,
            "type": node.type.name if hasattr(node.type, "name") else str(node.type),
            "metadata": node.metadata,
            "dependencies": [{"id": d, "name": _name(d)} for d in deps[:15]],
            "dependents": [{"id": d, "name": _name(d)} for d in dependents[:15]],
            "dependency_count": len(deps),
            "dependent_count": len(dependents),
        }
    finally:
        storage.close()


@app.get("/api/graph/impact")
def graph_impact(path: str, node_id: str, depth: int = 3):
    """Blast radius of a change: what a node's edit reaches, via BFS over the graph.

    Backed by GraphQueryEngine.impact_analysis, which was written, tested and
    never reachable from the app.
    """
    rec = _get_or_create(path)
    from astra.graph.query_engine import GraphQueryEngine
    from astra.storage.backend import StorageProvider
    storage = StorageProvider(backend=rec.storage_backend, db_path=rec.db_path).create()
    storage.connect()
    try:
        result = GraphQueryEngine(storage).impact_analysis(node_id, depth=depth)
        return {
            "node_id": node_id,
            "depth": depth,
            "affected": [{"id": n.id, "name": n.name, "type": n.type.name} for n in result.nodes[:60]],
            "affected_count": len(result.nodes),
            "edges": [{"from": e.from_node, "to": e.to_node, "type": e.type.name} for e in result.edges[:80]],
        }
    finally:
        storage.close()


@app.get("/api/graph/path")
def graph_path(path: str, from_id: str, to_id: str):
    """Shortest import path between two nodes, or null when unreachable."""
    rec = _get_or_create(path)
    from astra.graph.query_engine import GraphQueryEngine
    from astra.storage.backend import StorageProvider
    storage = StorageProvider(backend=rec.storage_backend, db_path=rec.db_path).create()
    storage.connect()
    try:
        route = GraphQueryEngine(storage).shortest_path(from_id, to_id)
        return {"from": from_id, "to": to_id, "path": route, "length": len(route) - 1 if route else None}
    finally:
        storage.close()


@app.get("/api/logs")
def recent_logs(limit: int = 30):
    return [
        {"timestamp": e.timestamp.isoformat(),
         "event": e.event_type, "data": e.payload}
        for e in _event_bus.log()[-limit:]
    ]


@app.get("/api/health")
def health_check():
    return {"status": _health.overall_status(), "checks": _health.export_health(), "system": _health.system_metrics()}


@app.get("/api/metrics/snapshot")
def metrics_snapshot():
    return _metrics.export_snapshots()


@app.get("/api/explorer")
def explore_repo(path: str):
    """Filesystem-backed tree for a repo, pruned by the same rules as the index.

    A hosted function keeps its dependencies next to the source (`_vendor`,
    `___vc`), so a raw directory listing showed deployment internals the graph
    had never indexed and a count - 1,185 - that contradicted "files indexed:
    274". The tree now applies `.astraignore`, like the scanner does.
    """
    root = _confine_to_registered_repo(str(Path(path).resolve()))
    record = _orchestrator.get_repo(root)
    root_name = record.name if record else os.path.basename(root)
    checker = IgnoreEngine(root)
    budget = [_EXPLORER_MAX_ENTRIES]

    def _build(p, depth):
        if budget[0] <= 0:
            return {"name": os.path.basename(p), "path": p, "children": None}
        if not os.path.isdir(p) or depth > _EXPLORER_MAX_DEPTH:
            return {"name": os.path.basename(p), "path": p, "children": None}
        try:
            entries = sorted(os.listdir(p))
        except OSError:
            return {"name": os.path.basename(p), "path": p, "children": None}
        children = []
        for e in entries:
            if e.startswith(".") or e == "__pycache__" or e == "node_modules":
                continue
            if budget[0] <= 0:
                break
            fp = os.path.join(p, e)
            if os.path.islink(fp):
                continue
            rel = os.path.relpath(fp, root).replace("\\", "/")
            if os.path.isdir(fp):
                if checker.is_ignored_dir(e):
                    continue
            elif checker.is_ignored(rel):
                continue
            budget[0] -= 1
            children.append(_build(fp, depth + 1))
        return {"name": os.path.basename(p), "path": p, "children": children}

    tree = _build(root, 0)
    tree["name"] = root_name
    return {"tree": tree}


@app.post("/api/repos/remove")
async def remove_repo(payload: Optional[dict] = None, path: str = ""):
    p = (payload or {}).get("path", "") if isinstance(payload, dict) else ""
    if not p:
        p = path
    _orchestrator.remove_repo(str(Path(p).resolve()))
    _metrics.increment("repos.removed", tags={"path": p})
    return {"status": "removed"}


@app.get("/api/patch/diff")
def patch_diff(path: str, file_path: str = ""):
    """Show file content as a diff-ready block (read confined to registered repos)."""
    import os
    root = str(Path(path).resolve())
    if file_path and os.path.isfile(file_path):
        fp = file_path
    elif file_path:
        fp = os.path.join(root, file_path)
    else:
        return {"file": "", "lines": [], "message": "No file selected"}
    try:
        fp = _confine_to_registered_repo(fp)
    except HTTPException as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc.detail)) from None
    if not os.path.isfile(fp):
        return {"file": fp, "lines": [], "error": "not a file"}
    try:
        with open(fp, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        lines = [{"num": i+1, "text": line, "type": "context"} for i, line in enumerate(content.splitlines())]
        return {"file": fp, "lines": lines[:200], "total": len(lines)}
    except OSError as e:
        return {"file": fp, "lines": [], "error": str(e)}


@app.post("/api/patch/apply")
async def patch_apply(payload: Optional[dict] = None):
    """Apply one anchored edit with the same guards the agent path uses.

    Review first if the caller has not: an empty anchor, an ambiguous anchor,
    a file that changed since the fingerprint was taken, or a result that does
    not parse in its own language is refused. A recovery copy is written to
    <repo>/.astra/backups before the file is replaced.
    """
    from astra.agent.apply import ApplyError, apply_edit
    from astra.agent.loop import ProposedEdit

    payload = payload or {}
    path = str(payload.get("path", ""))
    file_path = str(payload.get("file_path", ""))
    old_text = payload.get("old_text", "")
    new_text = payload.get("new_text", "")
    expected = payload.get("expected_fingerprint") or None

    root = _confine_to_registered_repo(path)
    if not file_path:
        raise HTTPException(status_code=400, detail="file_path is required")
    if not isinstance(old_text, str) or not isinstance(new_text, str):
        raise HTTPException(status_code=400, detail="old_text and new_text must be strings")
    for label, value in (("old_text", old_text), ("new_text", new_text)):
        if len(value) > _MAX_PATCH_TEXT_CHARS:
            raise HTTPException(
                status_code=413,
                detail=(
                    f"{label} is {len(value)} characters; the limit is "
                    f"{_MAX_PATCH_TEXT_CHARS}"
                ),
            )

    try:
        fingerprint = await run_in_threadpool(
            apply_edit,
            ProposedEdit(path=file_path, old_text=old_text, new_text=new_text),
            root,
            expected_fingerprint=expected,
        )
    except ApplyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    _metrics.increment("patch.applied", tags={"repo": root})
    _emit("patch_applied", {"file": file_path, "repo": root})
    _journal.log_event("patch_apply", {
        "file": file_path,
        "repo": root,
        "old_text": old_text,
        "new_text": new_text,
        "fingerprint": fingerprint,
    })
    return {"status": "applied", "file": file_path, "fingerprint": fingerprint}


@app.post("/api/patch/analyze")
async def patch_analyze(payload: Optional[dict] = None):
    """Analyze a proposed edit: language-aware diff, dependency impact, risk.

    This is the read-only twin of /api/patch/apply: it enforces the same
    anchor rules and never writes.
    """
    from astra.agent.loop import syntax_error
    from astra.patch.analyzer import diff_source, read_source, score_risk

    payload = payload or {}
    file_path = str(payload.get("file_path", ""))
    old_text = payload.get("old_text", "")
    new_text = payload.get("new_text", "")
    root = _confine_to_registered_repo(str(payload.get("path", "")))

    if not isinstance(old_text, str) or not isinstance(new_text, str):
        raise HTTPException(status_code=400, detail="old_text and new_text must be strings")
    if not old_text.strip():
        raise HTTPException(
            status_code=400,
            detail="an empty old_text would replace the whole file; quote the exact code",
        )

    from astra.core.paths import UnsafeRepositoryPath, resolve_repo_file

    try:
        target = resolve_repo_file(root, file_path)
    except UnsafeRepositoryPath as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        content = read_source(str(target))
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"could not read the file ({exc})") from exc

    occurrences = content.count(old_text)
    if occurrences == 0:
        raise HTTPException(status_code=400, detail="old_text not found in file")
    if occurrences > 1:
        raise HTTPException(
            status_code=400,
            detail=f"old_text appears {occurrences} times; include more context",
        )

    new_content = content.replace(old_text, new_text, 1)
    error = syntax_error(file_path, new_content)
    if error:
        raise HTTPException(status_code=400, detail=f"the result does not parse ({error})")

    ast_diff = diff_source(file_path, content, new_content)

    from astra.graph.query_engine import GraphQueryEngine
    from astra.storage.backend import StorageProvider

    dep_impact: dict = {"upstream": 0, "downstream": 0, "affected_files": []}
    record = _orchestrator.get_repo(root)
    if record is not None:
        storage = StorageProvider(
            backend=record.storage_backend, db_path=record.db_path
        ).create()
        storage.connect()
        try:
            try:
                analysis = GraphQueryEngine(storage).impact_analysis(
                    f"file:{target}", depth=2
                )
                dep_impact = {
                    "upstream": 0,
                    "downstream": max(len(analysis.nodes) - 1, 0),
                    "affected_files": [
                        node.name for node in analysis.nodes[:20]
                    ],
                }
            except Exception:  # noqa: BLE001 - the count is advisory
                dep_impact = {"upstream": 0, "downstream": 0, "affected_files": []}
        finally:
            storage.close()

    report = score_risk(ast_diff, downstream=dep_impact["downstream"])

    return {
        "status": "analyzed",
        "file": str(target),
        "mode": ast_diff.mode,
        "ast_diff": {
            "added_symbols": sorted(ast_diff.added),
            "removed_symbols": sorted(ast_diff.removed),
            "modified_symbols": sorted(ast_diff.modified),
            "added_lines": ast_diff.added_lines,
            "removed_lines": ast_diff.removed_lines,
        },
        "dependency_impact": dep_impact,
        "risk_score": report.score,
        "confidence": report.confidence,
        "risk_level": report.level,
        "diff_preview": [
            {"type": "del", "text": old_text[:200]},
            {"type": "add", "text": new_text[:200]},
        ],
    }


@app.get("/api/timeline")
def cognitive_timeline(limit: int = 20):
    """Cognitive Timeline — chronological event trace."""
    events = _event_bus.log()[-limit:]
    return [
        {
            "timestamp": e.timestamp.isoformat(),
            "event": e.event_type,
            "detail": e.payload,
            "source": e.source,
        }
        for e in events
    ]


@app.get("/api/executions/journal")
def journal_recent(limit: int = 50):
    """Recent journaled execution entries."""
    events = _journal.read_events()[-limit:]
    return [
        {
            "timestamp": e.get("timestamp", ""),
            "type": e.get("type", ""),
            "sequence": e.get("sequence", 0),
            "data": e.get("data", {}),
        }
        for e in events
    ]


@app.post("/api/executions/replay")
async def replay_executions(payload: Optional[dict] = None):
    """Replay journaled execution events through ReplayEngine.

    Accepts {"journal_path": "..."} (confined to registered repos or the
    runtime journal itself) and optionally {"from_sequence": N}.
    """
    payload = payload or {}
    journal_path = payload.get("journal_path") or _journal.journal_path
    from_sequence = payload.get("from_sequence")

    try:
        if os.path.abspath(journal_path) != os.path.abspath(_journal.journal_path):
            journal_path = _confine_to_registered_repo(journal_path)
    except HTTPException as exc:
        return {"status": "error", "message": str(exc.detail)}

    engine = ReplayEngine(journal_path)
    engine.load_journal()

    replayed: list[dict] = []

    def _collect(event):
        replayed.append({
            "event_type": event.event_type,
            "payload": event.payload,
            "timestamp": event.timestamp,
            "sequence": event.sequence,
        })

    if from_sequence is not None:
        try:
            sequence = int(from_sequence)
        except (TypeError, ValueError):
            raise HTTPException(
                status_code=400, detail="from_sequence must be an integer"
            ) from None
        if sequence < 0:
            raise HTTPException(
                status_code=400, detail="from_sequence cannot be negative"
            )
        count = engine.replay_from_sequence(sequence, _collect)
    else:
        count = engine.replay(_collect)

    return {
        "status": "replayed",
        "journal_path": journal_path,
        "count": count,
        "last_sequence": engine.get_last_sequence(),
        "events": replayed[-100:],
    }


# ── SSE stream for real-time dashboard updates ──────────────────────────
@app.get("/api/stream")
async def event_stream(request: Request):
    """Server-Sent Events stream for live dashboard updates."""
    from sse_starlette.sse import EventSourceResponse

    async def event_generator():
        # Start at the absolute cursor, not len(log): after more than max_log
        # events the two differ, and the stream would replay the retained
        # window on every new tab.
        last_idx = _event_bus.cursor
        try:
            while True:
                if await request.is_disconnected():
                    break
                events, last_idx = _event_bus.log_since(last_idx)
                if events:
                    for e in events:
                        import json
                        yield {
                            "event": e.event_type,
                            "data": json.dumps({
                                "timestamp": e.timestamp.isoformat(),
                                "type": e.event_type,
                                "detail": e.payload,
                                "source": e.source,
                            })
                        }
                await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            pass

    return EventSourceResponse(event_generator())


# ── API index (no Swagger bundle, no external assets, no token needed) ──
@app.get("/docs", response_class=HTMLResponse, include_in_schema=False)
def api_docs():
    """A readable list of every route. Requests still need the bearer token."""
    import html as html_module

    rows: list[str] = []
    for route in sorted(app.routes, key=lambda item: getattr(item, "path", "")):
        path = getattr(route, "path", "")
        methods = getattr(route, "methods", None)
        if not path.startswith("/api/"):
            continue
        summary = getattr(route, "summary", "") or ""
        verb = "/".join(sorted(methods - {"HEAD", "OPTIONS"})) if methods else ""
        rows.append(
            "<tr><td><code>{verb}</code></td><td><code>{path}</code></td>"
            "<td>{summary}</td></tr>".format(
                verb=html_module.escape(verb),
                path=html_module.escape(path),
                summary=html_module.escape(summary),
            )
        )
    body = (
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
        "endpoint below requires <code>Authorization: Bearer &lt;token&gt;</code>; "
        "the token is printed by <code>astra serve</code> or read from "
        "<code>ASTRA_TOKEN</code>.</p>"
        "<table><thead><tr><th>Method</th><th>Path</th><th>Summary</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></html>"
    )
    return HTMLResponse(content=body)


# ── SPA (read on every request so edits hot-reload) ───────────────────
@app.get("/", response_class=HTMLResponse)
def dashboard():
    from fastapi.responses import HTMLResponse as _HR
    html = (Path(__file__).parent / "dashboard_real.html").read_text(encoding="utf-8")
    return _HR(content=html, headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"})


# ── Brand assets: favicon, PWA icons, manifest ─────────────────────────
@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(Path(__file__).parent / "favicon.ico", media_type="image/x-icon")


app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")


@app.get("/manifest.webmanifest", include_in_schema=False)
def web_manifest():
    return FileResponse(
        Path(__file__).parent / "manifest.webmanifest",
        media_type="application/manifest+json",
    )


def _provider_store() -> ProviderConfigStore:
    return ProviderConfigStore()


def _configured_model() -> str | None:
    """The configured model id, or None. Token counting must not fail a query."""
    try:
        return _provider_store().load().model or None
    except ProviderConfigurationError:
        return None


@app.get("/api/providers/config")
def get_provider_config():
    """Return non-secret provider settings. The API key is never serialized."""
    config = _provider_store().load()
    return ProviderConfigStore.public_view(config)


@app.post("/api/providers/config")
def save_provider_config(payload: Optional[dict] = None):
    """Save provider settings locally; a blank key preserves the stored key."""
    payload = payload or {}
    try:
        config = _provider_store().save(
            provider=str(payload.get("provider", "openai-compatible")),
            base_url=str(payload.get("base_url", "https://api.openai.com/v1")),
            model=str(payload.get("model", "gpt-4o-mini")),
            api_key=payload.get("api_key"),
            clear_api_key=bool(payload.get("clear_api_key", False)),
        )
    except ProviderConfigurationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ProviderConfigStore.public_view(config)


@app.post("/api/providers/test")
async def test_provider_connection():
    """Perform a minimal live request without returning or logging credentials."""
    try:
        config = await run_in_threadpool(_provider_store().load)
        provider = build_provider(config)
        response = await run_in_threadpool(
            provider, "Reply with exactly this text and nothing else: ASTRA_PROVIDER_OK"
        )
        if "ASTRA_PROVIDER_OK" not in response:
            raise ProviderRequestError("provider responded, but the test phrase was missing")
        return {"status": "connected", "provider": config.provider, "model": config.model}
    except (ProviderConfigurationError, ProviderRequestError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/agent/run")
async def agent_run(payload: Optional[dict] = None):
    """Build repository context, call the configured model, and review its patch.

    This endpoint never writes source files. Applying a reviewed edit remains
    a separate explicit operation through the existing patch/apply route.
    """
    from astra.agent.loop import run as run_agent

    payload = payload or {}
    query = str(payload.get("query", "")).strip()
    if not query or len(query) > 4000:
        raise HTTPException(status_code=400, detail="query must contain 1–4000 characters")
    candidate = str(Path(str(payload.get("path", ""))).resolve())
    root = _confine_to_registered_repo(candidate)
    _get_or_create(root)

    try:
        config = _provider_store().load()
        provider = build_provider(config)
        budget = payload.get("max_tokens", 8000)
        try:
            budget = int(budget)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="max_tokens must be an integer") from None
        if not 256 <= budget <= 32000:
            raise HTTPException(status_code=400, detail="max_tokens must be between 256 and 32000")

        pack = await run_in_threadpool(
            partial(
                _orchestrator.query_context,
                root,
                [],
                query,
                budget,
                model=config.model,
            )
        )
        result = await run_in_threadpool(
            run_agent,
            query,
            provider,
            pack,
            root,
        )
    except (ProviderConfigurationError, ProviderRequestError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {
        "status": "reviewed" if result.applies_cleanly else "rejected",
        "risk": result.risk,
        "confidence": result.confidence,
        "downstream": result.downstream,
        "warnings": list(result.warnings),
        "context": {
            "nodes": len(pack.nodes),
            "tokens": pack.total_tokens,
            "token_budget": pack.token_budget,
        },
        "edits": [
            {
                "path": edit.path,
                "reason": edit.reason,
                "added": sorted(diff.added),
                "removed": sorted(diff.removed),
                "modified": sorted(diff.modified),
            }
            for edit, (_path, diff) in zip(result.edits, result.diffs, strict=False)
        ],
    }


@app.post("/api/agent/stream")
async def agent_stream(payload: Optional[dict] = None):
    """The same review as /api/agent/run, streamed token by token.

    The model reply is server-sent events: ``context`` once, ``delta`` per
    content chunk, then either ``review`` (the structured result the panel
    already knows how to render) or ``error``. Nothing is written to disk.
    """
    import json

    from sse_starlette.sse import EventSourceResponse
    from starlette.concurrency import iterate_in_threadpool

    from astra.agent.loop import build_prompt, parse_edits, review

    payload = payload or {}
    query = str(payload.get("query", "")).strip()
    if not query or len(query) > 4000:
        raise HTTPException(status_code=400, detail="query must contain 1–4000 characters")
    candidate = str(Path(str(payload.get("path", ""))).resolve())
    root = _confine_to_registered_repo(candidate)
    _get_or_create(root)

    budget = payload.get("max_tokens", 8000)
    try:
        budget = int(budget)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="max_tokens must be an integer") from None
    if not 256 <= budget <= 32000:
        raise HTTPException(status_code=400, detail="max_tokens must be between 256 and 32000")

    try:
        config = _provider_store().load()
        provider = build_provider(config)
    except ProviderConfigurationError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    pack = await run_in_threadpool(
        partial(
            _orchestrator.query_context,
            root,
            [],
            query,
            budget,
            model=config.model,
        )
    )
    prompt = build_prompt(query, pack)

    def events():
        yield {
            "event": "context",
            "data": json.dumps(
                {
                    "nodes": len(pack.nodes),
                    "tokens": pack.total_tokens,
                    "token_budget": pack.token_budget,
                    "model": config.model,
                }
            ),
        }
        collected: list[str] = []
        try:
            for delta in provider.stream(prompt):
                collected.append(delta)
                yield {"event": "delta", "data": json.dumps({"text": delta})}
        except (ProviderConfigurationError, ProviderRequestError) as exc:
            yield {
                "event": "error",
                "data": json.dumps({"detail": str(exc)}),
            }
            return

        edits, warnings = parse_edits("".join(collected))
        if warnings:
            result = {
                "status": "rejected",
                "risk": "unknown",
                "confidence": 0.0,
                "downstream": 0,
                "warnings": list(warnings),
                "edits": [],
            }
        else:
            reviewed = review(
                tuple(edits),
                root,
                downstream_counts=lambda relative: _dependent_count(root, relative),
            )
            result = {
                "status": "reviewed" if reviewed.applies_cleanly else "rejected",
                "risk": reviewed.risk,
                "confidence": reviewed.confidence,
                "downstream": reviewed.downstream,
                "warnings": list(reviewed.warnings),
                "edits": [
                    {
                        "path": edit.path,
                        "reason": edit.reason,
                        "added": sorted(diff.added),
                        "removed": sorted(diff.removed),
                        "modified": sorted(diff.modified),
                    }
                    for edit, (_path, diff) in zip(
                        reviewed.edits, reviewed.diffs, strict=False
                    )
                ],
            }
        result["context"] = {
            "nodes": len(pack.nodes),
            "tokens": pack.total_tokens,
            "token_budget": pack.token_budget,
        }
        yield {"event": "review", "data": json.dumps(result)}

    return EventSourceResponse(iterate_in_threadpool(events()))


def _dependent_count(root: str, relative: str) -> int:
    """How many nodes an edit to this file reaches; advisory, never fatal."""
    try:
        from astra.graph.query_engine import GraphQueryEngine
        from astra.storage.backend import StorageProvider

        rec = _get_or_create(root)
        storage = StorageProvider(
            backend=rec.storage_backend, db_path=rec.db_path
        ).create()
        storage.connect()
        try:
            analysis = GraphQueryEngine(storage).impact_analysis(
                f"file:{relative}", depth=2
            )
            return max(len(analysis.nodes) - 1, 0)
        finally:
            storage.close()
    except Exception:  # noqa: BLE001 - the count is advisory
        return 0


@app.post("/api/agent/propose")
async def agent_propose(payload: Optional[dict] = None):
    """Answer a question by proposing an edit — without writing anything.

    Takes the same `reply` the agent loop would get from a model, so the caller
    runs the model wherever it likes and posts the answer here. The response is
    the review: which edits were parsed, which were rejected and why, the diff
    of each surviving edit, and the risk. Applying stays /api/patch/apply, a
    separate call, so nothing is written by proposing.
    """
    from astra.agent.loop import parse_edits, review

    payload = payload or {}
    root = _confine_to_registered_repo(str(Path(payload.get("path", "")).resolve()))
    reply = payload.get("reply", "")
    if not isinstance(reply, str):
        raise HTTPException(status_code=400, detail="reply must be a string")
    if len(reply) > _MAX_REPLY_CHARS:
        raise HTTPException(
            status_code=413,
            detail=(
                f"reply is {len(reply)} characters; the limit is "
                f"{_MAX_REPLY_CHARS}"
            ),
        )

    edits, warnings = parse_edits(reply)
    if warnings:
        return {"status": "rejected", "warnings": list(warnings), "edits": []}

    result = review(
        tuple(edits),
        root,
        downstream_counts=lambda relative: _dependent_count(root, relative),
    )

    return {
        "status": "reviewed" if result.applies_cleanly else "rejected",
        "risk": result.risk,
        "confidence": result.confidence,
        "downstream": result.downstream,
        "warnings": list(result.warnings),
        "edits": [
            {
                "path": edit.path,
                "reason": edit.reason,
                "added": sorted(diff.added),
                "removed": sorted(diff.removed),
                "modified": sorted(diff.modified),
            }
            for edit, (_path, diff) in zip(result.edits, result.diffs, strict=False)
        ],
    }


def _server_host() -> str:
    """Bind to loopback by default; opt into network exposure explicitly."""
    return os.environ.get("ASTRA_HOST", "127.0.0.1")


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8780"))
    print("\n  SL-AstraCore Observatory")
    print(f"  Open  http://127.0.0.1:{port}/")
    if not os.environ.get("ASTRA_TOKEN"):
        print(f"  Access token: {_ACCESS_TOKEN}")
    else:
        print("  Access token: loaded from ASTRA_TOKEN")
    roles = _token_registry().roles
    print("  Roles: " + ", ".join(sorted(roles)) + " (ASTRA_OPERATOR_TOKEN / ASTRA_READONLY_TOKEN optional)")
    print("  (authentication is always enabled)\n")
    uvicorn.run(app, host=_server_host(), port=port)
