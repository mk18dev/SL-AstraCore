"""Pack assembly from a stored graph: snippets, clamping, and caching.

`build_task_context_pack` is where the token budget stops being a number in a
report and starts removing content. These tests give it a real directory, a
real graph and a deliberately small budget.
"""

from __future__ import annotations

import pytest

from astra.ir.models import (
    IREdge,
    IRFileNode,
    EdgeType,
    NodeType,
)
from astra.runtime.context_builder import (
    _fit_text_items,
    _graph_for,
    _truncate_to_tokens,
    build_task_context_pack,
)
from astra.runtime.models import RepoRecord


class FakeStorage:
    def __init__(self, nodes=(), edges=()):
        self._nodes = list(nodes)
        self._edges = list(edges)

    def get_all_nodes(self):
        return list(self._nodes)

    def get_all_edges(self):
        return list(self._edges)


def make_node(rel_path, name=None, file_path="__default__", **metadata):
    if file_path == "__default__":
        metadata.setdefault("file_path", rel_path)
    elif file_path is not None:
        metadata["file_path"] = file_path
    return IRFileNode(
        id=f"file:{rel_path}",
        type=NodeType.FILE,
        name=name or rel_path,
        source="test",
        file_path=rel_path,
        metadata=metadata,
    )


def record(root, nodes=1, edges=0):
    return RepoRecord(
        root_path=str(root), name="repo", node_count=nodes,
        edge_count=edges, last_indexed="2026-01-01T00:00:00",
    )


def build(root, storage, query="explain the app", max_tokens=4000, graph_cache=None,
          frequency_cache=None):
    return build_task_context_pack(
        record(root, nodes=len(storage._nodes), edges=len(storage._edges)),
        storage,
        query,
        max_tokens,
        graph_cache=graph_cache if graph_cache is not None else {},
        frequency_cache=frequency_cache if frequency_cache is not None else {},
    )


# ── helpers ───────────────────────────────────────────────────────────────

def test_a_zero_token_limit_truncates_to_nothing():
    assert _truncate_to_tokens("hello world", 0) == ""


def test_truncation_keeps_what_fits():
    text = "a" * 300
    kept = _truncate_to_tokens(text, 10)
    assert 0 < len(kept) < len(text)
    assert kept == kept.rstrip()


def test_text_items_stop_at_the_limit():
    kept = _fit_text_items(["a" * 30, "b" * 30, "c" * 30], token_limit=15)
    assert kept == ("a" * 30,)


# ── graph assembly ────────────────────────────────────────────────────────

def test_the_graph_is_built_once_and_reused(tmp_path):
    node = make_node("app.py")
    record_obj = record(tmp_path, nodes=1)
    storage = FakeStorage([node])
    cache = {}

    first = _graph_for(record_obj, storage, cache)
    second = _graph_for(record_obj, storage, cache)

    assert first is second
    assert first.node_index["file:app.py"].label == "app.py"


def test_a_file_node_without_a_path_takes_it_from_the_id(tmp_path):
    node = IRFileNode(
        id="file:src/mod.py", type=NodeType.FILE, name="mod.py", source="test"
    )
    graph = _graph_for(record(tmp_path, nodes=1), FakeStorage([node]), {})
    assert graph.node_index["file:src/mod.py"].properties["file_path"] == "src/mod.py"


# ── pack shape ────────────────────────────────────────────────────────────

@pytest.fixture
def repo_with_file(tmp_path):
    (tmp_path / "app.py").write_text(
        "def main():\n" + "".join(f"    x{i} = {i}\n" for i in range(8)), encoding="utf-8"
    )
    nodes = [make_node("app.py")]
    return tmp_path, FakeStorage(nodes)


def test_the_pack_maps_nodes_and_edges(repo_with_file):
    root, storage = repo_with_file
    storage._nodes.append(make_node("util.py"))
    storage._edges.append(
        IREdge(from_node="file:app.py", to_node="file:util.py", type=EdgeType.IMPORTS)
    )

    pack = build(root, storage)

    assert {n.node_id for n in pack.nodes} == {"file:app.py", "file:util.py"}
    assert pack.edges
    assert pack.token_budget == 4000
    assert pack.total_tokens <= pack.token_budget


def test_a_snippet_is_read_from_disk(repo_with_file):
    root, storage = repo_with_file
    pack = build(root, storage)
    app = next(n for n in pack.nodes if n.node_id == "file:app.py")
    assert "def main():" in app.snippet


def test_a_relative_path_is_resolved_against_the_repository(repo_with_file):
    root, storage = repo_with_file
    # The node has an explicit relative path; the file exists only under root.
    pack = build(root, storage)
    assert any(n.snippet for n in pack.nodes)


def test_an_empty_file_yields_no_snippet(tmp_path):
    (tmp_path / "empty.py").write_text("", encoding="utf-8")
    pack = build(tmp_path, FakeStorage([make_node("empty.py")]), query="empty")
    assert pack.nodes
    assert all(n.snippet == "" for n in pack.nodes)


def test_a_tiny_budget_drops_snippets_rather_than_overshooting(repo_with_file):
    root, storage = repo_with_file
    pack = build(root, storage, max_tokens=60)
    assert pack.total_tokens <= pack.token_budget
    app = next(n for n in pack.nodes if n.node_id == "file:app.py")
    assert len(app.snippet) < (root / "app.py").read_text(encoding="utf-8").__len__()


def test_a_node_outside_the_repository_gets_no_snippet(tmp_path):
    outside = tmp_path.parent / "outside-pack.py"
    outside.write_text("secret = 1\n", encoding="utf-8")
    try:
        storage = FakeStorage([make_node("escape.py", file_path=str(outside))])
        pack = build(tmp_path, storage, query="escape")
        assert pack.nodes
        assert all(n.snippet == "" for n in pack.nodes)
    finally:
        outside.unlink(missing_ok=True)


def test_a_missing_file_gets_no_snippet(tmp_path):
    pack = build(tmp_path, FakeStorage([make_node("gone.py")]), query="gone")
    assert pack.nodes
    assert all(n.snippet == "" for n in pack.nodes)


def test_snippets_are_limited_to_the_declared_line_range(tmp_path):
    lines = "".join(f"line{i} = {i}\n" for i in range(80))
    (tmp_path / "big.py").write_text(lines, encoding="utf-8")
    node = make_node("big.py", line_start=10, line_end=15)
    pack = build(tmp_path, FakeStorage([node]), query="big file")
    snippet = pack.nodes[0].snippet
    assert "big.py:10-15" in snippet.splitlines()[0]
    assert "line8 " not in snippet


def test_a_zero_budget_falls_back_to_the_default(tmp_path):
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    pack = build(tmp_path, FakeStorage([make_node("app.py")]), max_tokens=0)
    assert pack.token_budget == 32000


def test_the_frequency_cache_is_reused_for_the_same_signature(tmp_path):
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    storage = FakeStorage([make_node("app.py")])
    frequency_cache = {}
    graph_cache = {}

    build(tmp_path, storage, graph_cache=graph_cache, frequency_cache=frequency_cache)
    assert str(tmp_path) in frequency_cache

    first = frequency_cache[str(tmp_path)]
    build(tmp_path, storage, graph_cache=graph_cache, frequency_cache=frequency_cache)
    assert frequency_cache[str(tmp_path)] == first

if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
