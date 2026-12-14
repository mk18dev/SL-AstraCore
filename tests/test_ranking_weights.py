"""What separates two otherwise identical nodes, and the bounds on the caches.

`score()` gives the same file a different weight depending on properties the
graph records about it, not about the question: an orphan is weaker evidence
than a connected file, and a file marked high risk is worth surfacing. The
ranking also keeps two process-wide caches, and a long-lived dashboard must not
grow them without limit.
"""

import logging

from astra.context import ranking as ranking_module
from astra.context.ranking import Ranking
from astra.models.graph_node import GraphNode, NodeType

logging.disable(logging.CRITICAL)


def _node(node_id: str, label: str, node_type=NodeType.FILE, confidence: float = 0.5, **properties) -> GraphNode:
    return GraphNode(
        id=node_id,
        label=label,
        node_type=node_type,
        confidence=confidence,
        properties=properties,
    )


def _ranking(nodes, edges=()) -> Ranking:
    ranking = Ranking.__new__(Ranking)
    ranking._kg = type("KG", (), {"node_index": {n.id: n for n in nodes}, "edges": list(edges)})()
    ranking._adj = {}
    ranking._reverse_adj = {}
    for edge in edges:
        ranking._adj[edge.from_node] = ranking._adj.get(edge.from_node, 0) + 1
        ranking._reverse_adj[edge.to_node] = ranking._reverse_adj.get(edge.to_node, 0) + 1
    ranking._files_indexed = max(len(nodes), 1)
    ranking._document_frequency = {}
    return ranking


def test_a_high_risk_file_outranks_the_same_file_at_low_risk():
    high = _node("file:high.py", "high.py", risk="high", file_path="high.py")
    low = _node("file:low.py", "low.py", risk="low", file_path="low.py")

    ranking = _ranking([high, low])

    assert ranking.score("file:high.py") > ranking.score("file:low.py")


def test_an_orphan_file_is_weaker_evidence_than_a_connected_one():
    linked = _node("file:linked.py", "linked.py", file_path="linked.py")
    orphan = _node("file:orphan.py", "orphan.py", file_path="orphan.py")
    orphan.is_orphan = True

    ranking = _ranking([linked, orphan])

    assert ranking.score("file:orphan.py") < ranking.score("file:linked.py")


def test_a_node_that_is_not_in_the_graph_scores_zero():
    """A pack is built from the graph, so the guard is only reached if a stale id
    reaches the ranker; it must read as "irrelevant", not raise."""
    ranking = _ranking([_node("file:a.py", "a.py", file_path="a.py")])

    assert ranking.score("file:missing.py") == 0.0


def test_the_source_terms_cache_is_cleared_at_its_limit(tmp_path, monkeypatch):
    """Each entry costs a file read to recompute, and nothing else: clearing is
    always safe, so the limit is a hard bound rather than a guess."""
    source = tmp_path / "app.py"
    source.write_text("def handler():\n    return 1\n", encoding="utf-8")
    node = _node(f"file:{source}", "app.py", file_path=str(source))
    ranking = _ranking([node])

    monkeypatch.setattr(ranking_module, "_SOURCE_TERMS_CACHE_LIMIT", 1)
    ranking_module._SOURCE_TERMS_CACHE.clear()
    ranking_module._SOURCE_TERMS_CACHE["stale.py"] = {"stale"}
    try:
        terms = ranking._source_terms_of(node)

        assert terms, "an existing file should still give its vocabulary"
        assert "stale.py" not in ranking_module._SOURCE_TERMS_CACHE
        assert ranking_module._SOURCE_TERMS_CACHE[str(source)] == terms
    finally:
        ranking_module._SOURCE_TERMS_CACHE.clear()


def test_the_vector_cache_is_cleared_at_its_limit(monkeypatch):
    node = _node("file:a.py", "a.py", node_type=NodeType.FUNCTION, file_path="a.py")
    ranking = _ranking([node])

    monkeypatch.setattr(ranking_module, "_VECTOR_CACHE_LIMIT", 1)
    ranking_module._VECTOR_CACHE.clear()
    stale_key = ("other.py", NodeType.FILE, "other.py")
    ranking_module._VECTOR_CACHE[stale_key] = {1: 0.5}
    try:
        similarity = ranking._embedding_similarity(node, ["handler"])

        assert 0.0 <= similarity <= 1.0
        assert stale_key not in ranking_module._VECTOR_CACHE, "the cache grew past its limit"
    finally:
        ranking_module._VECTOR_CACHE.clear()
