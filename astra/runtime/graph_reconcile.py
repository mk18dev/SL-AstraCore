"""Which nodes and edges a re-index must delete, decided without a database.

Indexing writes a full replacement rather than a merge, so "what is no longer
true" has to be derived explicitly. That derivation is where this project's
worst bugs lived, and all of them were the same mistake in different clothes: a
file the run did not look at was treated as a file that no longer exists.

* An incremental run deleted the whole repository, because the skipped files had
  no fresh nodes and the write replaced everything.
* A symbol at an old line number survived, because only its file was tracked.
* An import that was deleted from a file stayed in the graph forever, because
  every edge touching a skipped file was exempted from staleness.
* A failed enrichment erased analytic nodes that still described the tree.
* Re-adding an import silently did nothing, because a reconstructed file's node
  id was not resolvable when its edges were built.

The functions here are pure: ids and edges in, ids and edges out. The three
kinds of file are kept distinct, because they mean three different things:

``fresh``
    Read and parsed by this run. Fully described by what is being written.
``skipped``
    Read but unchanged, so its nodes are already correct and its dependency list
    is on record. Its edges *are* rebuilt, and an edge it no longer claims is
    stale.
``unreadable``
    This run has no view of it at all. Nothing it owns is called stale, because
    it was never looked at; the next run tries it again.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

from astra.ir.models import EdgeType

#: File-level node ids are ``file:<root-relative path>``.
FILE_PREFIX = "file:"
#: Markdown concepts are named by file and heading, not by a file id.
VAULT_PREFIX = "vault:"
#: Nodes that describe the repository rather than one file.
ANALYTIC_PREFIXES = ("pattern:", "conflict:")


@dataclass(frozen=True)
class Reconciliation:
    """What survives a re-index, and what must go."""

    stale_node_ids: list[str]
    preserved_ids: frozenset[str]
    surviving: frozenset[str]


def reconcile_nodes(
    existing_ids: Iterable[str],
    fresh_ids: Iterable[str],
    unreadable_files: Sequence[str],
    skipped_paths: Sequence[str],
    analytic_preserved: bool,
) -> Reconciliation:
    """Decide which existing nodes a re-index deletes.

    ``analytic_preserved`` is true when this run could not rebuild the
    repository-level analysis (enrichment failed, or nothing was re-parsed), so
    the previous pattern/conflict nodes are still the best answer.
    """
    existing = set(existing_ids)
    fresh = set(fresh_ids)

    preserved_file_ids = {f"{FILE_PREFIX}{path}" for path in (*unreadable_files, *skipped_paths)}
    preserved: set[str] = {nid for nid in existing if nid in preserved_file_ids}
    if preserved_file_ids:
        # Symbols are named `file:<path>::<symbol>`, so a surviving file keeps them.
        symbol_prefixes = tuple(f"{fid}::" for fid in preserved_file_ids)
        preserved |= {nid for nid in existing if nid.startswith(symbol_prefixes)}
        # Concepts are named `vault:<path>:<heading>`: a different prefix rule,
        # and without it a skipped markdown file lost every concept it had.
        vault_prefixes = tuple(f"{VAULT_PREFIX}{path}:" for path in (*unreadable_files, *skipped_paths))
        preserved |= {nid for nid in existing if nid.startswith(vault_prefixes)}

    if analytic_preserved:
        preserved |= {nid for nid in existing if any(nid.startswith(p) for p in ANALYTIC_PREFIXES)}

    stale = sorted(existing - fresh - preserved)
    return Reconciliation(
        stale_node_ids=stale,
        preserved_ids=frozenset(preserved),
        surviving=frozenset(fresh | preserved),
    )


def reconcile_edges(
    existing_edges: Iterable,
    upserted_keys: Iterable[tuple[str, str, str]],
    preserved_ids: Iterable[str],
    surviving: Iterable[str],
    unreadable_files: Sequence[str],
    analytic_preserved: bool,
) -> list[tuple[str, str, EdgeType]]:
    """Decide which existing edges a re-index deletes, as ``(from, to, type)``.

    Node deletion already cascades, so this only covers edges whose endpoints
    both survive: an edge that was not re-asserted is stale unless nothing this
    run did could have re-asserted it.
    """
    upserted = set(upserted_keys)
    preserved = set(preserved_ids)
    alive = set(surviving)

    unreadable_file_ids = {f"{FILE_PREFIX}{path}" for path in unreadable_files}
    unreadable_prefixes = tuple(f"{fid}::" for fid in unreadable_file_ids)

    # startswith(()) is always True, so the empty case must short-circuit.
    def touches_unreadable(node_id: str) -> bool:
        if node_id in unreadable_file_ids:
            return True
        return bool(unreadable_prefixes) and node_id.startswith(unreadable_prefixes)

    def between_untouched(edge) -> bool:
        return edge.from_node in preserved and edge.to_node in preserved

    def is_analytic(edge) -> bool:
        return any(node_id.startswith(ANALYTIC_PREFIXES) for node_id in (edge.from_node, edge.to_node))

    return sorted(
        (edge.from_node, edge.to_node, edge.type)
        for edge in existing_edges
        if (edge.from_node, edge.to_node, edge.type.name) not in upserted
        and edge.from_node in alive
        and edge.to_node in alive
        and not touches_unreadable(edge.from_node)
        and not touches_unreadable(edge.to_node)
        and not between_untouched(edge)
        and not (analytic_preserved and is_analytic(edge))
    )
