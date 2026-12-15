from __future__ import annotations

import hashlib
import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence, Optional

from astra.core.logger import get_logger
from astra.core.paths import astra_home
from astra.ir.models import (
    EdgeType,
    IRContextPack,
    IREdge,
    IRNode,
    NodeType,
)
from astra.storage.backend import StorageBackend
from astra.parser.registry import build_default_parser_registry, ParserRegistry
from astra.runtime.file_manifest import load_stamps, save_stamps
from astra.runtime.graph_reconcile import reconcile_edges, reconcile_nodes
from astra.runtime.models import RepoRecord, RepoStatus
from astra.runtime.reconstruction import reconstruct_parse_results
from astra.runtime.repo_lock import file_lock
from astra.runtime.repo_registry import RepoRegistry
from astra.runtime.scanning import scan_repo_files
from astra.runtime.support import (
    read_text as _read_text,
    repo_key as _key,
    symbol_node_id as _symbol_node_id,
    symbol_node_type as _symbol_node_type,
)
from astra.storage.backend import StorageProvider

logger = get_logger("astra.runtime.orchestrator")


class RuntimeOrchestrator:
    """Manages repository lifecycle: register, index, refresh, query context.

    This is the primary entry point for Phase 2 runtime operations.
    No parser/storage/context internals leak through here.
    """

    def __init__(
        self,
        parser_registry: Optional[ParserRegistry] = None,
        metadata_db_path: Optional[str] = None,
    ) -> None:
        # Built on first use, not here. Loading the tree-sitter grammars is
        # ~0.4s of disk work, and a process that only serves the dashboard shell
        # or an /api/status count never parses a file. The property below keeps
        # the attribute every caller already reads.
        self._parser_registry = parser_registry
        self._registry_lock = threading.Lock()
        self._repos: dict[str, RepoRecord] = {}
        # DuckDB allows one writer per file. Indexing and querying both open the
        # same per-repo database, so a second writer would fail with an opaque
        # "Catalog write-write conflict" and be reported as a failed repo. One
        # lock per repo, shared by writers and readers, prevents that.
        self._repo_locks: dict[str, threading.Lock] = {}
        self._document_frequency: dict[str, tuple] = {}
        # path -> (mtime_ns, size, sha256) per repo. Content hashes catch edits
        # that preserve both timestamps and file size.
        self._file_stamps: dict[str, dict[str, tuple[int, int, str]]] = {}
        self._graph_cache: dict[str, tuple] = {}
        astra_home_dir = str(astra_home())
        self._metadata_db_path = metadata_db_path or os.path.join(astra_home_dir, "runtime.db")

        # Ensure runtime metadata directory exists
        os.makedirs(os.path.dirname(self._metadata_db_path), exist_ok=True)

        try:
            self._registry: RepoRegistry | None = RepoRegistry(self._metadata_db_path)
        except Exception as exc:  # noqa: BLE001 - a corrupt registry must not stop indexing
            logger.warning("repository registry unavailable: %s", exc)
            self._registry = None
        self._restore_registry()

    def _restore_registry(self) -> None:
        """Load durable records so a fresh process does not re-index everything."""
        if self._registry is None:
            return
        for record in self._registry.load():
            if not os.path.isdir(record.root_path):
                continue
            if record.status == RepoStatus.ACTIVE and not os.path.exists(record.db_path):
                record.status = RepoStatus.REGISTERED
            self._repos[record.root_path] = record

    def _persist(self, record: RepoRecord) -> None:
        if self._registry is None:
            return
        try:
            self._registry.upsert(record)
        except Exception as exc:  # noqa: BLE001 - persistence is advisory
            logger.warning("could not persist repository %s: %s", record.name, exc)

    @property
    def parser_registry(self) -> ParserRegistry:
        """The live registry, so a status response reports what is really available."""
        if self._parser_registry is None:
            with self._registry_lock:
                if self._parser_registry is None:
                    self._parser_registry = build_default_parser_registry()
        return self._parser_registry

    def register_repo(
        self,
        root_path: str,
        name: Optional[str] = None,
        backend: str = "duckdb",
    ) -> RepoRecord:
        """Register a repository for indexing."""
        root_path = _key(root_path)
        name = name or Path(root_path).name

        if root_path in self._repos:
            return self._repos[root_path]

        # Deterministic per-repo DB path: stable across processes (hash() is salted).
        digest = hashlib.sha256(root_path.encode("utf-8")).hexdigest()[:16]
        db_path = os.path.join(
            os.path.dirname(self._metadata_db_path),
            f"{name}_{digest}.db",
        )

        record = RepoRecord(
            root_path=root_path,
            name=name,
            status=RepoStatus.REGISTERED,
            storage_backend=backend,
            db_path=db_path,
        )
        self._repos[root_path] = record
        self._file_stamps[root_path] = load_stamps(db_path)
        self._persist(record)
        return record

    def index_repo(
        self,
        root_path: str,
        file_extensions: Optional[Sequence[str]] = None,
    ) -> RepoRecord:
        """Index a registered repository: scan -> parse -> resolve -> graph -> persist.

        Deterministic, idempotent, incremental-safe.
        """
        record = self._get_record(root_path)
        root_path = record.root_path

        # Both locks: the threading.Lock serialises threads in this process,
        # the file lock serialises processes. DuckDB's own lock is per-process,
        # so two servers or a server and a CLI run both need the file.
        with self._lock_for(root_path), file_lock(record.db_path):
            try:
                return self._index_locked(record, file_extensions)
            finally:
                self._persist(record)

    def _index_locked(
        self,
        record: RepoRecord,
        file_extensions: Optional[Sequence[str]],
    ) -> RepoRecord:
        # The graph pipeline is imported here, not at module import: it pulls in
        # the structural model and both enrichers (~60 ms), and the dashboard
        # shell is served without ever indexing anything.
        from astra.graph.enrichment import enrich_graph
        from astra.graph.mutator import GraphMutator
        from astra.graph.vault_enricher import resolve_vault_edges
        from astra.resolver.import_resolver import resolve_imports_into_edges

        root_path = record.root_path
        record.status = RepoStatus.INDEXING
        record.warnings = []
        # The file set is about to change, so the cached term counts and the
        # cached graph are both stale.
        self._document_frequency.pop(record.root_path, None)
        self._graph_cache.pop(record.root_path, None)

        if not Path(root_path).exists():
            record.status = RepoStatus.FAILED
            record.error = f"Repository root does not exist: {root_path}"
            return record

        storage = None
        try:
            # 1. Scan the repository, then work out what actually changed.
            all_files = self._scan_repo_files(root_path, file_extensions)
            previous = self._file_stamps.get(record.root_path)
            if previous is None:
                previous = load_stamps(record.db_path)
            contents, current, changed, unreadable_files = self._read_sources(all_files, previous, record)
            changed_set = set(changed)
            skipped_paths = [path for path in all_files if path in current and path not in changed_set]
            if previous:
                record.warnings.append(f"incremental: {len(changed)} of {len(all_files)} files changed")
            files = changed

            # 2. Parse changed files. Unchanged files retain their graph nodes
            # and are reconstructed from stored metadata for dependency resolve.
            parse_results = self._parse_sources(files, contents, record, unreadable_files)

            # 3. Build graph storage
            storage = StorageProvider(
                backend=record.storage_backend,
                db_path=record.db_path,
            ).create()
            storage.connect()
            mutator = GraphMutator(storage)

            # 4. Normalize file nodes and keep path->id map for edge endpoints.
            nodes_to_upsert, symbol_nodes, path_to_node_id = self._canonical_nodes(parse_results)

            # 5. Resolve imports; resolver works in root-relative space, map
            # back to canonical file: node IDs.
            #
            # The resolver needs every file's dependency list, because an edge
            # is only recomputed when both of its endpoints are parsed. An
            # incremental run has the changed files freshly parsed and the rest
            # already in the graph, so the unchanged ones are read back and
            # handed over as lightweight results — parsing them again is what
            # made incremental indexing pointless, and dropping them is what
            # left stale edges behind last time this was tried.
            resolution_input = list(parse_results)
            if skipped_paths:
                reconstructed = self._reconstruct_for_resolution(storage, skipped_paths)
                resolution_input.extend(reconstructed)
                # A skipped file produces edges too, so its node id has to be
                # resolvable. Without this the edge out of it was dropped by
                # the lookup below and re-adding an import silently did nothing.
                for result in reconstructed:
                    if result.file_node:
                        path_to_node_id[result.file_node.file_path] = result.file_node.id
            _, dep_edges = resolve_imports_into_edges(resolution_input, root=record.root_path)
            edges_to_upsert = [
                IREdge(
                    from_node=path_to_node_id[edge.from_node],
                    to_node=path_to_node_id[edge.to_node],
                    type=edge.type,
                    weight=edge.weight,
                    confidence=edge.confidence,
                    metadata=edge.metadata,
                )
                for edge in dep_edges
                if edge.from_node in path_to_node_id and edge.to_node in path_to_node_id
            ]

            # 5b. Enrichment: pattern + conflict nodes/edges (best-effort).
            # Enrichment describes the whole repository, so it must see the
            # whole repository: feeding it only the files re-parsed this run
            # made every incremental index shrink the analysis to the handful
            # of files that changed, silently deleting repository-level
            # patterns and their edges.
            file_nodes_for_enrichment = [result.file_node for result in resolution_input if result.file_node]
            extra_nodes, extra_edges, enrich_warnings = enrich_graph(file_nodes_for_enrichment)
            record.warnings.extend(enrich_warnings)
            # A full run with nothing changed re-parses nothing, and a failed
            # enrichment produced nothing: in both cases the previous analytic
            # nodes are still the best answer and must not be deleted.
            analytic_preserved = bool(enrich_warnings) or not files
            fresh_file_ids = {n.id for n in nodes_to_upsert}
            retained_file_ids = {f"file:{path}" for path in skipped_paths}
            extra_edges = [
                e
                for e in extra_edges
                if e.from_node
                and e.to_node
                and (not e.to_node.startswith("file:") or e.to_node in fresh_file_ids or e.to_node in retained_file_ids)
            ]
            nodes_to_upsert.extend(extra_nodes)
            edges_to_upsert.extend(extra_edges)

            # 5c. Register symbol nodes and their BELONGS_TO edges to their file.
            nodes_to_upsert.extend(symbol_nodes)
            edges_to_upsert.extend(
                IREdge(
                    from_node=node.id,
                    to_node=node.metadata["file_node_id"],
                    type=EdgeType.BELONGS_TO,
                    weight=0.6,
                    confidence=node.confidence,
                )
                for node in symbol_nodes
            )

            # 5d. Markdown headings are concepts, and their wiki links are the
            # only edges a documentation file has. Both used to be parsed and
            # then dropped: the concepts never became nodes, so a [[link]]
            # pointed at nothing and the README's "wiki-link semantics" was not
            # in the graph at all.
            vault_concepts = [concept for result in parse_results for concept in getattr(result, "vault_concepts", ())]
            concept_nodes = []
            for concept in vault_concepts:
                file_id = path_to_node_id.get(concept.file_path)
                if file_id is None:
                    continue
                concept_nodes.append(
                    IRNode(
                        id=concept.id,
                        type=NodeType.VAULT_CONCEPT,
                        name=concept.name,
                        source="vault",
                        confidence=concept.confidence,
                        metadata={
                            "file_path": concept.file_path,
                            "file_node_id": file_id,
                            "concept_type": concept.concept_type.name,
                            "related_concepts": list(concept.related_concepts),
                            "linked_code_paths": list(concept.linked_code_paths),
                            "strength": concept.strength,
                        },
                    )
                )
            nodes_to_upsert.extend(concept_nodes)
            edges_to_upsert.extend(
                IREdge(
                    from_node=node.id,
                    to_node=node.metadata["file_node_id"],
                    type=EdgeType.BELONGS_TO,
                    weight=0.5,
                    confidence=node.confidence,
                )
                for node in concept_nodes
            )
            edges_to_upsert.extend(resolve_vault_edges(vault_concepts, path_to_node_id))

            # 6. Drop nodes for files removed since the last index, cascades
            # edges, then persist everything in one atomic batch. Only a file
            # that could not be read this run is preserved: a file that was
            # read is fully described by nodes_to_upsert, so anything left over
            # from its previous shape — a symbol at an old line number, an
            # import that was deleted — has to go. Which nodes that covers is
            # `graph_reconcile`'s job, and it is unit-tested without a database.
            existing_ids = storage.get_node_ids()
            reconciliation = reconcile_nodes(
                existing_ids=existing_ids,
                fresh_ids=(n.id for n in nodes_to_upsert),
                unreadable_files=unreadable_files,
                skipped_paths=skipped_paths,
                analytic_preserved=analytic_preserved,
            )
            stale_ids = reconciliation.stale_node_ids

            # 6b. Edges between surviving nodes also go stale: remove an import
            # from a file and the graph kept reporting the dependency forever.
            upserted_keys = {(x.from_node, x.to_node, x.type.name) for x in edges_to_upsert}
            stale_edges = reconcile_edges(
                existing_edges=storage.get_all_edges(),
                upserted_keys=upserted_keys,
                preserved_ids=reconciliation.preserved_ids,
                surviving=reconciliation.surviving,
                unreadable_files=unreadable_files,
                analytic_preserved=analytic_preserved,
            )

            mutator.apply_batch(
                nodes_to_delete=stale_ids,
                nodes_to_upsert=nodes_to_upsert,
                edges_to_upsert=edges_to_upsert,
                edges_to_delete=stale_edges,
            )
            # The ranker caches each file's vocabulary and embedding by path for
            # the life of the process. A re-index that changed files must drop
            # those entries, or a file that just gained the key term keeps
            # scoring with its old text until the process restarts.
            from astra.context.ranking import invalidate_file_caches

            invalidate_file_caches()

            # 7. Update record
            # A file this run could not read or parse keeps no stamp, so the next
            # run tries it again — the failure may have been an editor's lock
            # or an antivirus filter rather than anything about the file.
            for failed in unreadable_files:
                current.pop(failed, None)
            save_stamps(record.db_path, current)
            self._file_stamps[record.root_path] = current
            record.file_count = len(current)
            record.node_count = storage.node_count()
            record.edge_count = storage.edge_count()
            record.last_indexed = datetime.now(timezone.utc).isoformat()
            record.status = RepoStatus.ACTIVE
            record.error = None

        except Exception as exc:
            record.status = RepoStatus.FAILED
            # str(exc) alone lost the traceback, so a DuckDB catalog conflict
            # surfaced as a bare one-liner with no way to trace the cause.
            record.error = f"{type(exc).__name__}: {exc}"
            logger.exception("indexing failed for %s", root_path)
        finally:
            if storage is not None:
                storage.close()

        return record

    def _read_sources(
        self,
        all_files: list[str],
        previous: dict[str, tuple[int, int, str]],
        record: RepoRecord,
    ) -> tuple[dict[str, str], dict[str, tuple[int, int, str]], list[str], list[str]]:
        """Read every file once and keep only the ones whose content changed.

        A file whose mtime, size and content hash are unchanged has the same
        content, so parsing it can only produce the nodes it already has. The
        contents are still read and hashed for all files: that is what catches
        an edit which preserves mtime and size. Only the changed text is kept,
        so a large repository's index is bounded by its changes rather than by
        its total source size.
        """
        contents: dict[str, str] = {}
        current: dict[str, tuple[int, int, str]] = {}
        changed: list[str] = []
        unreadable: list[str] = []
        with ThreadPoolExecutor(max_workers=16) as pool:
            futures = {pool.submit(_read_text, f): f for f in all_files}
            for future in as_completed(futures):
                file_path = futures[future]
                try:
                    content = future.result()
                    info = os.stat(file_path)
                except OSError as exc:
                    unreadable.append(file_path)
                    record.warnings.append(f"unreadable: {file_path} ({exc})")
                    continue
                digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
                stamp = (info.st_mtime_ns, info.st_size, digest)
                current[file_path] = stamp
                if previous.get(file_path) != stamp:
                    changed.append(file_path)
                    contents[file_path] = content
        return contents, current, changed, unreadable

    def _parse_sources(
        self,
        files: list[str],
        contents: dict[str, str],
        record: RepoRecord,
        unreadable: list[str],
    ) -> list:
        """Parse the changed files, recording a per-file warning on failure."""
        parse_results = []
        for file_path in files:
            text = contents.get(file_path)
            if text is None:
                unreadable.append(file_path)
                continue
            try:
                result = self.parser_registry.parse(file_path, text)
            except Exception as exc:
                unreadable.append(file_path)
                record.warnings.append(f"parse failed: {file_path} ({exc})")
                continue
            if result:
                parse_results.append(result)
        return parse_results

    def _canonical_nodes(self, parse_results: list) -> tuple[list[IRNode], list[IRNode], dict[str, str]]:
        """Turn parse results into canonical file and symbol nodes.

        The import list travels with the file node so an incremental run can
        rebuild this file's edges without parsing it again: without it a
        skipped file contributes no dependencies and every edge touching it
        silently disappears.
        """
        nodes_to_upsert = []
        symbol_nodes: list[IRNode] = []
        path_to_node_id = {}
        for result in parse_results:
            if result.file_node:
                file_node = result.file_node
                canonical_node = IRNode(
                    id=file_node.id,
                    type=file_node.type,
                    name=file_node.name,
                    source=file_node.source,
                    confidence=file_node.confidence,
                    metadata={
                        "file_path": file_node.file_path,
                        "language": file_node.language,
                        "line_count": file_node.line_count,
                        "byte_size": file_node.byte_size,
                        "role": file_node.role.name if hasattr(file_node.role, "name") else str(file_node.role),
                        # The import list travels with the file node, so an
                        # incremental run can rebuild this file's edges
                        # without parsing it. Without it a skipped file
                        # contributes no dependencies and every edge
                        # touching it silently disappears.
                        "dependencies": [
                            {
                                "target_module": dep.target_module,
                                "kind": dep.kind,
                                "line": dep.line,
                                "level": dep.level,
                            }
                            for dep in result.dependencies
                        ],
                    },
                )
                nodes_to_upsert.append(canonical_node)
                path_to_node_id[file_node.file_path] = file_node.id

                # 4b. Promote parsed symbols (functions/classes) to real graph
                # nodes. Without this the graph is files-only and every context
                # pack can only ever name files, never point at a function.
                for symbol in result.symbols:
                    symbol_nodes.append(
                        IRNode(
                            id=_symbol_node_id(file_node.id, symbol),
                            type=_symbol_node_type(symbol),
                            name=symbol.name,
                            source=f"symbol:{file_node.language or 'unknown'}",
                            confidence=file_node.confidence,
                            metadata={
                                "file_path": file_node.file_path,
                                "file_node_id": file_node.id,
                                "kind": symbol.kind.name,
                                "line_start": symbol.line_start,
                                "line_end": symbol.line_end,
                                "language": file_node.language,
                            },
                        )
                    )

        return nodes_to_upsert, symbol_nodes, path_to_node_id

    def _lock_for(self, root_path: str) -> threading.Lock:
        lock = self._repo_locks.get(root_path)
        if lock is None:
            # Setdefault makes creation atomic without holding a second lock on
            # the dict itself, which the callers of this method already hold.
            lock = self._repo_locks.setdefault(root_path, threading.Lock())
        return lock

    def refresh_repo(self, root_path: str) -> RepoRecord:
        """Full re-index of a registered repository. Idempotent."""
        return self.index_repo(root_path)

    def query_context(
        self,
        root_path: str,
        seed_node_ids: Sequence[str],
        query_intent: str = "",
        max_tokens: int | None = None,
        model: str | None = None,
    ) -> IRContextPack:
        """Generate a context pack from a registered repo's graph.

        With no explicit seeds, the task-aware pipeline (task analysis ->
        strategy -> ranking -> token budget) selects seeds from the query.
        """
        record = self._get_record(root_path)

        # A query that arrives while the first index is still queued behind the
        # lock used to raise "Repository not active (status=registered)": the
        # lock serialises the two, but nothing told the query the index was
        # coming. Indexing here is idempotent, so the wait is the fix.
        if record.status in (RepoStatus.REGISTERED, RepoStatus.UNKNOWN):
            self.index_repo(root_path)

        with self._lock_for(root_path), file_lock(record.db_path):
            # Re-read the status now that the writer has released: a query that
            # arrived mid-index used to fail outright instead of reading the
            # graph the index just wrote.
            if record.status != RepoStatus.ACTIVE:
                raise RuntimeError(f"Repository not active: {root_path} (status={record.status.value})")
            storage = StorageProvider(
                backend=record.storage_backend,
                db_path=record.db_path,
            ).create()
            storage.connect()

            try:
                if seed_node_ids:
                    from astra.context.seed_engine import SeededContextEngine

                    engine = SeededContextEngine(storage, repo_root=record.root_path, model=model)
                    return engine.generate_context_pack(
                        query_intent=query_intent,
                        seed_nodes=list(seed_node_ids),
                        max_tokens=max_tokens,
                    )

                return self._build_task_context_pack(record, storage, query_intent, max_tokens, model)
            finally:
                storage.close()

    def _build_task_context_pack(
        self,
        record: RepoRecord,
        storage: StorageBackend,
        query_intent: str,
        max_tokens: int | None,
        model: str | None = None,
    ) -> IRContextPack:
        from astra.runtime.context_builder import build_task_context_pack

        return build_task_context_pack(
            record,
            storage,
            query_intent,
            max_tokens,
            graph_cache=self._graph_cache,
            frequency_cache=self._document_frequency,
            model=model,
        )

    def adopt_snapshot(
        self,
        root_path: str,
        node_count: int,
        edge_count: int,
        file_count: int,
    ) -> RepoRecord:
        """Mark a repository active from a graph imported ahead of the request.

        `astra.runtime.snapshot` has already put the database and its manifest
        where this record expects them; all that is left is to describe them the
        way `index_repo` would, so the first data request reads a graph instead
        of building one. The manifest is loaded rather than scanned, which is
        what keeps a later refresh incremental.
        """
        record = self._get_record(root_path)
        with self._lock_for(record.root_path):
            # Whatever a previous run cached describes a different file set.
            self._document_frequency.pop(record.root_path, None)
            self._graph_cache.pop(record.root_path, None)
            self._file_stamps[record.root_path] = load_stamps(record.db_path)
            record.file_count = file_count
            record.node_count = node_count
            record.edge_count = edge_count
            record.last_indexed = datetime.now(timezone.utc).isoformat()
            record.status = RepoStatus.ACTIVE
            record.error = None
            self._persist(record)
        return record

    def get_repo(self, root_path: str) -> Optional[RepoRecord]:
        return self._repos.get(_key(root_path))

    def remove_repo(self, root_path: str) -> bool:
        """Unregister a repo. Returns False if it was never registered."""
        key = _key(root_path)
        record = self._repos.pop(key, None)
        self._file_stamps.pop(key, None)
        self._graph_cache.pop(key, None)
        self._document_frequency.pop(key, None)
        if self._registry is not None:
            try:
                self._registry.delete(key)
            except Exception as exc:  # noqa: BLE001 - removal from memory already happened
                logger.warning("could not remove %s from the registry: %s", key, exc)
        return record is not None

    def list_repos(self) -> Sequence[RepoRecord]:
        return list(self._repos.values())

    def _reconstruct_for_resolution(
        self,
        storage,
        paths: Sequence[str],
    ) -> list:
        """Rebuild lightweight parse results for files this run did not parse.

        The work lives in `astra.runtime.reconstruction`; the method stays so
        the orchestrator's surface does not change and subclasses can still
        override it.
        """
        return reconstruct_parse_results(storage, paths)

    def _scan_repo_files(
        self,
        root_path: str,
        file_extensions: Optional[Sequence[str]] = None,
    ) -> list[str]:
        """Enumerate indexable paths through the shared scanner pipeline.

        Runtime indexing and standalone repository scans share the same ignore
        engine and filesystem walker, so .astraignore and the supported root
        .gitignore patterns apply to both.
        """
        return scan_repo_files(root_path, file_extensions)

    def _get_record(self, root_path: str) -> RepoRecord:
        record = self._repos.get(_key(root_path))
        if record is None:
            raise ValueError(f"Repository not registered: {root_path}")
        return record

    def _get_active_record(self, root_path: str) -> RepoRecord:
        record = self._repos.get(_key(root_path))
        if record is None:
            raise ValueError(f"Repository not registered: {root_path}")
        if record.status != RepoStatus.ACTIVE:
            raise RuntimeError(f"Repository not active: {root_path} (status={record.status.value})")
        return record
