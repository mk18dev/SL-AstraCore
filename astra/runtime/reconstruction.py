"""Rebuild parse results for files an incremental run did not parse.

Kept out of `orchestrator.py` because it only reads the storage backend and
knows nothing about the orchestrator's state: it is a pure function over the
graph, which makes it testable without a running index.
"""

from __future__ import annotations

from typing import Sequence

from astra.ir.models import (
    EdgeType,
    FileRole,
    IRDependency,
    IRFileNode,
    IRFileParseResult,
    IRSymbol,
)
from astra.runtime.support import symbol_kind
from astra.storage.backend import StorageBackend


def _stored_role(raw) -> FileRole:
    """The stored role, which is a member *name* on the node metadata.

    `orchestrator` writes `role.name`, so a lookup by value would answer
    UNKNOWN for every file and quietly strip the role off every skipped file.
    An integer is still accepted because a graph written by an older build
    stored the value.
    """
    if isinstance(raw, FileRole):
        return raw
    try:
        return FileRole[str(raw)]
    except KeyError:
        pass
    try:
        return FileRole(int(raw))
    except (TypeError, ValueError):
        return FileRole.UNKNOWN


def _as_file_node(node) -> IRFileNode:
    """Rebuild an IRFileNode from a flattened graph row.

    Storage returns plain IRNode rows; a file is an IRFileNode, which is a
    subclass carrying file_path, language and role. Those three live in
    metadata once flattened into a row, so read them back from there.
    """
    metadata = dict(node.metadata or {})
    file_path = getattr(node, "file_path", "") or metadata.get("file_path", "")
    if not file_path:
        file_path = node.id.removeprefix("file:")
    language = getattr(node, "language", "") or metadata.get("language", "")
    role = getattr(node, "role", None)
    if role is None:
        role = _stored_role(metadata.get("role", FileRole.UNKNOWN.name))
    return IRFileNode(
        id=node.id,
        type=node.type,
        name=node.name,
        source=node.source,
        confidence=node.confidence,
        file_path=file_path,
        language=language,
        role=role,
        # The recorded import list rides along, and it is the whole reason this
        # function exists: without it a skipped file rebuilds no edges and
        # every import touching it disappears.
        metadata=metadata,
    )


def reconstruct_parse_results(
    storage: StorageBackend,
    paths: Sequence[str],
) -> list[IRFileParseResult]:
    """Rebuild lightweight parse results for files this run did not parse.

    The import resolver needs each file's dependency list, and only that. The
    dependencies were recorded on the symbol nodes when the file was indexed,
    so they can be read back instead of re-parsing the source — which is the
    difference between an incremental run and a full one.

    Symbols come back too, because _common_root reads file nodes and the
    resolver matches module names against them; a result with only a file node
    and no dependencies would resolve nothing.
    """
    if not paths:
        return []
    wanted = {f"file:{p}" for p in paths}
    by_id = {node.id: node for node in storage.get_all_nodes()}

    file_by_id = {node_id: _as_file_node(node) for node_id, node in by_id.items() if node_id in wanted}

    # Symbols hang off their file through a BELONGS_TO edge; group them so one
    # pass over the edges serves every file.
    symbols_by_file: dict[str, list] = {}
    for edge in storage.get_all_edges():
        if edge.type != EdgeType.BELONGS_TO or edge.to_node not in wanted:
            continue
        symbol = by_id.get(edge.from_node)
        if symbol is not None:
            symbols_by_file.setdefault(edge.to_node, []).append(symbol)

    rebuilt: list[IRFileParseResult] = []
    for file_id in sorted(wanted):
        node = file_by_id.get(file_id)
        if node is None:
            continue
        file_path = node.file_path
        file_metadata = dict(node.metadata or {})

        symbols: list[IRSymbol] = []
        for symbol in symbols_by_file.get(file_id, ()):
            properties = dict(symbol.metadata or {})
            # A stored symbol row is an IRNode; kind and the line numbers live
            # in metadata once flattened into a graph_nodes row.
            symbols.append(
                IRSymbol(
                    name=symbol.name,
                    kind=symbol_kind(properties.get("kind")),
                    file_path=file_path,
                    line_start=int(properties.get("line_start", 0) or 0),
                    line_end=int(properties.get("line_end", 0) or 0),
                    parent=properties.get("parent", ""),
                )
            )

        # The import list was recorded on the file node when this file was
        # indexed; it is what lets its edges be rebuilt without its source.
        dependencies = [
            IRDependency(
                source_file=file_path,
                target_module=entry.get("target_module", ""),
                kind=entry.get("kind", ""),
                line=int(entry.get("line", 0) or 0),
                level=int(entry.get("level", 0) or 0),
            )
            for entry in (file_metadata.get("dependencies") or [])
            if entry.get("target_module")
        ]

        rebuilt.append(
            IRFileParseResult(
                file_path=file_path,
                language=node.language,
                file_node=node,
                symbols=tuple(symbols),
                dependencies=tuple(dependencies),
            )
        )
    return rebuilt
