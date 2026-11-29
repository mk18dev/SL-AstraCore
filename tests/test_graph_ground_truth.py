"""Ground truth for the graph, one small corpus per language.

The other parser tests check that an adapter does not crash and that a symbol
shows up somewhere. This file fixes the *shape* of the graph for each language:
which symbols exist at which lines, which import strings were recorded, which of
them resolved to a file, and that every symbol belongs to exactly the file that
declares it.

The corpora live on disk (not inline strings) so the line numbers in the
expectations can be read straight off the source. Two rules keep this honest:

* Expectations describe what the pipeline claims to deliver, not what would be
  nice. A language whose import cannot be resolved by a rule we implement
  expects *no* edge - never a plausible-looking one.
* The edge set is compared for equality, so a fabricated edge fails just as
  loudly as a missing one.
"""

from __future__ import annotations

import textwrap
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from astra.ir.models import EdgeType, NodeType
from astra.runtime.orchestrator import RuntimeOrchestrator
from astra.storage.backend import StorageProvider


@dataclass
class Corpus:
    """Files plus what the graph must contain after indexing them."""

    files: dict[str, str]
    # file -> [(kind, name, line_start)]
    symbols: dict[str, list[tuple[str, str, int]]] = field(default_factory=dict)
    # file -> [(target_module, kind, line)]
    dependencies: dict[str, list[tuple[str, str, int]]] = field(default_factory=dict)
    # (source file, target file) pairs that must become IMPORTS edges
    imports: set[tuple[str, str]] = field(default_factory=set)
    # concept name -> (related concept names, linked code paths)
    concepts: dict[str, tuple[list[str], list[str]]] = field(default_factory=dict)
    # (from concept, to concept or file, edge type name)
    concept_edges: set[tuple[str, str, str]] = field(default_factory=set)


