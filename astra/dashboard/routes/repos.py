"""Repository registration, exploration, context and execution status."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool

from astra.dashboard.services import (
    configured_model,
    confine_to_registered_repo,
    get_or_create,
)
from astra.dashboard.state import emit, state
from astra.scanner.ignore_engine import IgnoreEngine

router = APIRouter()

_EXPLORER_MAX_DEPTH = 12
_EXPLORER_MAX_ENTRIES = 5000


@router.get("/api/repos")
def list_repos():
    return [
        {
            "name": r.name,
            "path": r.root_path,
            "status": r.status.value,
            "nodes": r.node_count,
            "edges": r.edge_count,
            "files": r.file_count,
        }
        for r in state.orchestrator.list_repos()
    ]


@router.post("/api/repos/add")
async def add_repo(payload: dict):
    path = (payload or {}).get("path", "") if isinstance(payload, dict) else str(payload or "")
    if not path:
        return {"status": "error", "message": "path is required"}
    if not os.path.isdir(path):
        raise HTTPException(status_code=400, detail=f"path is not an existing directory: {path}")
    backend = os.environ.get("ASTRA_STORAGE_BACKEND", "duckdb")
    rec = state.orchestrator.register_repo(path, backend=backend)
    state.metrics.increment("repos.added", tags={"name": rec.name})
    emit("repo_registered", {"name": rec.name})

    emit("scan_started", {"repo": rec.name, "path": rec.root_path})
    # Indexing is CPU/IO bound and can take minutes on a large repo. Running it
    # inline blocked the whole event loop, stalling every other endpoint and the
    # SSE stream for the duration.
    rec = await run_in_threadpool(state.orchestrator.index_repo, rec.root_path)
    if rec.status.value == "failed":
        raise HTTPException(status_code=500, detail=f"indexing failed: {rec.error}")
    emit("graph_updated", {"repo": rec.name, "nodes": rec.node_count, "edges": rec.edge_count})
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


@router.post("/api/repos/remove")
async def remove_repo(payload: Optional[dict] = None, path: str = ""):
    p = (payload or {}).get("path", "") if isinstance(payload, dict) else ""
    if not p:
        p = path
    state.orchestrator.remove_repo(str(Path(p).resolve()))
    state.metrics.increment("repos.removed", tags={"path": p})
    return {"status": "removed"}


@router.get("/api/explorer")
def explore_repo(path: str):
    """Filesystem-backed tree for a repo, pruned by the same rules as the index.

    A hosted function keeps its dependencies next to the source (`_vendor`,
    `___vc`), so a raw directory listing showed deployment internals the graph
    had never indexed and a count - 1,185 - that contradicted "files indexed:
    274". The tree now applies `.astraignore`, like the scanner does.
    """
    root = confine_to_registered_repo(str(Path(path).resolve()))
    record = state.orchestrator.get_repo(root)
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


@router.get("/api/context")
def context_pack(path: str, query: str, max_tokens: int = 8000):
    root = str(Path(path).resolve())
    get_or_create(root)
    pack = state.orchestrator.query_context(
        root,
        seed_node_ids=[],
        query_intent=query,
        max_tokens=max_tokens,
        model=configured_model(),
    )
    state.metrics.increment("context.queries", tags={"repo": root})
    emit("context_built", {"repo": root, "query": query, "nodes": len(pack.nodes)})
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
            {
                "id": n.node_id if hasattr(n, "node_id") else getattr(n, "id", ""),
                "name": getattr(n, "name", ""),
                "type": n.node_type.name if hasattr(getattr(n, "node_type", None), "name") else "File",
                "file_path": getattr(n, "file_path", ""),
                "relevance": getattr(n, "relevance_score", 1.0),
            }
            for n in pack.nodes[:30]
        ],
    }


@router.get("/api/execution")
def execution_status(path: str):
    rec = get_or_create(path)
    return {
        "repo": rec.name,
        "status": rec.status.value,
        "last_indexed": rec.last_indexed,
        "files": rec.file_count,
        "nodes": rec.node_count,
        "edges": rec.edge_count,
    }
