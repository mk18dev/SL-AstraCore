"""Turn a stored graph into a task-aware, token-bounded context pack.

This lived inside RuntimeOrchestrator as a 250-line method that reached into
the context engine's private attributes. It is a separate concern: the
orchestrator owns repository lifecycle; this module owns pack shape.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from astra.context.context_engine import ContextEngine
from astra.context.token_budget import TokenBudget
from astra.ir.models import (
    ContextEdgeRef,
    ContextNodeRef,
    EdgeType,
    IRConflictNode,
    IRContextPack,
    IRDecisionNode,
    IRPatternNode,
    IRVaultConceptNode,
    NodeType,
    RiskLevel,
    VaultConceptKind,
)
from astra.models.graph_node import GraphNode as GraphNodeModel, node_type_from_ir
from astra.models.knowledge_graph import (
    ConflictGraphNode,
    DecisionGraphNode,
    KnowledgeGraph,
    PatternGraphNode,
)
from astra.runtime.models import RepoRecord
from astra.storage.backend import StorageBackend

_SNIPPET_MAX_LINES = 40
_SNIPPET_PER_NODE_TOKENS = 600
_DEFAULT_TOKEN_BUDGET = 32000


def _truncate_to_tokens(
    text: str,
    token_limit: int,
    counter: Callable[[str], int] | None = None,
) -> str:
    if token_limit <= 0:
        return ""
    measure = counter or TokenBudget.estimate
    if measure(text) <= token_limit:
        return text
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if measure(text[:middle]) <= token_limit:
            low = middle
        else:
            high = middle - 1
    return text[:low].rstrip()


def _fit_text_items(
    items,
    token_limit: int,
    counter: Callable[[str], int] | None = None,
) -> tuple[str, ...]:
    measure = counter or TokenBudget.estimate
    selected: list[str] = []
    used = 0
    for item in items:
        value = str(item)
        cost = measure(value)
        if used + cost <= token_limit:
            selected.append(value)
            used += cost
    return tuple(selected)


def _graph_for(record: RepoRecord, storage: StorageBackend, cache: dict[str, Any]) -> KnowledgeGraph:
    signature = (record.node_count, record.edge_count, record.last_indexed)
    cached = cache.get(record.root_path)
    if cached is not None and cached[0] == signature:
        graph: KnowledgeGraph = cached[1]
        return graph

    graph = KnowledgeGraph()
    for node in storage.get_all_nodes():
        properties = dict(node.metadata or {})
        file_path = getattr(node, "file_path", "") or properties.get("file_path", "")
        if node.type == NodeType.FILE and not file_path:
            file_path = node.id.removeprefix("file:")
        if file_path:
            properties["file_path"] = file_path
        graph_node = GraphNodeModel(
            id=node.id,
            label=node.name or node.id,
            node_type=node_type_from_ir(node.type),
            confidence=node.confidence,
            properties=properties,
        )
        graph.nodes.append(graph_node)
        graph.node_index[graph_node.id] = graph_node
        _index_analytic_node(graph, node, properties)
    for edge in storage.get_all_edges():
        graph.edges.append(edge)
    cache[record.root_path] = (signature, graph)
    return graph


def _severity_of(value: Any) -> RiskLevel:
    if isinstance(value, RiskLevel):
        return value
    try:
        return RiskLevel[str(value).upper()]
    except KeyError:
        return RiskLevel.MEDIUM


def _index_analytic_node(graph: KnowledgeGraph, node, properties: dict) -> None:
    """Fill the pattern/conflict/decision graphs from the stored nodes.

    The selector asks ``KnowledgeGraph.patterns`` and ``.conflicts`` for the
    analysis that belongs to a file. Those collections were never populated, so
    every pack reported "no patterns" no matter what the repository contained.
    The stored nodes are the source of truth; this is the missing join.
    """
    if node.type == NodeType.PATTERN:
        locations = list(properties.get("locations") or ())
        graph.patterns.patterns.append(
            PatternGraphNode(
                id=node.id,
                name=node.name or node.id,
                pattern_type=str(properties.get("pattern_type") or ""),
                occurrences=int(properties.get("occurrences") or len(locations)),
                locations=locations,
                affects=[f"file:{location}" for location in locations],
                confidence=node.confidence,
            )
        )
    elif node.type == NodeType.CONFLICT:
        graph.conflicts.conflicts.append(
            ConflictGraphNode(
                id=node.id,
                source_a=str(properties.get("source_a") or ""),
                source_b=str(properties.get("source_b") or ""),
                conflict_type=str(properties.get("conflict_type") or ""),
                severity=str(properties.get("severity") or "medium"),
                evidence=str(properties.get("evidence") or ""),
                confidence=node.confidence,
            )
        )
    elif node.type == NodeType.DECISION:
        graph.decisions.decisions.append(
            DecisionGraphNode(
                id=node.id,
                decision=str(properties.get("decision") or node.name or ""),
                reason=str(properties.get("reason") or ""),
                impact=str(properties.get("impact") or ""),
                related_files=list(properties.get("related_files") or ()),
                related_concepts=list(properties.get("related_concepts") or ()),
                timestamp=str(properties.get("timestamp") or ""),
                confidence=node.confidence,
            )
        )


def _file_path_of(node: dict[str, Any]) -> str:
    """Return the file a context node belongs to, from its field or its id."""
    explicit = node.get("file_path") or ""
    if explicit:
        return explicit
    node_id = node.get("id", "")
    return node_id.removeprefix("file:") if node_id.startswith("file:") else ""


def _snippet_for(
    node: dict[str, Any],
    token_limit: int,
    *,
    graph: KnowledgeGraph,
    record: RepoRecord,
    counter: Callable[[str], int],
) -> str:
    """Read a bounded source excerpt for one node, or "" when it has no file.

    The path is resolved and then checked to be inside the repository: a graph
    that carries an absolute path from another machine must not turn a context
    pack into an arbitrary file reader.
    """
    if token_limit <= 0:
        return ""
    node_id = node.get("id", "")
    graph_node = graph.node_index.get(node_id)
    properties = graph_node.properties if graph_node is not None else {}
    path = node.get("file_path") or properties.get("file_path") or ""
    if not path and node_id.startswith("file:"):
        path = node_id.removeprefix("file:")
    if not path:
        return ""
    source_file = Path(path)
    if not source_file.is_absolute():
        source_file = Path(record.root_path) / path
    try:
        root = Path(record.root_path).resolve()
        source_file = source_file.resolve()
        source_file.relative_to(root)
        lines = source_file.read_text(encoding="utf-8", errors="replace").splitlines()
    except (OSError, ValueError):
        return ""
    if not lines:
        return ""
    start_line = int(properties.get("line_start") or 0)
    if start_line > 0:
        end_line = min(
            int(properties.get("line_end") or start_line),
            start_line + _SNIPPET_MAX_LINES - 1,
        )
        body = lines[start_line - 1 : end_line]
        header = f"# {node.get('label', source_file.name)} — {source_file.name}:{start_line}-{end_line}"
        excerpt = "\n".join([header, *body])
    else:
        excerpt = "\n".join(lines[:_SNIPPET_MAX_LINES])
    return _truncate_to_tokens(excerpt, token_limit, counter)


def _cached_node(graph: KnowledgeGraph, node_id: str) -> Any:
    return graph.node_index.get(node_id)


def _ir_pattern(graph: KnowledgeGraph, node_id: str) -> IRPatternNode | None:
    """Rebuild the IR pattern node for an id, or None when it left the graph."""
    node = _cached_node(graph, node_id)
    if node is None:
        return None
    properties = node.properties
    return IRPatternNode(
        id=node.id,
        type=NodeType.PATTERN,
        name=node.label,
        source="analysis",
        confidence=node.confidence,
        pattern_type=str(properties.get("pattern_type") or ""),
        occurrences=int(properties.get("occurrences") or 0),
        locations=tuple(properties.get("locations") or ()),
    )


def _ir_conflict(graph: KnowledgeGraph, node_id: str) -> IRConflictNode | None:
    node = _cached_node(graph, node_id)
    if node is None:
        return None
    properties = node.properties
    return IRConflictNode(
        id=node.id,
        type=NodeType.CONFLICT,
        name=node.label,
        source="analysis",
        confidence=node.confidence,
        source_a=str(properties.get("source_a") or ""),
        source_b=str(properties.get("source_b") or ""),
        conflict_type=str(properties.get("conflict_type") or ""),
        severity=_severity_of(properties.get("severity")),
        evidence=str(properties.get("evidence") or ""),
    )


def _ir_decision(graph: KnowledgeGraph, node_id: str) -> IRDecisionNode | None:
    node = _cached_node(graph, node_id)
    if node is None:
        return None
    properties = node.properties
    return IRDecisionNode(
        id=node.id,
        type=NodeType.DECISION,
        name=node.label,
        source="analysis",
        confidence=node.confidence,
        decision=str(properties.get("decision") or node.label),
        reason=str(properties.get("reason") or ""),
        impact=str(properties.get("impact") or ""),
        file_path=str(properties.get("file_path") or ""),
        related_files=tuple(properties.get("related_files") or ()),
        related_concepts=tuple(properties.get("related_concepts") or ()),
    )


def _ir_concept(graph: KnowledgeGraph, node_id: str) -> IRVaultConceptNode | None:
    node = _cached_node(graph, node_id)
    if node is None:
        return None
    properties = node.properties
    try:
        concept_type = VaultConceptKind[str(properties.get("concept_type") or "NOTE")]
    except KeyError:
        concept_type = VaultConceptKind.NOTE
    return IRVaultConceptNode(
        id=node.id,
        type=NodeType.VAULT_CONCEPT,
        name=node.label,
        source="vault",
        confidence=node.confidence,
        concept_type=concept_type,
        file_path=str(properties.get("file_path") or ""),
        linked_code_paths=tuple(properties.get("linked_code_paths") or ()),
        related_concepts=tuple(properties.get("related_concepts") or ()),
        strength=float(properties.get("strength") or node.confidence),
    )


def _collect(graph: KnowledgeGraph, builder: Callable[..., Any], node_ids) -> tuple:
    """Rebuild every referenced analysis node that still exists in the graph."""
    built = []
    for node_id in node_ids:
        item = builder(graph, node_id)
        if item is not None:
            built.append(item)
    return tuple(built)


def build_task_context_pack(
    record: RepoRecord,
    storage: StorageBackend,
    query_intent: str,
    max_tokens: int | None,
    *,
    graph_cache: dict[str, Any],
    frequency_cache: dict[str, Any],
    model: str | None = None,
) -> IRContextPack:
    graph = _graph_for(record, storage, graph_cache)
    signature = (record.node_count, record.edge_count, record.last_indexed)
    cached_frequency = frequency_cache.get(record.root_path)
    if cached_frequency is not None and cached_frequency[0] == signature:
        frequency, files_indexed = cached_frequency[1], cached_frequency[2]
    else:
        frequency, files_indexed = None, None

    effective_budget = max_tokens if max_tokens and max_tokens > 0 else _DEFAULT_TOKEN_BUDGET
    engine = ContextEngine(
        graph,
        document_frequency=frequency,
        files_indexed=files_indexed,
        model=model,
    )
    engine.set_budget(max(1, int(effective_budget * 0.2)))
    analysis, pack, _deps, risks = engine.build_pack(query_intent)
    frequency, files_indexed = engine.carried_over_frequencies()
    frequency_cache[record.root_path] = (signature, frequency, files_indexed)

    # Size every summary against the same counter the pack will report, so
    # total_tokens and the token_estimator metadata cannot disagree.
    counter = engine.token_counter
    summary_each = max(1, int(effective_budget * 0.05))
    task_summary = _truncate_to_tokens(analysis.task, summary_each, counter)
    required_files = _fit_text_items(pack.required_files, summary_each, counter)
    dependency_summary = _fit_text_items(pack.critical_dependencies[:20], summary_each, counter)
    risk_items = [getattr(risk, "node_id", str(risk)) for risk in risks.medium_risk_nodes[:10]]
    hidden_risks = _fit_text_items(risk_items, summary_each, counter)
    summary_tokens = sum(
        counter(value)
        for value in (
            task_summary,
            "\n".join(required_files),
            "\n".join(dependency_summary),
            "\n".join(hidden_risks),
        )
    )
    snippet_allowance = max(0, effective_budget - pack.token_estimate - summary_tokens)

    spent_tokens = 0

    def _ir_node_type(node_id: str) -> NodeType:
        legacy = node_type_from_ir(graph.node_index[node_id].node_type)
        return NodeType[legacy.name]

    ordered = sorted(
        (entry for entry in pack.relevant_nodes if isinstance(entry, dict)),
        key=lambda entry: float(entry.get("relevance", 0.0)),
        reverse=True,
    )
    nodes_with_snippets: list[ContextNodeRef] = []
    for entry in ordered:
        remaining = snippet_allowance - spent_tokens
        per_node = min(remaining, _SNIPPET_PER_NODE_TOKENS)
        snippet = _snippet_for(entry, per_node, graph=graph, record=record, counter=counter) if per_node > 4 else ""
        if snippet:
            spent_tokens += counter(snippet)
        nodes_with_snippets.append(
            ContextNodeRef(
                node_id=entry["id"],
                node_type=(_ir_node_type(entry["id"]) if entry["id"] in graph.node_index else NodeType.FILE),
                name=entry.get("label", ""),
                file_path=_file_path_of(entry),
                snippet=snippet,
                relevance_score=float(entry.get("relevance", 1.0)),
            )
        )
    node_refs = tuple(nodes_with_snippets)
    selected_ids = {node.node_id for node in node_refs}
    edge_refs = tuple(
        ContextEdgeRef(
            from_node=critical["from"],
            to_node=critical["to"],
            edge_type=EdgeType.DEPENDS_ON,
        )
        for critical in pack.critical_dependencies
        if critical["from"] in selected_ids and critical["to"] in selected_ids
    )

    total_tokens = pack.token_estimate + summary_tokens + spent_tokens
    if total_tokens > effective_budget:
        clamped = list(node_refs)
        for index in range(len(clamped) - 1, -1, -1):
            node = clamped[index]
            if not node.snippet or total_tokens <= effective_budget:
                continue
            total_tokens -= counter(node.snippet)
            clamped[index] = ContextNodeRef(
                node_id=node.node_id,
                node_type=node.node_type,
                name=node.name,
                file_path=node.file_path,
                snippet="",
                relevance_score=node.relevance_score,
            )
        node_refs = tuple(clamped)
        total_tokens = min(total_tokens, effective_budget)

    return IRContextPack(
        task_summary=task_summary,
        task_type=analysis.task_type,
        query_intent=query_intent,
        nodes=node_refs,
        edges=edge_refs,
        # The selector already decides which analysis belongs to this task; it
        # was computed and then thrown away, so a caller asking for patterns or
        # conflicts always got empty tuples for a repository that has both.
        patterns=_collect(graph, _ir_pattern, pack.relevant_patterns),
        conflicts=_collect(graph, _ir_conflict, pack.conflicts_to_watch),
        decisions=_collect(graph, _ir_decision, pack.relevant_decisions),
        vault_context=_collect(graph, _ir_concept, pack.relevant_concepts),
        required_files=required_files,
        dependency_summary=dependency_summary,
        hidden_risks=hidden_risks,
        total_tokens=total_tokens,
        token_budget=effective_budget,
        confidence=analysis.confidence,
        metadata={
            "token_estimator": engine.counter_name,
            "token_budget_enforced": True,
            "source_tokens": spent_tokens,
            "metadata_tokens": summary_tokens + pack.token_estimate,
        },
    )