CORPORA: dict[str, Corpus] = {
    "python": Corpus(
        files={
            "pkg/__init__.py": '"""Sample package."""\n',
            "pkg/charge.py": (
                "def charge_card(amount):\n"
                "    return amount\n"
            ),
            "app.py": (
                "from pkg.charge import charge_card\n"
                "\n"
                "def run():\n"
                "    return charge_card(1)\n"
            ),
        },
        symbols={
            "app.py": [("FUNCTION", "run", 3)],
            "pkg/charge.py": [("FUNCTION", "charge_card", 1)],
        },
        dependencies={"app.py": [("pkg.charge", "import", 1)]},
        imports={("app.py", "pkg/charge.py")},
    ),
    "javascript": Corpus(
        files={
            "billing/charge.js": (
                "export function chargeCard(amount) {\n"
                "  return amount;\n"
                "}\n"
            ),
            "app.js": (
                "import { chargeCard } from './billing/charge';\n"
                "\n"
                "function run() {\n"
                "  return chargeCard(1);\n"
                "}\n"
            ),
        },
        symbols={
            "app.js": [("FUNCTION", "run", 3)],
            "billing/charge.js": [("FUNCTION", "chargeCard", 1)],
        },
        dependencies={"app.js": [("./billing/charge", "import", 1)]},
        imports={("app.js", "billing/charge.js")},
    ),
    "typescript": Corpus(
        files={
            "src/billing.ts": (
                "export class Billing {\n"
                "  charge(): number {\n"
                "    return 1;\n"
                "  }\n"
                "}\n"
                "\n"
                "export function charge(): number {\n"
                "  return 1;\n"
                "}\n"
            ),
            "src/app.ts": (
                "import { Billing } from './billing';\n"
                "\n"
                "function run(): number {\n"
                "  return new Billing().charge();\n"
                "}\n"
            ),
        },
        symbols={
            "src/app.ts": [("FUNCTION", "run", 3)],
            "src/billing.ts": [
                ("CLASS", "Billing", 1),
                ("FUNCTION", "charge", 2),
                ("FUNCTION", "charge", 7),
            ],
        },
        dependencies={"src/app.ts": [("./billing", "import", 1)]},
        imports={("src/app.ts", "src/billing.ts")},
    ),
    "go": Corpus(
        files={
            "billing/charge.go": (
                "package billing\n"
                "\n"
                "func Charge(amount int) int {\n"
                "\treturn amount\n"
                "}\n"
            ),
            "main.go": (
                "package main\n"
                "\n"
                "import (\n"
                '\t"example.com/shop/billing"\n'
                ")\n"
                "\n"
                "func main() {\n"
                "\t_ = billing.Charge(1)\n"
                "}\n"
            ),
        },
        symbols={
            "billing/charge.go": [("FUNCTION", "Charge", 3)],
            "main.go": [("FUNCTION", "main", 7)],
        },
        dependencies={"main.go": [("example.com/shop/billing", "import", 4)]},
        imports={("main.go", "billing/charge.go")},
    ),
    "rust": Corpus(
        files={
            "src/billing.rs": (
                "pub fn charge(amount: i64) -> i64 {\n"
                "    amount\n"
                "}\n"
            ),
            "src/main.rs": (
                "use crate::billing;\n"
                "\n"
                "fn main() {\n"
                "    let _ = billing::charge(1);\n"
                "}\n"
            ),
        },
        symbols={
            "src/billing.rs": [("FUNCTION", "charge", 1)],
            "src/main.rs": [("FUNCTION", "main", 3)],
        },
        dependencies={"src/main.rs": [("crate::billing", "import", 1)]},
        imports={("src/main.rs", "src/billing.rs")},
    ),
    "java": Corpus(
        files={
            "com/shop/billing/Charge.java": (
                "package com.shop.billing;\n"
                "\n"
                "public class Charge {\n"
                "    public int amount() {\n"
                "        return 1;\n"
                "    }\n"
                "}\n"
            ),
            "com/shop/app/Main.java": (
                "package com.shop.app;\n"
                "\n"
                "import com.shop.billing.Charge;\n"
                "\n"
                "public class Main {\n"
                "    public static void main(String[] args) {\n"
                "        new Charge();\n"
                "    }\n"
                "}\n"
            ),
        },
        symbols={
            "com/shop/billing/Charge.java": [
                ("CLASS", "Charge", 3),
                ("FUNCTION", "amount", 4),
            ],
            "com/shop/app/Main.java": [
                ("CLASS", "Main", 5),
                ("FUNCTION", "main", 6),
            ],
        },
        dependencies={
            "com/shop/app/Main.java": [("com.shop.billing.Charge", "import", 3)]
        },
        imports={("com/shop/app/Main.java", "com/shop/billing/Charge.java")},
    ),
    "csharp": Corpus(
        files={
            "Shop/Billing/Charge.cs": (
                "namespace Shop.Billing;\n"
                "\n"
                "public class Charge {\n"
                "    public int Amount() {\n"
                "        return 1;\n"
                "    }\n"
                "}\n"
            ),
            "Shop/App/Main.cs": (
                "using Shop.Billing;\n"
                "\n"
                "public class Main {\n"
                "    public static void Main() {\n"
                "    }\n"
                "}\n"
            ),
        },
        symbols={
            "Shop/Billing/Charge.cs": [
                ("CLASS", "Charge", 3),
                ("FUNCTION", "Amount", 4),
            ],
            "Shop/App/Main.cs": [
                ("CLASS", "Main", 3),
                ("FUNCTION", "Main", 4),
            ],
        },
        dependencies={"Shop/App/Main.cs": [("Shop.Billing", "import", 1)]},
        imports={("Shop/App/Main.cs", "Shop/Billing/Charge.cs")},
    ),
    "c": Corpus(
        files={
            "src/billing.h": "int charge(int amount);\n",
            "src/charge.c": (
                '#include "billing.h"\n'
                "\n"
                "int charge(int amount) {\n"
                "    return amount;\n"
                "}\n"
            ),
        },
        symbols={"src/charge.c": [("FUNCTION", "charge", 3)]},
        dependencies={"src/charge.c": [("billing.h", "import", 1)]},
        imports={("src/charge.c", "src/billing.h")},
    ),
    "cpp": Corpus(
        files={
            "src/billing.hpp": (
                "class Billing {\n"
                "public:\n"
                "    int charge(int amount);\n"
                "};\n"
            ),
            "src/main.cpp": (
                '#include "billing.hpp"\n'
                "\n"
                "int main() {\n"
                "    return 0;\n"
                "}\n"
            ),
        },
        symbols={
            "src/billing.hpp": [("CLASS", "Billing", 1)],
            "src/main.cpp": [("FUNCTION", "main", 3)],
        },
        dependencies={"src/main.cpp": [("billing.hpp", "import", 1)]},
        imports={("src/main.cpp", "src/billing.hpp")},
    ),
    "ruby": Corpus(
        files={
            "lib/billing.rb": (
                "def charge(amount)\n"
                "  amount\n"
                "end\n"
            ),
            "app.rb": (
                "require_relative 'lib/billing'\n"
                "\n"
                "charge(1)\n"
            ),
        },
        symbols={"lib/billing.rb": [("FUNCTION", "charge", 1)]},
        dependencies={"app.rb": [("lib/billing", "import", 1)]},
        imports={("app.rb", "lib/billing.rb")},
    ),
    "php": Corpus(
        files={
            "Shop/Billing/Charge.php": (
                "<?php\n"
                "namespace Shop\\Billing;\n"
                "\n"
                "class Charge {\n"
                "    public function amount() {\n"
                "        return 1;\n"
                "    }\n"
                "}\n"
            ),
            "app.php": (
                "<?php\n"
                "use Shop\\Billing\\Charge;\n"
                "\n"
                "$charge = new Charge();\n"
            ),
        },
        symbols={
            "Shop/Billing/Charge.php": [
                ("CLASS", "Charge", 4),
                ("FUNCTION", "amount", 5),
            ],
        },
        dependencies={"app.php": [("Shop\\Billing\\Charge", "import", 2)]},
        imports={("app.php", "Shop/Billing/Charge.php")},
    ),
    "markdown": Corpus(
        files={
            "app.py": "def charge():\n    return 1\n",
            "docs/architecture.md": (
                "# Billing\n"
                "\n"
                "See [[Charging]] and [[app.py]].\n"
                "\n"
                "## Charging\n"
                "\n"
                "Charges are authorised. See [[Billing]].\n"
            ),
        },
        symbols={"app.py": [("FUNCTION", "charge", 1)]},
        concepts={
            "Billing": (["Charging"], ["app.py"]),
            "Charging": (["Billing"], []),
        },
        concept_edges={
            ("Billing", "Charging", "LINKS_TO"),
            ("Billing", "app.py", "REFERENCES"),
            ("Charging", "Billing", "LINKS_TO"),
        },
    ),
}


