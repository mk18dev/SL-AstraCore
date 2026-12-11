"""Filesystem scanning: the walker, the ignore rules and the repository indexer.

`RepositoryScanner` is the only name this package exports, and it imports the
whole structural model (`astra.models`) plus the metadata extractor and the
statistics engine. Nothing on the dashboard's import path uses it — the
orchestrator walks the tree through `astra.runtime.scanning` — so importing
`astra.scanner.filesystem_walker` used to pay for ~150 ms of unused model
compilation. The name resolves on first access instead, the same way
`astra.storage` defers its backends.
"""

from __future__ import annotations

__all__ = ["RepositoryScanner"]


def __getattr__(name):
    if name == "RepositoryScanner":
        from astra.scanner.repository_scanner import RepositoryScanner

        return RepositoryScanner
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
