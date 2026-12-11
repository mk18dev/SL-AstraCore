"""Shared application services the route modules depend on.

These are the pieces that are neither state (mutable singletons) nor HTTP
plumbing: repository confinement, lazy indexing, provider configuration and
the advisory dependency count.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import HTTPException

from astra.core.logger import get_logger
from astra.dashboard.state import PROJECT_ROOT, state
from astra.runtime.health import HealthDiagnostics

if TYPE_CHECKING:  # pragma: no cover - imported for type checkers only
    from astra.providers import ProviderConfigStore

logger = get_logger("astra.dashboard.services")

#: Health probes for /api/status and /api/health.
health = HealthDiagnostics()

#: Serialises the deferred index so two concurrent first requests do not walk
#: the tree twice. The orchestrator locks per repository as well; this stops the
#: second caller from queueing behind a scan it does not need to repeat.
_index_lock = threading.Lock()


def ensure_indexed() -> None:
    """Index repositories that are registered but not yet indexed.

    The hosted entry point registers the deployed tree at import time and leaves
    the scan here, so a cold start answers the shell immediately. Measured
    before this split: every cold start spent ~5s indexing before the first byte
    of HTML (8.9s for /docs). Failures stay advisory — a dashboard that reports
    a registered repo with zero nodes is better than a 500.

    A repository whose committed snapshot was built for this exact tree is
    adopted instead of indexed: the database is copied into ASTRA_HOME and the
    record is marked active, so the first data request reads a graph rather than
    rebuilding one. See `astra.runtime.snapshot`.
    """
    pending = [r for r in state.orchestrator.list_repos() if r.status.value == "registered"]
    if not pending:
        return
    with _index_lock:
        for record in pending:
            if record.status.value != "registered":
                continue
            if _adopt_snapshot(record):
                continue
            try:
                state.orchestrator.index_repo(record.root_path)
            except Exception as exc:  # noqa: BLE001 - one repo must not fail the page
                logger.warning("deferred index failed for %s: %s", record.name, exc)


def _adopt_snapshot(record) -> bool:
    """Use the shipped graph for this tree, if there is one. Never raises."""
    try:
        from astra.runtime.snapshot import restore

        counts = restore(PROJECT_ROOT, record.root_path, record.db_path, record.storage_backend)
        if counts is None:
            return False
        state.orchestrator.adopt_snapshot(record.root_path, **counts)
        logger.info(
            "adopted the committed graph snapshot for %s: %s nodes",
            record.name,
            counts["node_count"],
        )
        return True
    except Exception as exc:  # noqa: BLE001 - the scan below is the fallback
        logger.warning("graph snapshot unavailable for %s: %s", getattr(record, "name", record), exc)
        return False


def registered_roots() -> list[str]:
    return [record.root_path for record in state.orchestrator.list_repos()]


def confine_to_registered_repo(candidate: str) -> str:
    """Resolve candidate path and refuse anything outside registered repos.

    All file-read/write endpoints must go through this. Prevents arbitrary
    filesystem read/write from the dashboard. Uses resolve() so symlinks
    pointing outside a registered repo are rejected, not just `..` paths.
    """
    resolved = str(Path(candidate).resolve())
    for root in registered_roots():
        try:
            Path(resolved).relative_to(str(Path(root).resolve()))
            return resolved
        except ValueError:
            continue
    raise HTTPException(
        status_code=403,
        detail=f"path is outside registered repositories: {os.path.basename(resolved)}",
    )


def get_or_create(path: str):
    """Look up an already-registered repo. Never registers a new one.

    Registration is an explicit POST (/api/repos/add). Auto-registering here meant
    every read endpoint could pull an arbitrary directory into the graph — and,
    because /api/patch/apply is confined to *registered* roots, hand the caller
    write access to it too.
    """
    root = str(Path(path).resolve())
    record = state.orchestrator.get_repo(root)
    if record is None:
        raise HTTPException(status_code=404, detail=f"repository not registered: {os.path.basename(root)}")
    if record.status.value == "registered":
        # Through `ensure_indexed`, so a shipped snapshot is adopted here too.
        # This path used to call `index_repo` directly: the dashboard loads seven
        # endpoints in parallel, and whichever of them was not /api/status scanned
        # the tree instead of adopting the graph the deployment shipped with it.
        ensure_indexed()
        record = state.orchestrator.get_repo(root) or record
    return record


def provider_store() -> ProviderConfigStore:
    # Imported here: `astra.providers` reads the secrets file and urllib at
    # import, and every dashboard request that is not a model call does not
    # need it. It used to be a module-level import in this service module,
    # which is on the import path of the shell.
    from astra.providers import ProviderConfigStore

    return ProviderConfigStore()


def configured_model() -> str | None:
    """The configured model id, or None. Token counting must not fail a query."""
    from astra.providers import ProviderConfigurationError

    try:
        return provider_store().load().model or None
    except ProviderConfigurationError:
        return None


def dependent_count(root: str, relative: str) -> int:
    """How many nodes an edit to this file reaches; advisory, never fatal."""
    try:
        from astra.graph.query_engine import GraphQueryEngine
        from astra.storage.backend import StorageProvider

        record = get_or_create(root)
        storage = StorageProvider(backend=record.storage_backend, db_path=record.db_path).create()
        storage.connect()
        try:
            analysis = GraphQueryEngine(storage).impact_analysis(f"file:{relative}", depth=2)
            return max(len(analysis.nodes) - 1, 0)
        finally:
            storage.close()
    except Exception:  # noqa: BLE001 - the count is advisory
        return 0
