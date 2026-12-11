"""GraphQuery's traversal edges: a miss, a non-file node, a cycle.

`test_graph_query_engine_contracts.py` covers the queries a pack uses. What is
left here is the shape of the loops: a path lookup that walks past symbol nodes
and returns nothing, a breadth-first walk that must not revisit a node, and the
crude stemmer's refusal to turn a two-letter base into a word.
"""

from __future__ import annotations

import pytest

from astra.context.graph_query import GraphQuery, _light_stem
from astra.ir.models import EdgeType, IREdge
from astra.models.graph_node import GraphNode, NodeType
from astra.models.knowledge_graph import KnowledgeGraph


def make_query(nodes, edges=()):
    return GraphQuery(KnowledgeGraph(nodes=list(nodes), edges=list(edges)))


def file_node(path):
    return GraphNode(id=f"file:{path}", label=path, node_type=NodeType.FILE)


# ── the stemmer ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("word", "stem"),
    [
        ("doing", ""),
        ("sing", ""),
        ("indexing", "index"),
        ("decisions", "decision"),
        ("running", "run"),
    ],
)
def test_the_light_stemmer_only_stems_words_it_can_stand_behind(word, stem):
    assert _light_stem(word) == stem


# ── path lookup ────────────────────────────────────────────────────────────


def test_a_path_lookup_walks_past_symbols_and_reports_a_miss():
    nodes = [
        GraphNode(id="symbol:charge", label="src/billing.py::charge", node_type=NodeType.SYMBOL),
        file_node("src/billing.py"),
    ]
    query = make_query(nodes)

    assert query.find_by_path("billing.py") == ["file:src/billing.py"]
    assert query.find_by_path("missing.py") == [], "a miss is an empty list, not None"


# ── neighbour walk ─────────────────────────────────────────────────────────


def test_a_neighbour_walk_visits_each_node_once_and_stops_at_the_limit():
    nodes = [file_node("a.py"), file_node("b.py"), file_node("c.py")]
    edges = [
        IREdge(from_node="file:a.py", to_node="file:b.py", type=EdgeType.IMPORTS),
        IREdge(from_node="file:a.py", to_node="file:c.py", type=EdgeType.IMPORTS),
        IREdge(from_node="file:b.py", to_node="file:c.py", type=EdgeType.IMPORTS),
        IREdge(from_node="file:c.py", to_node="file:b.py", type=EdgeType.IMPORTS),
    ]
    query = make_query(nodes, edges)

    assert query.neighbors("file:a.py", max_depth=1) == ["file:b.py", "file:c.py"]
    assert query.neighbors("file:a.py", max_depth=2) == ["file:b.py", "file:c.py"]


def test_a_neighbour_walk_from_an_unknown_node_is_empty():
    query = make_query([file_node("a.py")])

    assert query.neighbors("file:missing.py") == []


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
