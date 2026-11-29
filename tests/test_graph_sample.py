"""The chart sample has to be a real subgraph, not two unrelated slices.

These tests pin the contract the dashboard relies on: every edge points at two
nodes that are in the payload, the sample is capped, and it is grown from the
highest-degree nodes so the picture shows a neighbourhood rather than the first
rows of storage.
"""

from dataclasses import dataclass

import dashboard_app


@dataclass
class Node:
    id: str
    name: str


@dataclass
class Edge:
    from_node: str
    to_node: str


def _graph(size: int) -> tuple[list[Node], list[Edge]]:
    nodes = [Node(f"n{i}", f"file{i}.py") for i in range(size)]
    edges = [Edge("n0", f"n{i}") for i in range(1, size)]
    edges += [Edge(f"n{i}", f"n{(i + 1) % size}") for i in range(1, size)]
    return nodes, edges


def test_edges_only_reference_nodes_in_the_sample():
    nodes, edges = _graph(100)
    picked, kept = dashboard_app._connected_sample(nodes, edges, 25)
    ids = {node.id for node in picked}
    assert len(picked) == 25
    assert kept
    for edge in kept:
        assert edge.from_node in ids
        assert edge.to_node in ids


def test_the_sample_is_connected_from_the_hub():
    nodes, edges = _graph(80)
    picked, _ = dashboard_app._connected_sample(nodes, edges, 30)
    ids = {node.id for node in picked}
    adjacency = {node_id: set() for node_id in ids}
    for edge in edges:
        if edge.from_node in ids and edge.to_node in ids:
            adjacency[edge.from_node].add(edge.to_node)
            adjacency[edge.to_node].add(edge.from_node)
    seen = {"n0"}
    queue = ["n0"]
    while queue:
        for neighbour in adjacency[queue.pop()]:
            if neighbour not in seen:
                seen.add(neighbour)
                queue.append(neighbour)
    assert seen == ids


def test_a_small_graph_is_returned_whole():
    nodes, edges = _graph(8)
    picked, kept = dashboard_app._connected_sample(nodes, edges, 50)
    assert {node.id for node in picked} == {node.id for node in nodes}
    assert len(kept) == len(edges)


def test_the_sample_is_stable_between_calls():
    nodes, edges = _graph(60)
    first = [node.id for node in dashboard_app._connected_sample(nodes, edges, 20)[0]]
    second = [node.id for node in dashboard_app._connected_sample(nodes, edges, 20)[0]]
    assert first == second


def test_a_graph_without_edges_still_returns_nodes():
    nodes = [Node(f"n{i}", f"f{i}") for i in range(30)]
    picked, kept = dashboard_app._connected_sample(nodes, [], 10)
    assert len(picked) == 10
    assert kept == []