@dataclass
class Graph:
    file_paths: set[str]
    symbols: dict[str, set[tuple[str, str, int]]]
    dependencies: dict[str, list[tuple[str, str, int]]]
    imports: set[tuple[str, str]]
    belongs_to: dict[str, set[str]]
    concepts: dict[str, tuple[list[str], list[str]]]
    concept_edges: set[tuple[str, str, str]]
    node_count: int
    edge_count: int


def _rel(root: Path, path: str) -> str:
    try:
        return Path(path).resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return Path(path).as_posix()


@pytest.fixture(scope="module", params=sorted(CORPORA))
def built(request, tmp_path_factory):
    language = request.param
    corpus = CORPORA[language]
    root = tmp_path_factory.mktemp(f"ground-truth-{language}")
    for rel_path, body in corpus.files.items():
        target = root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(textwrap.dedent(body), encoding="utf-8")

    home = tmp_path_factory.mktemp(f"ground-truth-home-{language}")
    orchestrator = RuntimeOrchestrator(metadata_db_path=str(home / "runtime.db"))
    orchestrator.register_repo(str(root))
    record = orchestrator.index_repo(str(root))
    assert record.file_count == len(corpus.files), (
        f"{language}: indexed {record.file_count} of {len(corpus.files)} files; "
        f"warnings={record.warnings}"
    )

    storage = StorageProvider(
        backend=record.storage_backend, db_path=record.db_path
    ).create()
    storage.connect()
    try:
        nodes = storage.get_all_nodes()
        edges = storage.get_all_edges()
    finally:
        storage.close()

    id_to_rel = {}
    file_paths: set[str] = set()
    for node in nodes:
        if node.type != NodeType.FILE:
            continue
        raw = (node.metadata or {}).get("file_path") or node.id.removeprefix("file:")
        rel = _rel(root, raw)
        id_to_rel[node.id] = rel
        file_paths.add(rel)

    symbols: dict[str, set[tuple[str, str, int]]] = {}
    dependencies: dict[str, list[tuple[str, str, int]]] = {}
    for node in nodes:
        metadata = node.metadata or {}
        if node.type == NodeType.FILE:
            dependencies[_rel(root, metadata.get("file_path", ""))] = [
                (
                    entry.get("target_module", ""),
                    entry.get("kind", ""),
                    int(entry.get("line", 0) or 0),
                )
                for entry in metadata.get("dependencies") or []
            ]
        elif node.type in {
            NodeType.FUNCTION,
            NodeType.CLASS,
            NodeType.METHOD,
            NodeType.VARIABLE,
            NodeType.CONSTANT,
        }:
            rel = _rel(root, metadata.get("file_path", ""))
            symbols.setdefault(rel, set()).add(
                (
                    node.type.name,
                    node.name,
                    int(metadata.get("line_start", 0) or 0),
                )
            )

    imports: set[tuple[str, str]] = set()
    belongs_to: dict[str, set[str]] = {}
    for edge in edges:
        if edge.type == EdgeType.IMPORTS:
            source = id_to_rel.get(edge.from_node)
            target = id_to_rel.get(edge.to_node)
            if source and target:
                imports.add((source, target))
        elif edge.type == EdgeType.BELONGS_TO:
            owner = id_to_rel.get(edge.to_node)
            if owner:
                belongs_to.setdefault(edge.from_node, set()).add(owner)

    concepts: dict[str, tuple[list[str], list[str]]] = {}
    id_to_concept: dict[str, str] = {}
    for node in nodes:
        if node.type != NodeType.VAULT_CONCEPT:
            continue
        metadata = node.metadata or {}
        concepts[node.name] = (
            list(metadata.get("related_concepts") or []),
            list(metadata.get("linked_code_paths") or []),
        )
        id_to_concept[node.id] = node.name

    concept_edges: set[tuple[str, str, str]] = set()
    for edge in edges:
        if edge.type == EdgeType.BELONGS_TO:
            # Containment is asserted separately; here we care about the links
            # a concept makes to other concepts and to code.
            continue
        source = id_to_concept.get(edge.from_node)
        if source is None:
            continue
        target = id_to_concept.get(edge.to_node) or id_to_rel.get(edge.to_node)
        if target is None:
            continue
        concept_edges.add((source, target, edge.type.name))

    return language, corpus, Graph(
        file_paths=file_paths,
        symbols=symbols,
        dependencies=dependencies,
        imports=imports,
        belongs_to=belongs_to,
        concepts=concepts,
        concept_edges=concept_edges,
        node_count=record.node_count,
        edge_count=record.edge_count,
    )


