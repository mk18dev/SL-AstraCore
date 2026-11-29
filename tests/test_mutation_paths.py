"""Incremental graph mutation and repository path policy.

Both were only exercised indirectly through the orchestrator, so their refusal
paths — deleting what is already gone, re-adding an unchanged edge, an
ambiguous or escaping file path — were never asserted.
"""

from __future__ import annotations

import contextlib

import pytest

from astra.core.paths import UnsafeRepositoryPath, resolve_repo_file
from astra.graph.mutator import (
    GraphMutator,
    compute_diff,
    compute_edge_diff,
)
from astra.ir.models import EdgeType, IRNode, IREdge, NodeType


class FakeStorage:
    """The smallest storage surface GraphMutator uses."""

    def __init__(self):
        self.nodes: dict[str, IRNode] = {}
        self.edges: list[IREdge] = []
        self.batches = 0

    def get_node(self, node_id):
        return self.nodes.get(node_id)

    def add_node(self, node):
        self.nodes[node.id] = node

    def add_nodes(self, nodes):
        for node in nodes:
            self.nodes[node.id] = node

    def get_node_ids(self):
        return set(self.nodes)

    def get_edges(self, from_node=None, to_node=None):
        return [
            edge for edge in self.edges
            if (from_node is None or edge.from_node == from_node)
            and (to_node is None or edge.to_node == to_node)
        ]

    def get_edge_keys(self):
        return {(e.from_node, e.to_node, e.type.name) for e in self.edges}

    def add_edge(self, edge):
        self.edges.append(edge)

    def add_edges(self, edges):
        self.edges.extend(edges)

    def delete_edge(self, from_node, to_node, edge_type):
        self.edges = [
            e for e in self.edges
            if not (e.from_node == from_node and e.to_node == to_node and e.type == edge_type)
        ]

    def delete_node(self, node_id):
        self.nodes.pop(node_id, None)

    @contextlib.contextmanager
    def transaction(self):
        self.batches += 1
        yield


def _node(name="a", node_type=NodeType.FILE, **metadata):
    return IRNode(
        id=f"file:{name}", type=node_type, name=name, source="test", metadata=metadata
    )


def _edge(source="a", target="b", edge_type=EdgeType.IMPORTS):
    return IREdge(from_node=f"file:{source}", to_node=f"file:{target}", type=edge_type)


# ── node mutations ────────────────────────────────────────────────────────

def test_a_new_node_is_added():
    storage = FakeStorage()
    result = GraphMutator(storage).apply_node_upsert(_node())
    assert result.added_nodes == 1
    assert "file:a" in storage.nodes


def test_a_changed_node_is_updated():
    storage = FakeStorage()
    mutator = GraphMutator(storage)
    mutator.apply_node_upsert(_node())
    result = mutator.apply_node_upsert(_node(extra=1))
    assert result.updated_nodes == 1


def test_an_unchanged_node_is_left_alone():
    storage = FakeStorage()
    mutator = GraphMutator(storage)
    mutator.apply_node_upsert(_node())
    result = mutator.apply_node_upsert(_node())
    assert result.updated_nodes == 0 and result.added_nodes == 0


def test_deleting_a_missing_node_is_a_no_op():
    assert GraphMutator(FakeStorage()).apply_node_delete("file:gone").removed_nodes == 0


def test_deleting_a_node_counts_the_edges_that_went_with_it():
    storage = FakeStorage()
    mutator = GraphMutator(storage)
    storage.nodes["file:a"] = _node()
    storage.edges = [_edge("a", "b"), _edge("c", "a")]
    result = mutator.apply_node_delete("file:a")
    assert result.removed_nodes == 1
    assert result.removed_edges == 2


# ── edge mutations ────────────────────────────────────────────────────────

def test_a_new_edge_is_added():
    storage = FakeStorage()
    assert GraphMutator(storage).apply_edge_upsert(_edge()).added_edges == 1
    assert len(storage.edges) == 1


def test_a_changed_edge_is_updated():
    storage = FakeStorage()
    mutator = GraphMutator(storage)
    mutator.apply_edge_upsert(_edge())
    changed = IREdge(from_node="file:a", to_node="file:b", type=EdgeType.IMPORTS, weight=0.2)
    assert mutator.apply_edge_upsert(changed).updated_edges == 1


