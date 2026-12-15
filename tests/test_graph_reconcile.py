"""The deletion half of incremental indexing, measured without a database.

Every bug this module encodes was found by running a re-index against a real
repository, so each test here stands for one of those and fails if the rule is
softened again. The distinctions that matter:

* A skipped file was read and unchanged, so its nodes stay and its edges are
  rebuilt: an import it no longer declares is stale.
* An unreadable file was not looked at, so nothing it owns is called stale.
* Analytic nodes describe the repository, so they survive a run that could not
  rebuild them and are replaced by a run that could.
"""

from astra.ir.models import EdgeType, IREdge
from astra.runtime.graph_reconcile import reconcile_edges, reconcile_nodes


def edge(src: str, dst: str, kind: EdgeType = EdgeType.IMPORTS) -> IREdge:
    return IREdge(from_node=src, to_node=dst, type=kind)


# ** nodes ***************************************************************


def test_a_file_that_is_gone_takes_its_symbols_with_it():
    result = reconcile_nodes(
        existing_ids=["file:a.py", "file:a.py::run", "vault:a.py:Intro", "file:b.py"],
        fresh_ids=["file:b.py"],
        unreadable_files=[],
        skipped_paths=[],
        analytic_preserved=False,
    )
    assert result.stale_node_ids == ["file:a.py", "file:a.py::run", "vault:a.py:Intro"]
    assert result.surviving == {"file:b.py"}


def test_a_skipped_file_keeps_its_symbols_and_its_concepts():
    """The first incremental run used to erase every skipped file's contents."""
    existing = ["file:a.py", "file:a.py::run", "vault:doc.md:Intro", "file:b.py"]
    result = reconcile_nodes(
        existing_ids=existing,
        fresh_ids=["file:b.py"],
        unreadable_files=[],
        skipped_paths=["a.py", "doc.md"],
        analytic_preserved=False,
    )
    assert result.stale_node_ids == []
    assert result.preserved_ids == {"file:a.py", "file:a.py::run", "vault:doc.md:Intro"}


def test_an_unreadable_file_is_never_called_stale():
    """A locked or filtered file has no fresh view, not a deleted one."""
    result = reconcile_nodes(
        existing_ids=["file:locked.py", "file:locked.py::parse", "file:gone.py"],
        fresh_ids=[],
        unreadable_files=["locked.py"],
        skipped_paths=[],
        analytic_preserved=False,
    )
    assert result.stale_node_ids == ["file:gone.py"]


def test_a_failed_enrichment_keeps_the_analysis_it_could_not_rebuild():
    existing = ["pattern:god-class", "conflict:a.py:b.py", "file:a.py"]
    kept = reconcile_nodes(
        existing_ids=existing,
        fresh_ids=["file:a.py"],
        unreadable_files=[],
        skipped_paths=[],
        analytic_preserved=True,
    )
    assert kept.stale_node_ids == []

    dropped = reconcile_nodes(
        existing_ids=existing,
        fresh_ids=["file:a.py"],
        unreadable_files=[],
        skipped_paths=[],
        analytic_preserved=False,
    )
    assert dropped.stale_node_ids == ["conflict:a.py:b.py", "pattern:god-class"]


def test_a_node_id_is_not_mistaken_for_a_prefix():
    """`file:a.py` must not preserve `file:a.py2` by string prefix."""
    result = reconcile_nodes(
        existing_ids=["file:a.py2"],
        fresh_ids=[],
        unreadable_files=[],
        skipped_paths=["a.py"],
        analytic_preserved=False,
    )
    assert result.stale_node_ids == ["file:a.py2"]


# ** edges ***************************************************************


def test_a_deleted_import_in_a_skipped_file_is_stale():
    """Exempting skipped files kept every deleted import in the graph forever."""
    result = reconcile_nodes(
        existing_ids=["file:a.py", "file:b.py"],
        fresh_ids=["file:b.py"],
        unreadable_files=[],
        skipped_paths=["a.py"],
        analytic_preserved=False,
    )
    stale = reconcile_edges(
        existing_edges=[edge("file:a.py", "file:b.py")],
        upserted_keys=[],
        preserved_ids=result.preserved_ids,
        surviving=result.surviving,
        unreadable_files=[],
        analytic_preserved=False,
    )
    assert stale == [("file:a.py", "file:b.py", EdgeType.IMPORTS)]


def test_an_edge_that_was_re_asserted_is_kept():
    stale = reconcile_edges(
        existing_edges=[edge("file:a.py", "file:b.py")],
        upserted_keys=[("file:a.py", "file:b.py", "IMPORTS")],
        preserved_ids=[],
        surviving=["file:a.py", "file:b.py"],
        unreadable_files=[],
        analytic_preserved=False,
    )
    assert stale == []


def test_an_edge_touching_an_unreadable_file_is_kept():
    stale = reconcile_edges(
        existing_edges=[edge("file:locked.py", "file:b.py")],
        upserted_keys=[],
        preserved_ids=[],
        surviving=["file:locked.py", "file:b.py"],
        unreadable_files=["locked.py"],
        analytic_preserved=False,
    )
    assert stale == []


def test_an_edge_between_two_skipped_files_is_kept():
    """A skipped file has no fresh BELONGS_TO to re-assert: deleting strands the node."""
    stale = reconcile_edges(
        existing_edges=[edge("file:a.py::run", "file:a.py", EdgeType.BELONGS_TO)],
        upserted_keys=[],
        preserved_ids=["file:a.py", "file:a.py::run"],
        surviving=["file:a.py", "file:a.py::run", "file:b.py"],
        unreadable_files=[],
        analytic_preserved=False,
    )
    assert stale == []


def test_an_edge_to_a_node_that_does_not_survive_is_left_to_the_cascade():
    stale = reconcile_edges(
        existing_edges=[edge("file:a.py", "file:gone.py")],
        upserted_keys=[],
        preserved_ids=[],
        surviving=["file:a.py"],
        unreadable_files=[],
        analytic_preserved=False,
    )
    assert stale == []


def test_an_analytic_edge_survives_exactly_when_the_analysis_does():
    existing = [edge("file:a.py", "pattern:god-class", EdgeType.REFERENCES)]
    args = {
        "existing_edges": existing,
        "upserted_keys": [],
        "preserved_ids": [],
        "surviving": ["file:a.py", "pattern:god-class"],
        "unreadable_files": [],
    }
    assert reconcile_edges(**args, analytic_preserved=True) == []
    assert reconcile_edges(**args, analytic_preserved=False) == [
        ("file:a.py", "pattern:god-class", EdgeType.REFERENCES)
    ]


def test_stale_edges_are_ordered_so_the_delete_batch_is_stable():
    existing = [
        edge("file:c.py", "file:a.py"),
        edge("file:a.py", "file:c.py"),
        edge("file:a.py", "file:b.py"),
    ]
    stale = reconcile_edges(
        existing_edges=existing,
        upserted_keys=[],
        preserved_ids=[],
        surviving=["file:a.py", "file:b.py", "file:c.py"],
        unreadable_files=[],
        analytic_preserved=False,
    )
    assert stale == [
        ("file:a.py", "file:b.py", EdgeType.IMPORTS),
        ("file:a.py", "file:c.py", EdgeType.IMPORTS),
        ("file:c.py", "file:a.py", EdgeType.IMPORTS),
    ]