def test_every_file_becomes_a_node(built):
    language, corpus, graph = built
    assert graph.file_paths == set(corpus.files), f"{language}: file node mismatch"


def test_symbols_and_lines_match_ground_truth(built):
    language, corpus, graph = built
    expected = {name: set(items) for name, items in corpus.symbols.items()}
    assert graph.symbols == expected, f"{language}: symbol graph changed"


def test_recorded_import_strings_match_ground_truth(built):
    language, corpus, graph = built
    for rel_path in corpus.files:
        expected = corpus.dependencies.get(rel_path, [])
        assert graph.dependencies.get(rel_path, []) == expected, (
            f"{language}/{rel_path}: recorded dependencies changed"
        )


def test_resolved_imports_match_ground_truth(built):
    language, corpus, graph = built
    assert graph.imports == corpus.imports, f"{language}: resolved IMPORTS changed"


def test_no_import_edge_points_outside_the_corpus(built):
    """A fabricated endpoint is worse than a missing edge."""
    language, corpus, graph = built
    for source, target in graph.imports:
        assert source in corpus.files, f"{language}: IMPORTS from unknown file {source}"
        assert target in corpus.files, f"{language}: IMPORTS to unknown file {target}"


def test_every_symbol_belongs_to_the_file_that_declares_it(built):
    language, corpus, graph = built
    expected_owners = {
        (name, line): rel_path
        for rel_path, symbols in corpus.symbols.items()
        for _kind, name, line in symbols
    }
    seen = 0
    for symbol_id, owners in graph.belongs_to.items():
        if "::symbol:" not in symbol_id:
            continue
        # ids are `file:<path>::symbol:<name>:<line>`; the name can contain a
        # colon, so split from the right.
        name, _sep, line = symbol_id.split("::symbol:")[1].rpartition(":")
        expected = expected_owners.get((name, int(line)))
        if expected is None:
            continue
        seen += 1
        assert owners == {expected}, (
            f"{language}: {name}@{line} belongs to {owners}, expected {expected}"
        )
    assert seen == len(expected_owners), (
        f"{language}: {seen} of {len(expected_owners)} symbols have a BELONGS_TO edge"
    )


