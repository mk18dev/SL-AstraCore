"""Storage methods that the happy-path parity tests never reach.

The batch/transaction parity tests prove both backends store the same data.
These cover the smaller surface around them: an unconnected pool must refuse,
the edge filters must actually filter, and an explicit commit/rollback must
close the transaction exactly once.
"""

from __future__ import annotations

import pytest

from astra.ir.models import EdgeType, IREdge, IRNode, NodeType
from astra.storage import StorageProvider


def _node(node_id, name="mod"):
    return IRNode(id=node_id, type=NodeType.FILE, name=name, source="parser")


@pytest.fixture(params=["sqlite", "duckdb"])
def backend_name(request):
    return request.param


@pytest.fixture
def storage(backend_name, tmp_path):
    provider = StorageProvider(backend=backend_name, db_path=str(tmp_path / f"graph.{backend_name}"))
    backend = provider.create()
    backend.connect()
    yield backend
    backend.close()


def test_an_unconnected_backend_refuses_to_hand_out_a_connection(backend_name, tmp_path):
    provider = StorageProvider(backend=backend_name, db_path=str(tmp_path / f"graph.{backend_name}"))
    backend = provider.create()
    with pytest.raises(RuntimeError, match="not connected"):
        _ = backend.conn


def test_edge_filters_narrow_by_each_column(storage):
    storage.add_nodes([_node("a"), _node("b"), _node("c")])
    storage.add_edges(
        [
            IREdge(from_node="a", to_node="b", type=EdgeType.IMPORTS),
            IREdge(from_node="a", to_node="c", type=EdgeType.REFERENCES),
            IREdge(from_node="b", to_node="c", type=EdgeType.IMPORTS),
        ]
    )

    assert len(storage.get_edges(from_node="a")) == 2
    assert len(storage.get_edges(to_node="c")) == 2
    imports = storage.get_edges(edge_type=EdgeType.IMPORTS)
    assert {(e.from_node, e.to_node) for e in imports} == {("a", "b"), ("b", "c")}
    assert storage.get_edges(from_node="a", edge_type=EdgeType.IMPORTS)[0].to_node == "b"


def test_nodes_can_be_fetched_by_source(storage):
    storage.add_node(IRNode(id="p", type=NodeType.FILE, name="p", source="parser"))
    storage.add_node(IRNode(id="v", type=NodeType.FILE, name="v", source="vault"))
    assert [n.id for n in storage.get_nodes_by_source("vault")] == ["v"]


def test_an_explicit_commit_closes_the_transaction_once(storage):
    with storage.transaction() as transaction:
        storage.add_node(_node("x"))
        transaction.commit()
    assert storage.node_count() == 1


def test_an_explicit_rollback_discards_the_work(storage):
    transaction = storage.transaction()
    transaction.__enter__()
    storage.add_node(_node("y"))
    transaction.rollback()
    transaction.__exit__(None, None, None)
    assert storage.node_count() == 0


def test_a_double_rollback_is_harmless(storage):
    transaction = storage.transaction()
    transaction.__enter__()
    transaction.rollback()
    transaction.commit()  # already finished; must not raise
    transaction.__exit__(None, None, None)
    assert storage.node_count() == 0
