"""Turn a stored graph into a task-aware, token-bounded context pack.

This lived inside RuntimeOrchestrator as a 250-line method that reached into
the context engine's private attributes. It is a separate concern: the
orchestrator owns repository lifecycle; this module owns pack shape.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from astra.context.context_engine import ContextEngine
from astra.context.token_budget import TokenBudget
from astra.ir.models import (
    ContextEdgeRef,
    ContextNodeRef,
    EdgeType,
    IRContextPack,
    NodeType,
)
from astra.models.graph_node import GraphNode as GraphNodeModel, node_type_from_ir
from astra.models.knowledge_graph import KnowledgeGraph
from astra.runtime.models import RepoRecord
from astra.storage.backend import StorageBackend

_SNIPPET_MAX_LINES = 40
_SNIPPET_PER_NODE_TOKENS = 600
_DEFAULT_TOKEN_BUDGET = 32000


def _truncate_to_tokens(text: str, token_limit: int) -> str:
    if token_limit <= 0:
        return ""
    if TokenBudget.estimate(text) <= token_limit:
        return text
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if TokenBudget.estimate(text[:middle]) <= token_limit:
            low = middle
        else:
            high = middle - 1
    return text[:low].rstrip()


def _fit_text_items(items, token_limit: int) -> tuple[str, ...]:
    selected: list[str] = []
    used = 0
    for item in items:
        value = str(item)
        cost = TokenBudget.estimate(value)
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
    for edge in storage.get_all_edges():
        graph.edges.append(edge)
    cache[record.root_path] = (signature, graph)
    return graph


def build_task_context_pack(
    record: RepoRecord,
    storage: StorageBackend,
    query_intent: str,
    max_tokens: int | None,
    *,
    graph_cache: dict[str, Any],
    frequency_cache: dict[str, Any],
) -> IRContextPack:
    graph = _graph_for(record, storage, graph_cache)
    signature = (record.node_count, record.edge_count, record.last_indexed)
    cached_frequency = frequency_cache.get(record.root_path)
    if cached_frequency is not None and cached_frequency[0] == signature:
        frequency, files_indexed = cached_frequency[1], cached_frequency[2]
    else:
        frequency, files_indexed = None, None

    effective_budget = (
        max_tokens if max_tokens and max_tokens > 0 else _DEFAULT_TOKEN_BUDGET
    )
    engine = ContextEngine(graph, document_frequency=frequency, files_indexed=files_indexed)
    engine.set_budget(max(1, int(effective_budget * 0.2)))
    analysis, pack, _deps, risks = engine.build_pack(query_intent)
    frequency, files_indexed = engine.carried_over_frequencies()
    frequency_cache[record.root_path] = (signature, frequency, files_indexed)

    summary_each = max(1, int(effective_budget * 0.05))
    task_summary = _truncate_to_tokens(analysis.task, summary_each)
    required_files = _fit_text_items(pack.required_files, summary_each)
    dependency_summary = _fit_text_items(pack.critical_dependencies[:20], summary_each)
    risk_items = [
        getattr(risk, "node_id", str(risk)) for risk in risks.medium_risk_nodes[:10]
    ]
    hidden_risks = _fit_text_items(risk_items, summary_each)
    summary_tokens = sum(
        TokenBudget.estimate(value)
        for value in (
            task_summary,
            "\n".join(required_files),
            "\n".join(dependency_summary),
            "\n".join(hidden_risks),
        )
    )
    snippet_allowance = max(0, effective_budget - pack.token_estimate - summary_tokens)

    def _file_path_of(node: dict) -> str:
        explicit = node.get("file_path") or ""
        if explicit:
            return explicit
        node_id = node.get("id", "")
        return node_id.removeprefix("file:") if node_id.startswith("file:") else ""

    def _snippet_for(node: dict, token_limit: int = 0) -> str:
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
            body = lines[start_line - 1:end_line]
            header = (
                f"# {node.get('label', source_file.name)} — "
                f"{source_file.name}:{start_line}-{end_line}"
            )
            excerpt = "\n".join([header, *body])
        else:
            excerpt = "\n".join(lines[:_SNIPPET_MAX_LINES])
        return _truncate_to_tokens(excerpt, token_limit)

    def _ir_node_type(node_id: str) -> NodeType:
        legacy = node_type_from_ir(graph.node_index[node_id].node_type)
        return NodeType[legacy.name]

    spent_tokens = 0
    nodes_with_snippets: list[ContextNodeRef] = []
    ordered = sorted(
        (entry for entry in pack.relevant_nodes if isinstance(entry, dict)),
        key=lambda entry: float(entry.get("relevance", 0.0)),
        reverse=True,
    )
    for entry in ordered:
        remaining = snippet_allowance - spent_tokens
        per_node = min(remaining, _SNIPPET_PER_NODE_TOKENS)
        snippet = _snippet_for(entry, token_limit=per_node) if per_node > 4 else ""
        if snippet:
            spent_tokens += TokenBudget.estimate(snippet)
        nodes_with_snippets.append(
            ContextNodeRef(
                node_id=entry["id"],
                node_type=(
                    _ir_node_type(entry["id"])
                    if entry["id"] in graph.node_index
                    else NodeType.FILE
                ),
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
            total_tokens -= TokenBudget.estimate(node.snippet)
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
        required_files=required_files,
        dependency_summary=dependency_summary,
        hidden_risks=hidden_risks,
        total_tokens=total_tokens,
        token_budget=effective_budget,
        confidence=analysis.confidence,
        metadata={
            "token_estimator": "conservative-utf8-heuristic",
            "token_budget_enforced": True,
            "source_tokens": spent_tokens,
            "metadata_tokens": summary_tokens + pack.token_estimate,
        },
    )
