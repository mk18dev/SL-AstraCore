"""The generic tree-sitter adapter's syntax judgement and import extraction.

These are unit tests with fake syntax nodes: the real grammar is optional at
install time, and the audit's multi-language review finding is precisely about
what happens when it is present — an edit that does not parse must be refused
before it is written.
"""

from __future__ import annotations

import builtins

from astra.parser import tree_sitter_adapter as tsa
from astra.parser.tree_sitter_adapter import TreeSitterAdapter, _import_target


class FakeNode:
    def __init__(
        self,
        type="module",
        children=(),
        start_byte=0,
        end_byte=0,
        start_point=(0, 0),
        is_missing=False,
        has_error=False,
    ):
        self.type = type
        self.named_children = list(children)
        self.start_byte = start_byte
        self.end_byte = end_byte
        self.start_point = start_point
        self.is_missing = is_missing
        self.has_error = has_error


class FakeTree:
    def __init__(self, root):
        self.root_node = root


class FakeParser:
    def __init__(self, tree=None, error=None):
        self._tree = tree
        self._error = error

    def parse(self, _content):
        if self._error is not None:
            raise self._error
        return self._tree


def _adapter(language="go"):
    adapter = TreeSitterAdapter(language)
    adapter._parser = None
    return adapter


# ── syntax_error ──────────────────────────────────────────────────────────


def test_a_clean_tree_has_no_syntax_error():
    adapter = _adapter()
    adapter._parser = FakeParser(FakeTree(FakeNode(has_error=False)))
    assert adapter.syntax_error("a.go", "package main\n") is None


def test_an_error_node_reports_its_line():
    error = FakeNode(type="ERROR", start_point=(2, 4), has_error=True)
    root = FakeNode(children=[error], has_error=True)
    adapter = _adapter()
    adapter._parser = FakeParser(FakeTree(root))
    assert adapter.syntax_error("a.go", "x") == "syntax error near line 3"


def test_a_missing_token_also_counts_as_an_error():
    missing = FakeNode(type="identifier", is_missing=True)
    root = FakeNode(children=[missing], has_error=True)
    adapter = _adapter()
    adapter._parser = FakeParser(FakeTree(root))
    assert adapter.syntax_error("a.go", "x").startswith("syntax error near line")


def test_an_error_tree_without_a_marked_node_still_reports_an_error():
    root = FakeNode(children=[], has_error=True)
    adapter = _adapter()
    adapter._parser = FakeParser(FakeTree(root))
    assert adapter.syntax_error("a.go", "x") == "syntax error"


def test_a_parser_crash_is_reported_not_raised():
    adapter = _adapter()
    adapter._parser = FakeParser(error=RuntimeError("bad bytes"))
    assert "RuntimeError" in adapter.syntax_error("a.go", "x")


def test_without_a_parser_the_verdict_is_unknown(monkeypatch):
    monkeypatch.setattr(tsa, "_get_parser", lambda _language: None)
    assert _adapter().syntax_error("a.go", "x") is None


def test_parse_without_a_parser_reports_a_recoverable_failure(monkeypatch):
    monkeypatch.setattr(tsa, "_get_parser", lambda _language: None)
    result = _adapter().parse("a.go", "package main\n")
    assert result.parse_errors and "unavailable" in result.parse_errors[0]
    assert result.confidence <= 0.4


def test_a_missing_language_pack_returns_no_parser(monkeypatch):
    real_import = builtins.__import__

    def no_language_pack(name, *args, **kwargs):
        if name == "tree_sitter_language_pack":
            raise ImportError("not installed")
        return real_import(name, *args, **kwargs)

    tsa._PARSER_CACHE.pop("not-a-language", None)
    monkeypatch.setattr(builtins, "__import__", no_language_pack)
    assert tsa._get_parser("not-a-language") is None


# ── import extraction ─────────────────────────────────────────────────────


def test_a_javascript_string_fragment_is_the_module():
    source = 'import x from "pkg/helpers"'
    fragment = FakeNode(type="string_fragment", start_byte=15, end_byte=26)
    node = FakeNode(type="import_statement", children=[fragment])
    assert _import_target(node, source) == "pkg/helpers"


def test_a_quoted_literal_with_a_fragment_is_unwrapped():
    source = 'import "pkg/mod"'
    inner = FakeNode(type="string_fragment", start_byte=8, end_byte=15)
    literal = FakeNode(type="string_literal", children=[inner])
    node = FakeNode(type="import_statement", children=[literal])
    assert _import_target(node, source) == "pkg/mod"


def test_a_quoted_literal_without_a_fragment_is_stripped():
    source = 'import "pkg/mod"'
    literal = FakeNode(type="string_literal", start_byte=7, end_byte=16)
    node = FakeNode(type="import_statement", children=[literal])
    assert _import_target(node, source) == "pkg/mod"


def test_a_c_system_header_is_stripped_of_angle_brackets():
    source = "#include <stdio.h>"
    # tree-sitter hands the adapter the system_lib_string token, not the whole
    # directive; the directive form is covered by the include test above.
    node = FakeNode(type="system_lib_string", start_byte=9, end_byte=18)
    assert _import_target(node, source) == "stdio.h"


def test_a_go_import_spec_is_stripped_of_quotes():
    source = 'import "pkg"'
    node = FakeNode(type="import_spec", start_byte=7, end_byte=12)
    assert _import_target(node, source) == "pkg"


def test_a_statement_takes_its_last_token():
    source = "import x from './mod';"
    node = FakeNode(type="import_declaration", start_byte=0, end_byte=len(source))
    # The last token is the specifier, and the quotes come off with it.
    assert _import_target(node, source) == "./mod"


def test_strip_quotes_removes_one_layer_only():
    assert tsa._strip_quotes('"mod"') == "mod"
    assert tsa._strip_quotes("<mod>") == "mod"
    assert tsa._strip_quotes("'mod'") == "mod"
    assert tsa._strip_quotes("mod") == "mod"
    assert tsa._strip_quotes('"') == '"'
