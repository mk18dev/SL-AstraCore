"""Shared application services the route modules depend on.

These are the pieces that are neither state (mutable singletons) nor HTTP
plumbing: repository confinement, lazy indexing, provider configuration and
the advisory dependency count.
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import HTTPException

from astra.dashboard.state import state
from astra.providers import ProviderConfigStore, ProviderConfigurationError
from astra.runtime.health import HealthDiagnostics

#: Health probes for /api/status and /api/health.
health = HealthDiagnostics()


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
        record = state.orchestrator.index_repo(root)
    return record


def provider_store() -> ProviderConfigStore:
    return ProviderConfigStore()


def configured_model() -> str | None:
    """The configured model id, or None. Token counting must not fail a query."""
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
