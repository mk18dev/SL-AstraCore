"""Pick a connected, representative sample of the graph for visualisation.

This is graph domain logic, not transport: the dashboard chart needs a real
subgraph rather than two independently sliced lists, and the rules about which
nodes may seed that sample belong next to the graph rather than in the server.
"""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from typing import Any, Sequence

_ANNOTATION_TYPES = frozenset({"vault_concept", "decision", "pattern", "conflict", "config"})


def is_generated(node: Any) -> bool:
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
    return any(marker in label for marker in ("/vendor/", "/vendored/", "/node_modules/", "/_vendor/", "/___vc/"))


def is_annotation(node: Any) -> bool:
    """True for the derived nodes the enrichers add to the graph.

    A convention like `naming:snake_case` links to every function that follows
    it, so it out-degrees every real file and the sample turned into another
    dandelion. Annotations stay in the picture as neighbours, not as seeds.
    """
    kind = getattr(node, "type", None)
    return str(getattr(kind, "value", kind) or "").lower() in _ANNOTATION_TYPES


def connected_sample(nodes: Sequence[Any], edges: Sequence[Any], limit: int) -> tuple[list[Any], list[Any]]:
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
            node_id for node_id in degree if not is_generated(by_id[node_id]) and not is_annotation(by_id[node_id])
        ]
        if not seed_pool:
            seed_pool = list(degree)
        seeds = sorted(seed_pool, key=lambda node_id: (-degree[node_id], node_id))[: max(1, limit // 5)]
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
    kept = [edge for edge in edges if edge.from_node in ids and edge.to_node in ids]
    return chosen, kept