@pytest.mark.parametrize("built", ["markdown"], indirect=True)
def test_markdown_concepts_and_links_match_ground_truth(built):
    language, corpus, graph = built
    assert graph.concepts == corpus.concepts, f"{language}: concepts changed"
    assert graph.concept_edges == corpus.concept_edges, f"{language}: concept edges changed"


def _write(root: Path, files: dict[str, str]) -> None:
    for rel_path, body in files.items():
        target = root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(textwrap.dedent(body), encoding="utf-8")


def _read_graph(record, root: Path):
    storage = StorageProvider(
        backend=record.storage_backend, db_path=record.db_path
    ).create()
    storage.connect()
    try:
        return storage.get_all_nodes(), storage.get_all_edges()
    finally:
        storage.close()


def test_incremental_reindex_keeps_markdown_concepts_and_links(tmp_path):
    """A skipped file must keep the nodes only it can produce.

    Concept ids are ``vault:<file>:<heading>``, not ``file:...::...``, so the
    first incremental run deleted every concept and every wiki link. Indexing
    twice here is the regression check.
    """
    root = tmp_path / "repo"
    _write(root, CORPORA["markdown"].files)
    orchestrator = RuntimeOrchestrator(metadata_db_path=str(tmp_path / "runtime.db"))
    orchestrator.register_repo(str(root))
    record = orchestrator.index_repo(str(root))

    second = orchestrator.index_repo(str(root))
    assert second.file_count == record.file_count

    nodes, edges = _read_graph(second, root)
    concepts = {n.name for n in nodes if n.type == NodeType.VAULT_CONCEPT}
    assert concepts == {"Billing", "Charging"}

    links = [e for e in edges if e.type == EdgeType.LINKS_TO]
    assert len(links) == 2


def test_an_ambiguous_package_import_is_left_unresolved(tmp_path):
    """Two files in one Go package: a single-file edge would be a guess."""
    root = tmp_path / "repo"
    _write(
        root,
        {
            "billing/charge.go": "package billing\n\nfunc Charge() int {\n\treturn 1\n}\n",
            "billing/refund.go": "package billing\n\nfunc Refund() int {\n\treturn 2\n}\n",
            "main.go": (
                "package main\n"
                "\n"
                'import "example.com/shop/billing"\n'
                "\n"
                "func main() {\n"
                "\t_ = billing.Charge()\n"
                "}\n"
            ),
        },
    )
    orchestrator = RuntimeOrchestrator(metadata_db_path=str(tmp_path / "runtime.db"))
    orchestrator.register_repo(str(root))
    record = orchestrator.index_repo(str(root))

    _nodes, edges = _read_graph(record, root)
    resolved = [
        e for e in edges
        if e.type == EdgeType.IMPORTS and e.from_node.endswith("main.go")
    ]
    assert resolved == [], "an ambiguous import must not produce an edge"
