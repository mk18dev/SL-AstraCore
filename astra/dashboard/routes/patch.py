"""Patch review/application and execution journal endpoints."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool

from astra.dashboard.security import _MAX_PATCH_TEXT_CHARS
from astra.dashboard.services import confine_to_registered_repo
from astra.dashboard.state import emit, state

router = APIRouter()


@router.get("/api/patch/diff")
def patch_diff(path: str, file_path: str = ""):
    """Show file content as a diff-ready block (read confined to registered repos)."""
    root = str(Path(path).resolve())
    if file_path and os.path.isfile(file_path):
        fp = file_path
    elif file_path:
        fp = os.path.join(root, file_path)
    else:
        return {"file": "", "lines": [], "message": "No file selected"}
    try:
        fp = confine_to_registered_repo(fp)
    except HTTPException as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc.detail)) from None
    if not os.path.isfile(fp):
        return {"file": fp, "lines": [], "error": "not a file"}
    try:
        with open(fp, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        lines = [{"num": i + 1, "text": line, "type": "context"} for i, line in enumerate(content.splitlines())]
        return {"file": fp, "lines": lines[:200], "total": len(lines)}
    except OSError as e:
        return {"file": fp, "lines": [], "error": str(e)}


@router.post("/api/patch/apply")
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

    root = confine_to_registered_repo(path)
    if not file_path:
        raise HTTPException(status_code=400, detail="file_path is required")
    if not isinstance(old_text, str) or not isinstance(new_text, str):
        raise HTTPException(status_code=400, detail="old_text and new_text must be strings")
    for label, value in (("old_text", old_text), ("new_text", new_text)):
        if len(value) > _MAX_PATCH_TEXT_CHARS:
            raise HTTPException(
                status_code=413,
                detail=(f"{label} is {len(value)} characters; the limit is {_MAX_PATCH_TEXT_CHARS}"),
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

    state.metrics.increment("patch.applied", tags={"repo": root})
    emit("patch_applied", {"file": file_path, "repo": root})
    state.journal.log_event(
        "patch_apply",
        {
            "file": file_path,
            "repo": root,
            "old_text": old_text,
            "new_text": new_text,
            "fingerprint": fingerprint,
        },
    )
    return {"status": "applied", "file": file_path, "fingerprint": fingerprint}


@router.post("/api/patch/analyze")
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
    root = confine_to_registered_repo(str(payload.get("path", "")))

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
    record = state.orchestrator.get_repo(root)
    if record is not None:
        storage = StorageProvider(backend=record.storage_backend, db_path=record.db_path).create()
        storage.connect()
        try:
            try:
                analysis = GraphQueryEngine(storage).impact_analysis(f"file:{target}", depth=2)
                dep_impact = {
                    "upstream": 0,
                    "downstream": max(len(analysis.nodes) - 1, 0),
                    "affected_files": [node.name for node in analysis.nodes[:20]],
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


@router.get("/api/executions/journal")
def journal_recent(limit: int = 50):
    """Recent journaled execution entries."""
    events = state.journal.read_events()[-limit:]
    return [
        {
            "timestamp": e.get("timestamp", ""),
            "type": e.get("type", ""),
            "sequence": e.get("sequence", 0),
            "data": e.get("data", {}),
        }
        for e in events
    ]


@router.post("/api/executions/replay")
async def replay_executions(payload: Optional[dict] = None):
    """Replay journaled execution events through ReplayEngine.

    Accepts {"journal_path": "..."} (confined to registered repos or the
    runtime journal itself) and optionally {"from_sequence": N}.
    """
    payload = payload or {}
    journal_path = payload.get("journal_path") or state.journal.journal_path
    from_sequence = payload.get("from_sequence")

    from astra.runtime.replay_engine import ReplayEngine

    try:
        if os.path.abspath(journal_path) != os.path.abspath(state.journal.journal_path):
            journal_path = confine_to_registered_repo(journal_path)
    except HTTPException as exc:
        return {"status": "error", "message": str(exc.detail)}

    engine = ReplayEngine(journal_path)
    engine.load_journal()

    replayed: list[dict] = []

    def _collect(event):
        replayed.append(
            {
                "event_type": event.event_type,
                "payload": event.payload,
                "timestamp": event.timestamp,
                "sequence": event.sequence,
            }
        )

    if from_sequence is not None:
        try:
            sequence = int(from_sequence)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="from_sequence must be an integer") from None
        if sequence < 0:
            raise HTTPException(status_code=400, detail="from_sequence cannot be negative")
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
