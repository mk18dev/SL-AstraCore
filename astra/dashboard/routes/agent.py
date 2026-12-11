"""Agent endpoints: one-shot review, streamed review, and dry-run proposals."""

from __future__ import annotations

import json
from functools import partial
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool

from astra.dashboard.security import _MAX_REPLY_CHARS
from astra.dashboard.services import (
    confine_to_registered_repo,
    dependent_count,
    get_or_create,
    provider_store,
)
from astra.dashboard.state import state

router = APIRouter()


@router.post("/api/agent/run")
async def agent_run(payload: Optional[dict] = None):
    """Build repository context, call the configured model, and review its patch.

    This endpoint never writes source files. Applying a reviewed edit remains
    a separate explicit operation through the existing patch/apply route.
    """
    from astra.agent.loop import run as run_agent
    from astra.providers import (
        ProviderConfigurationError,
        ProviderRequestError,
        build_provider,
    )

    payload = payload or {}
    query = str(payload.get("query", "")).strip()
    if not query or len(query) > 4000:
        raise HTTPException(status_code=400, detail="query must contain 1–4000 characters")
    candidate = str(Path(str(payload.get("path", ""))).resolve())
    root = confine_to_registered_repo(candidate)
    get_or_create(root)

    try:
        config = provider_store().load()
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
                state.orchestrator.query_context,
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


@router.post("/api/agent/stream")
async def agent_stream(payload: Optional[dict] = None):
    """The same review as /api/agent/run, streamed token by token.

    The model reply is server-sent events: ``context`` once, ``delta`` per
    content chunk, then either ``review`` (the structured result the panel
    already knows how to render) or ``error``. Nothing is written to disk.
    """
    from sse_starlette.sse import EventSourceResponse
    from starlette.concurrency import iterate_in_threadpool

    from astra.agent.loop import build_prompt, parse_edits, review
    from astra.providers import (
        ProviderConfigurationError,
        ProviderRequestError,
        build_provider,
    )

    payload = payload or {}
    query = str(payload.get("query", "")).strip()
    if not query or len(query) > 4000:
        raise HTTPException(status_code=400, detail="query must contain 1–4000 characters")
    candidate = str(Path(str(payload.get("path", ""))).resolve())
    root = confine_to_registered_repo(candidate)
    get_or_create(root)

    budget = payload.get("max_tokens", 8000)
    try:
        budget = int(budget)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="max_tokens must be an integer") from None
    if not 256 <= budget <= 32000:
        raise HTTPException(status_code=400, detail="max_tokens must be between 256 and 32000")

    try:
        config = provider_store().load()
        provider = build_provider(config)
    except ProviderConfigurationError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    pack = await run_in_threadpool(
        partial(
            state.orchestrator.query_context,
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
                downstream_counts=lambda relative: dependent_count(root, relative),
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
                    for edit, (_path, diff) in zip(reviewed.edits, reviewed.diffs, strict=False)
                ],
            }
        result["context"] = {
            "nodes": len(pack.nodes),
            "tokens": pack.total_tokens,
            "token_budget": pack.token_budget,
        }
        yield {"event": "review", "data": json.dumps(result)}

    return EventSourceResponse(iterate_in_threadpool(events()))


@router.post("/api/agent/propose")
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
    root = confine_to_registered_repo(str(Path(payload.get("path", "")).resolve()))
    reply = payload.get("reply", "")
    if not isinstance(reply, str):
        raise HTTPException(status_code=400, detail="reply must be a string")
    if len(reply) > _MAX_REPLY_CHARS:
        raise HTTPException(
            status_code=413,
            detail=(f"reply is {len(reply)} characters; the limit is {_MAX_REPLY_CHARS}"),
        )

    edits, warnings = parse_edits(reply)
    if warnings:
        return {"status": "rejected", "warnings": list(warnings), "edits": []}

    result = review(
        tuple(edits),
        root,
        downstream_counts=lambda relative: dependent_count(root, relative),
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
