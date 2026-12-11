"""The analysis join and the helper branches the pack tests never reach.

`build_task_context_pack` now carries patterns, conflicts, decisions and vault
concepts out of the stored graph. Those four collectors, the severity fallback
and the "the node left the graph" cases are only exercised here: a pack built
from file nodes alone never asks for them.

The clamp at the end of `build_task_context_pack` is also covered: it exists
because a snippet measured by the engine's counter can overshoot the allowance
the pack computed, which is exactly what the fake snippet here simulates.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import cast

import pytest

from astra.context.token_budget import TokenBudget
from astra.ir.models import IRFileNode, NodeType, RiskLevel, VaultConceptKind
from astra.models.knowledge_graph import KnowledgeGraph
from astra.runtime import context_builder as cb
from astra.runtime.context_builder import (
    _collect,
    _graph_for,
    _index_analytic_node,
    _ir_conflict,
    _ir_concept,
    _ir_decision,
    _ir_pattern,
    _severity_of,
    _snippet_for,
)
from astra.runtime.models import RepoRecord
from astra.storage.backend import StorageBackend


class FakeStorage:
    def __init__(self, nodes=(), edges=()):
        self._nodes = list(nodes)
        self._edges = list(edges)

    def get_all_nodes(self):
        return list(self._nodes)

    def get_all_edges(self):
        return list(self._edges)


def make_node(rel_path, **metadata):
    return IRFileNode(
        id=f"file:{rel_path}",
        type=NodeType.FILE,
        name=rel_path,
        source="test",
        file_path=rel_path,
        metadata=metadata,
    )


def record(root, nodes=1, edges=0):
    return RepoRecord(
        root_path=str(root),
        name="repo",
        node_count=nodes,
        edge_count=edges,
        last_indexed="2026-01-01T00:00:00",
    )


def graph_of(root, nodes):
    storage = cast(StorageBackend, FakeStorage(nodes))
    return _graph_for(record(root, nodes=len(nodes)), storage, {})


# ── severity ───────────────────────────────────────────────────────────────


def test_severity_accepts_the_enum_a_name_and_falls_back_for_junk():
    assert _severity_of(RiskLevel.HIGH) is RiskLevel.HIGH
    assert _severity_of("high") is RiskLevel.HIGH
    assert _severity_of("critical") is RiskLevel.MEDIUM
    assert _severity_of(None) is RiskLevel.MEDIUM


# ── the analytic join ──────────────────────────────────────────────────────


def test_a_stored_decision_fills_the_decision_graph():
    graph = KnowledgeGraph()
    node = SimpleNamespace(type=NodeType.DECISION, id="decision:1", name="use postgres", confidence=0.8)

    _index_analytic_node(
        graph,
        node,
        {
            "reason": "sqlite cannot take the write volume",
            "impact": "migrations move to alembic",
            "related_files": ["db.py"],
            "related_concepts": ["note:storage"],
        },
    )

    decision = graph.decisions.decisions[0]
    assert decision.id == "decision:1"
    assert decision.decision == "use postgres"
    assert decision.reason == "sqlite cannot take the write volume"
    assert decision.impact == "migrations move to alembic"
    assert decision.related_files == ["db.py"]
    assert decision.confidence == 0.8


def test_a_stored_conflict_fills_the_conflict_graph():
    graph = KnowledgeGraph()
    node = SimpleNamespace(type=NodeType.CONFLICT, id="conflict:1", name="two charge paths", confidence=0.6)

    _index_analytic_node(
        graph,
        node,
        {
            "source_a": "billing.py",
            "source_b": "legacy.py",
            "conflict_type": "duplicate-logic",
            "severity": "high",
            "evidence": "both subtract one",
        },
    )

    conflict = graph.conflicts.conflicts[0]
    assert conflict.conflict_type == "duplicate-logic"
    assert conflict.severity == "high"
    assert conflict.evidence == "both subtract one"


def test_a_stored_pattern_records_its_locations_and_occurrences():
    graph = KnowledgeGraph()
    node = SimpleNamespace(type=NodeType.PATTERN, id="pattern:1", name="lazy import", confidence=0.7)

    _index_analytic_node(graph, node, {"pattern_type": "import-cycle", "locations": ["a.py", "b.py"]})

    pattern = graph.patterns.patterns[0]
    assert pattern.pattern_type == "import-cycle"
    assert pattern.occurrences == 2
    assert pattern.locations == ["a.py", "b.py"]
    assert pattern.affects == ["file:a.py", "file:b.py"]


# ── collectors ─────────────────────────────────────────────────────────────


def test_referenced_analysis_that_left_the_graph_is_dropped():
    graph = KnowledgeGraph()

    for builder in (_ir_pattern, _ir_conflict, _ir_decision, _ir_concept):
        assert _collect(graph, builder, ["gone:1"]) == (), "an id with no node must not be rebuilt"


def test_each_analysis_kind_is_rebuilt_from_the_stored_node(tmp_path):
    storage = FakeStorage(
        [
            make_node(
                "pkg/a.py",
                pattern_type="import-cycle",
                occurrences=3,
                locations=["a.py", "b.py"],
            ),
            make_node(
                "pkg/b.py",
                source_a="a.py",
                source_b="b.py",
                conflict_type="duplicate-logic",
                severity="sideways",
                evidence="both charge twice",
            ),
            make_node(
                "pkg/c.py",
                decision="keep the v1 endpoint",
                reason="clients still call it",
                impact="two handlers to maintain",
                related_files=["api.py"],
            ),
            make_node("pkg/d.py", concept_type="RULE", strength=0.9),
            make_node("pkg/e.py", concept_type="NOT_A_KIND"),
        ]
    )
    graph = graph_of(tmp_path, storage._nodes)

    pattern = _ir_pattern(graph, "file:pkg/a.py")
    assert pattern is not None
    assert pattern.pattern_type == "import-cycle"
    assert pattern.locations == ("a.py", "b.py")

    conflict = _ir_conflict(graph, "file:pkg/b.py")
    assert conflict is not None
    assert conflict.source_a == "a.py"
    assert conflict.severity is RiskLevel.MEDIUM, "an unknown severity falls back to medium"

    decision = _ir_decision(graph, "file:pkg/c.py")
    assert decision is not None
    assert decision.decision == "keep the v1 endpoint"
    assert decision.file_path == "pkg/c.py"

    known = _ir_concept(graph, "file:pkg/d.py")
    assert known is not None
    assert known.concept_type is VaultConceptKind.RULE
    assert known.strength == 0.9

    unknown = _ir_concept(graph, "file:pkg/e.py")
    assert unknown is not None
    assert unknown.concept_type is VaultConceptKind.NOTE, "an unknown concept kind is a note"


def test_a_collector_keeps_every_node_it_can_rebuild(tmp_path):
    graph = graph_of(tmp_path, [make_node("pkg/a.py", concept_type="IDEA"), make_node("pkg/b.py")])

    rebuilt = _collect(graph, _ir_concept, ["file:pkg/a.py", "file:pkg/missing.py", "file:pkg/b.py"])

    assert [item.id for item in rebuilt] == ["file:pkg/a.py", "file:pkg/b.py"]


# ── snippets ───────────────────────────────────────────────────────────────


def test_a_zero_token_allowance_reads_nothing(tmp_path):
    assert (
        _snippet_for(
            {"id": "file:app.py"},
            0,
            graph=KnowledgeGraph(),
            record=record(tmp_path),
            counter=TokenBudget.estimate,
        )
        == ""
    )


def test_the_node_id_names_the_file_when_no_path_is_carried(tmp_path):
    (tmp_path / "app.py").write_text("def main():\n    return 1\n", encoding="utf-8")

    snippet = _snippet_for(
        {"id": "file:app.py", "label": "app"},
        200,
        graph=KnowledgeGraph(),
        record=record(tmp_path),
        counter=TokenBudget.estimate,
    )

    assert "def main():" in snippet
    assert "return 1" in snippet


def test_the_file_of_a_node_comes_from_its_field_or_its_id():
    assert cb._file_path_of({"file_path": "src/a.py", "id": "node:1"}) == "src/a.py"
    assert cb._file_path_of({"id": "file:src/b.py"}) == "src/b.py"
    assert cb._file_path_of({"id": "symbol:charge"}) == ""


def test_a_snippet_for_a_node_that_names_no_file_is_empty(tmp_path):
    assert (
        _snippet_for(
            {"id": "symbol:charge"},
            200,
            graph=KnowledgeGraph(),
            record=record(tmp_path),
            counter=TokenBudget.estimate,
        )
        == ""
    )


# ── clamping ───────────────────────────────────────────────────────────────


def test_a_snippet_that_overshoots_the_allowance_is_dropped(tmp_path, monkeypatch):
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "util.py").write_text("y = 2\n", encoding="utf-8")
    storage = FakeStorage([make_node("app.py"), make_node("util.py")])

    # The engine's counter and the allowance can disagree (a model tokenizer
    # against the estimator). Simulate a snippet that ignores its limit.
    monkeypatch.setattr(cb, "_snippet_for", lambda node, limit, **kwargs: "x" * 4000)

    pack = cb.build_task_context_pack(
        record(tmp_path, nodes=2),
        cast(StorageBackend, storage),
        "explain the app",
        600,
        graph_cache={},
        frequency_cache={},
    )

    assert pack.total_tokens <= pack.token_budget
    assert pack.nodes[-1].snippet == "", "the over-budget snippet is removed"


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
