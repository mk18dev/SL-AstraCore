"""Graph inspection endpoints: sample, node detail, impact and shortest path."""

from __future__ import annotations

from fastapi import APIRouter

from astra.dashboard.services import get_or_create
from astra.graph.sampling import connected_sample

router = APIRouter()


@router.get("/api/graph/sample")
def graph_sample(path: str, limit: int = 50):
    rec = get_or_create(path)
    from astra.storage.backend import StorageProvider

    storage = StorageProvider(backend=rec.storage_backend, db_path=rec.db_path).create()
    storage.connect()
    try:
        capped = max(10, min(limit, 600))
        nodes, edges = connected_sample(storage.get_all_nodes(), storage.get_all_edges(), capped)
        return {
            "repo": rec.name,
            "nodes": [
                {"id": n.id, "name": n.name, "type": n.type.value if hasattr(n.type, "value") else str(n.type)}
                for n in nodes
            ],
            "edges": [
                {
                    "source": e.from_node,
                    "target": e.to_node,
                    "type": e.type.value if hasattr(e.type, "value") else str(e.type),
                }
                for e in edges[:2000]
            ],
        }
    finally:
        storage.close()


@router.get("/api/graph/node")
def graph_node(path: str, node_id: str):
    """Node detail with dependency/dependent names for the Execution Engine panel."""
    rec = get_or_create(path)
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


@router.get("/api/graph/impact")
def graph_impact(path: str, node_id: str, depth: int = 3):
    """Blast radius of a change: what a node's edit reaches, via BFS over the graph.

    Backed by GraphQueryEngine.impact_analysis, which was written, tested and
    never reachable from the app.
    """
    rec = get_or_create(path)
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


@router.get("/api/graph/path")
def graph_path(path: str, from_id: str, to_id: str):
    """Shortest import path between two nodes, or null when unreachable."""
    rec = get_or_create(path)
    from astra.graph.query_engine import GraphQueryEngine
    from astra.storage.backend import StorageProvider

    storage = StorageProvider(backend=rec.storage_backend, db_path=rec.db_path).create()
    storage.connect()
    try:
        route = GraphQueryEngine(storage).shortest_path(from_id, to_id)
        return {"from": from_id, "to": to_id, "path": route, "length": len(route) - 1 if route else None}
    finally:
        storage.close()