def test_an_unchanged_edge_is_left_alone():
    storage = FakeStorage()
    mutator = GraphMutator(storage)
    edge = _edge()
    mutator.apply_edge_upsert(edge)
    assert mutator.apply_edge_upsert(edge).updated_edges == 0


def test_deleting_an_absent_edge_is_a_no_op():
    assert GraphMutator(FakeStorage()).apply_edge_delete(
        "file:a", "file:b", EdgeType.IMPORTS
    ).removed_edges == 0


# ── batches ───────────────────────────────────────────────────────────────

def test_a_batch_reports_every_kind_of_change():
    storage = FakeStorage()
    storage.nodes["file:old"] = _node("old")
    storage.edges = [_edge("old", "gone")]
    mutator = GraphMutator(storage)

    result = mutator.apply_batch(
        nodes_to_upsert=[_node("a"), _node("b")],
        nodes_to_delete=["file:old"],
        edges_to_upsert=[_edge("a", "b"), _edge("b", "a")],
        edges_to_delete=[("file:old", "file:gone", EdgeType.IMPORTS)],
    )

    assert storage.batches == 1, "the batch must run in one transaction"
    assert result.added_nodes == 2
    assert result.removed_nodes == 1
    assert result.added_edges >= 2
    assert result.removed_edges == 2


def test_a_batch_without_bulk_support_falls_back_to_single_operations():
    class NoBulk:
        """Bulk methods genuinely absent, so hasattr() is False."""

        def __init__(self):
            self._inner = FakeStorage()

        def __getattr__(self, name):
            if name in ("add_nodes", "add_edges"):
                raise AttributeError(name)
            return getattr(self._inner, name)

    storage = NoBulk()
    mutator = GraphMutator(storage)
    result = mutator.apply_batch(
        nodes_to_upsert=[_node("a"), _node("b")], edges_to_upsert=[_edge()]
    )
    assert result.added_nodes == 2
    assert result.added_edges == 1


# ── diffs ─────────────────────────────────────────────────────────────────

def test_compute_diff_finds_added_changed_and_deleted_nodes():
    old = {"file:a": _node("a"), "file:b": _node("b")}
    new = {"file:b": _node("b", changed=1), "file:c": _node("c")}
    to_upsert, to_delete = compute_diff(old, new)
    assert to_delete == ["file:a"]
    assert {node.id for node in to_upsert} == {"file:b", "file:c"}


def test_compute_edge_diff_finds_added_changed_and_deleted_edges():
    old = [_edge("a", "b"), _edge("b", "c")]
    new = [
        IREdge(from_node="file:b", to_node="file:c", type=EdgeType.IMPORTS, weight=0.5),
        _edge("c", "d"),
    ]
    to_upsert, to_delete = compute_edge_diff(old, new)
    assert to_delete == [("file:a", "file:b", EdgeType.IMPORTS)]
    assert len(to_upsert) == 2


# ── path policy ───────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "   ",
        "\x00",
        "../outside.py",
        "a/../../outside.py",
        "/etc/passwd",
        "C:\\Windows\\system32\\drivers\\etc\\hosts",
        "file.py:stream",
        "CON",
        "nul.txt",
        "trailing.",
    ],
)
def test_unsafe_paths_are_refused(tmp_path, bad_path):
    with pytest.raises(UnsafeRepositoryPath):
        resolve_repo_file(tmp_path, bad_path)


def test_a_non_string_path_is_refused(tmp_path):
    with pytest.raises(UnsafeRepositoryPath, match="must be a string"):
        resolve_repo_file(tmp_path, None)  # type: ignore[arg-type]


def test_a_normal_relative_file_resolves_inside_the_repository(tmp_path):
    (tmp_path / "pkg").mkdir()
    target = tmp_path / "pkg" / "mod.py"
    target.write_text("x = 1\n", encoding="utf-8")
    assert resolve_repo_file(tmp_path, "pkg/mod.py") == target.resolve()


def test_a_backslash_path_is_normalised(tmp_path):
    target = tmp_path / "pkg" / "mod.py"
    target.parent.mkdir()
    target.write_text("x = 1\n", encoding="utf-8")
    assert resolve_repo_file(tmp_path, "pkg\\mod.py") == target.resolve()


def test_the_repository_root_is_not_a_file(tmp_path):
    with pytest.raises(UnsafeRepositoryPath):
        resolve_repo_file(tmp_path, ".")
