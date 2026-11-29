"""What the selector puts in a pack, and what it leaves out.

The selector is the only place that decides which nodes and risks reach the
model. Every branch here is a claim about the pack: a decision node becomes a
decision, a config file is included when the strategy asks, a volatile node is
called out as a hidden risk.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from astra.context.context_selector import ContextSelector
from astra.models.graph_node import GraphNode, NodeType


class FakeGraphQuery:
    def __init__(self, nodes, entry=(), edges=None):
        self._nodes = {node.id: node for node in nodes}
        self._entry = list(entry)
        self._edges = list(edges or [])
        self._kg = SimpleNamespace(nodes=list(nodes), edges=self._edges)
        self.path_hits = {}
        self.keyword_hits = {}

    def find_by_path(self, scope):
        return self.path_hits.get(scope, [])

    def find_by_keyword(self, keyword):
        return self.keyword_hits.get(keyword, [])

    def find_entry_points(self):
        return list(self._entry)

    def upstream(self, node_id, depth=1):
        return []

    def downstream(self, node_id, depth=1):
        return []

    def related_vault_concepts(self, node_id):
        return []

    def find_conflicts_for(self, node_ids):
        return []

    def find_patterns_for(self, node_ids):
        return []

    def get_node(self, node_id):
        return self._nodes.get(node_id)


class FakeRanking:
    """Keeps the incoming order and gives every node the same score."""

    def __init__(self, score=0.5):
        self._score = score
        self.terms_seen = "unset"

    def rank(self, node_ids, task_analysis, terms=None):
        self.terms_seen = terms
        return [(node_id, self._score) for node_id in node_ids]


def task(**overrides):
    values = {
        "task": "explain the billing flow",
        "target_scope": [],
        "keywords": [],
        "confidence": 0.8,
        "task_type": SimpleNamespace(value="explain"),
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def node(node_id, node_type=NodeType.FILE, label=None, **properties):
    return GraphNode(
        id=node_id,
        label=label or node_id.split(":")[-1],
        node_type=node_type,
        properties=properties,
    )


def selector(gq, score=0.5):
    return ContextSelector(gq, FakeRanking(score))


# ── seeds ─────────────────────────────────────────────────────────────────

def test_scope_and_keyword_hits_become_seeds():
    gq = FakeGraphQuery([node("file:a.py"), node("file:b.py")])
    gq.path_hits["a.py"] = ["file:a.py"]
    gq.keyword_hits["billing"] = ["file:b.py"]

    pack, _, _ = selector(gq).select(
        task(target_scope=["a.py"], keywords=["billing"]), {"max_nodes": 5}
    )

    assert {n["id"] for n in pack.relevant_nodes} == {"file:a.py", "file:b.py"}
    assert pack.metadata["seed_ids"] == {"file:a.py", "file:b.py"}


def test_without_seeds_the_entry_points_are_used():
    gq = FakeGraphQuery([node("file:a.py")], entry=["file:a.py"])
    pack, _, _ = selector(gq).select(task(), {"max_nodes": 5})
    assert [n["id"] for n in pack.relevant_nodes] == ["file:a.py"]


def test_a_task_with_no_seeds_and_no_entry_points_yields_an_empty_pack():
    gq = FakeGraphQuery([])
    pack, deps, risks = selector(gq).select(task(), {"max_nodes": 5})
    assert pack.relevant_nodes == []
    assert deps.direct == []
    assert risks.overall_risk_score == 0.0


# ── keywords drive ranking ────────────────────────────────────────────────

def test_query_keywords_are_passed_to_the_ranking_lowercased():
    gq = FakeGraphQuery([node("file:a.py")], entry=["file:a.py"])
    ranking = FakeRanking()
    ContextSelector(gq, ranking).select(task(keywords=["Billing", "TAX"]), {})
    assert ranking.terms_seen == ["billing", "tax"]


def test_no_keywords_means_no_terms():
    gq = FakeGraphQuery([node("file:a.py")], entry=["file:a.py"])
    ranking = FakeRanking()
    ContextSelector(gq, ranking).select(task(), {})
    assert ranking.terms_seen is None


# ── node shapes ───────────────────────────────────────────────────────────

def test_a_decision_node_is_reported_as_a_decision():
    gq = FakeGraphQuery([node("decision:use-pg", NodeType.DECISION)], entry=["decision:use-pg"])
    pack, _, _ = selector(gq).select(task(), {})
    assert pack.relevant_decisions == ["decision:use-pg"]


def test_a_file_node_without_properties_falls_back_to_its_id():
    gq = FakeGraphQuery([node("file:src/app.py", label="app.py")], entry=["file:src/app.py"])
    pack, _, _ = selector(gq).select(task(), {})
    assert pack.relevant_nodes[0]["file_path"] == "src/app.py"


def test_a_non_file_node_without_a_path_reports_an_empty_path():
    gq = FakeGraphQuery([node("func:main", NodeType.FUNCTION, label="main")], entry=["func:main"])
    pack, _, _ = selector(gq).select(task(), {})
    assert pack.relevant_nodes[0]["file_path"] == ""


def test_the_relevance_score_is_kept_on_the_node():
    gq = FakeGraphQuery([node("file:a.py")], entry=["file:a.py"])
    pack, _, _ = selector(gq, score=0.75).select(task(), {})
    assert pack.relevant_nodes[0]["relevance"] == 0.75


# ── strategy switches ─────────────────────────────────────────────────────

def test_config_nodes_are_included_only_when_asked():
    config = node("config:astra", NodeType.CONFIG, label="astra.yaml")
    # No seeds and no entry points: the only way in is include_config.
    gq = FakeGraphQuery([config])

    without = selector(gq).select(task(), {"max_nodes": 5})[0]
    with_configs = selector(gq).select(
        task(), {"max_nodes": 5, "include_config": True}
    )[0]

    assert "config:astra" not in {n["id"] for n in without.relevant_nodes}
    assert "config:astra" in {n["id"] for n in with_configs.relevant_nodes}


def test_the_node_count_is_capped_by_the_strategy():
    nodes = [node(f"file:{i}.py") for i in range(10)]
    gq = FakeGraphQuery(nodes, entry=[n.id for n in nodes])
    pack, _, _ = selector(gq).select(task(), {"max_nodes": 3})
    assert len(pack.relevant_nodes) == 3


# ── dependency snapshot ───────────────────────────────────────────────────

def test_critical_edges_are_limited_to_the_selected_nodes():
    from astra.models.graph_edge import EdgeType, GraphEdge

    a, b = node("file:a.py"), node("file:b.py")
    edge = GraphEdge(from_node="file:a.py", to_node="file:b.py",
                     edge_type=EdgeType.USES)
    gq = FakeGraphQuery([a, b], entry=["file:a.py", "file:b.py"], edges=[edge])
    pack, _, _ = selector(gq).select(task(), {"max_nodes": 5})
    assert pack.critical_dependencies == [
        {"from": "file:a.py", "to": "file:b.py", "type": "uses", "weight": 1.0}
    ]


# ── risk summary ──────────────────────────────────────────────────────────

def test_high_and_medium_risk_nodes_are_counted():
    high = node("file:h.py", risk="high")
    medium = node("file:m.py", risk="medium")
    low = node("file:l.py")
    gq = FakeGraphQuery([high, medium, low], entry=[high.id, medium.id, low.id])
    _, _, risks = selector(gq).select(task(), {"max_nodes": 5})
    # (1 * 3 + 1 * 1) / 5 nodes, but only 3 are selected -> /3
    assert risks.high_risk_nodes == ["file:h.py"]
    assert risks.medium_risk_nodes == ["file:m.py"]
    assert risks.overall_risk_score > 0


def test_a_volatile_node_is_listed_in_the_risk_summary():
    volatile = node("file:v.py", stability="volatile")
    gq = FakeGraphQuery([volatile], entry=[volatile.id])
    _, _, risks = selector(gq).select(task(), {"max_nodes": 5})
    assert risks.volatile_nodes == ["file:v.py"]


# ── hidden risks ──────────────────────────────────────────────────────────

def test_an_orphan_and_a_volatile_node_are_hidden_risks():
    orphan = GraphNode(id="file:o.py", label="o.py", is_orphan=True)
    volatile = GraphNode(id="file:v.py", label="v.py", properties={"stability": "volatile"})
    gq = FakeGraphQuery([orphan, volatile], entry=["file:o.py", "file:v.py"])
    pack, _, _ = selector(gq).select(task(), {"max_nodes": 5})
    assert any("orphan" in risk for risk in pack.hidden_risks)
    assert any("volatile" in risk for risk in pack.hidden_risks)


def test_conflicts_and_high_risk_nodes_are_hidden_risks():
    high = GraphNode(id="file:h.py", label="h.py", properties={"risk": "high"})
    gq = FakeGraphQuery([high], entry=["file:h.py"])
    gq.find_conflicts_for = lambda _ids: ["c1", "c2"]
    pack, _, _ = selector(gq).select(
        task(), {"max_nodes": 5, "include_conflicts": True}
    )
    assert "2 related conflict(s) require attention" in pack.hidden_risks
    assert "1 high-risk node(s) in context" in pack.hidden_risks


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
