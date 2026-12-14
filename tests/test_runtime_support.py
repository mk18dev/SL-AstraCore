"""The pure helpers shared by the orchestrator and the runtime sub-modules.

`symbol_kind` reads a symbol kind back out of stored metadata, where it is
written as a name. It has to accept that name, an already-decoded enum member,
and an unrecognised value, because those are the three shapes an older graph or
a foreign parser can produce.
"""

from __future__ import annotations

from pathlib import Path

from astra.ir.models import IRSymbol, NodeType, SymbolKind
from astra.runtime.support import read_text, repo_key, symbol_kind, symbol_node_id, symbol_node_type


class TestSymbolKind:
    def test_a_name_is_read_back(self):
        assert symbol_kind("CLASS") is SymbolKind.CLASS

    def test_an_enum_member_passes_through(self):
        """An in-memory graph hands the enum back, not its name."""
        assert symbol_kind(SymbolKind.METHOD) is SymbolKind.METHOD

    def test_an_unknown_name_falls_back_to_variable(self):
        assert symbol_kind("SOMETHING_NEW") is SymbolKind.VARIABLE

    def test_a_missing_value_falls_back_to_variable(self):
        assert symbol_kind(None) is SymbolKind.VARIABLE


class TestNodeType:
    def test_each_symbol_kind_maps_to_its_node_type(self):
        function = IRSymbol(name="f", kind=SymbolKind.FUNCTION, file_path="m.py", line_start=1)
        method = IRSymbol(name="m", kind=SymbolKind.METHOD, file_path="m.py", line_start=1)
        assert symbol_node_type(function) is NodeType.FUNCTION
        assert symbol_node_type(method) is NodeType.METHOD

    def test_a_type_alias_is_a_class_node(self):
        alias = IRSymbol(name="t", kind=SymbolKind.TYPE_ALIAS, file_path="m.py", line_start=1)
        assert symbol_node_type(alias) is NodeType.CLASS

    def test_an_unmapped_kind_falls_back_to_function(self):
        class _Stray:
            kind = "STRAY"

        assert symbol_node_type(_Stray()) is NodeType.FUNCTION


class TestSymbolNodeId:
    def test_the_line_number_is_part_of_the_identity(self):
        first = IRSymbol(name="run", kind=SymbolKind.METHOD, file_path="m.py", line_start=10)
        second = IRSymbol(name="run", kind=SymbolKind.METHOD, file_path="m.py", line_start=40)
        assert symbol_node_id("file.py", first) != symbol_node_id("file.py", second)
        assert symbol_node_id("file.py", first) == "file.py::symbol:run:10"


class TestRepoKey:
    def test_the_same_repo_has_one_spelling(self, tmp_path: Path):
        (tmp_path / "pkg").mkdir()
        assert repo_key(str(tmp_path / "pkg" / "..")) == repo_key(str(tmp_path))


class TestReadText:
    def test_undecodable_bytes_are_replaced_not_raised(self, tmp_path: Path):
        path = tmp_path / "latin1.py"
        path.write_bytes(b"# caf\xe9\nprint(1)\n")
        text = read_text(str(path))
        assert text.startswith("# caf")
        assert "print(1)" in text
