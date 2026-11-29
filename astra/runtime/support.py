"""Small helpers shared by the orchestrator and the runtime sub-modules.

These used to live at the bottom or top of `orchestrator.py`. They are pure
functions with no runtime state, so keeping them in their own module lets
`reconstruction` and `scanning` use them without importing the orchestrator
(which imports both of those, and would otherwise be a cycle).
"""

from __future__ import annotations

from pathlib import Path

from astra.ir.models import IRSymbol, NodeType, SymbolKind


def symbol_kind(raw) -> SymbolKind:
    """The stored symbol kind, which is a name in metadata, not an enum.

    VARIABLE is the fallback because every SymbolKind member is a concrete
    thing a parser can find, and an unrecognised name is closer to a variable
    than to a class.
    """
    if isinstance(raw, SymbolKind):
        return raw
    try:
        return SymbolKind[str(raw)]
    except KeyError:
        return SymbolKind.VARIABLE


def read_text(path: str) -> str:
    """Module level so the thread pool does not capture `self` per task."""
    return Path(path).read_text(encoding="utf-8", errors="replace")


def repo_key(root_path: str) -> str:
    """The dict key for a repository.

    One spelling per path, so registering a path and then looking it up by a
    short name, a relative path or a trailing slash finds the same record.
    Only the Windows runners use 8.3 names in temp paths, so only they hit
    this — as "Repository not registered" on a repo that was registered.
    """
    return str(Path(root_path).resolve())


_SYMBOL_KIND_TO_NODE_TYPE = {
    SymbolKind.FUNCTION: NodeType.FUNCTION,
    SymbolKind.CLASS: NodeType.CLASS,
    SymbolKind.METHOD: NodeType.METHOD,
    SymbolKind.VARIABLE: NodeType.VARIABLE,
    SymbolKind.CONSTANT: NodeType.CONSTANT,
    SymbolKind.TYPE_ALIAS: NodeType.CLASS,
}


def symbol_node_type(symbol: IRSymbol) -> NodeType:
    return _SYMBOL_KIND_TO_NODE_TYPE.get(symbol.kind, NodeType.FUNCTION)


def symbol_node_id(file_node_id: str, symbol: IRSymbol) -> str:
    """Stable, collision-resistant id for a symbol node.

    A file can define the same name twice (methods in different classes), so the
    line number participates in the identity.
    """
    return f"{file_node_id}::symbol:{symbol.name}:{symbol.line_start}"
