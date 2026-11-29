"""Registry-level syntax validation across languages.

The audit's P1 finding was that review was Python-only: a JavaScript edit that
did not parse was accepted because nothing asked. These tests pin the dispatch
rules, including the two-grammar decision for C headers and the fallback path
when tree-sitter is not installed.
"""

from __future__ import annotations

import pytest

from astra.parser.jsts_adapter import JSTSParserAdapter
from astra.parser.registry import (
    ParserRegistry,
    _JSTSTreeSitterAdapter,
    build_default_parser_registry,
    get_parser_registry,
)


class FakeAdapter:
    def __init__(self, language, extensions=(), error=None, parsed=None):
        self.language = language
        self.file_extensions = tuple(extensions)
        self._error = error
        self._parsed = parsed

    def can_parse(self, file_path):
        return file_path.endswith(self.file_extensions)

    def parse(self, file_path, content):
        return self._parsed

    def syntax_error(self, file_path, content):
        return self._error


# ── C headers: accepted if either grammar accepts ─────────────────────────

def test_a_header_is_accepted_when_either_grammar_accepts_it():
    registry = ParserRegistry()
    registry.register(FakeAdapter("cpp", (".h",), error="cpp rejects"))
    registry.register(FakeAdapter("c", (".h",), error=None))
    assert registry.syntax_error("header.h", "int main(void);\n") is None


def test_a_header_is_rejected_when_both_grammars_reject_it():
    registry = ParserRegistry()
    registry.register(FakeAdapter("cpp", (".h",), error="cpp rejects"))
    registry.register(FakeAdapter("c", (".h",), error="c rejects"))
    assert registry.syntax_error("header.h", "???") == "c rejects"


def test_a_header_without_any_adapter_is_unknown_not_valid():
    registry = ParserRegistry()
    assert registry.syntax_error("header.h", "???") is None


# ── unknown files ─────────────────────────────────────────────────────────

def test_an_unknown_extension_is_reported_as_unknown():
    registry = build_default_parser_registry()
    assert registry.syntax_error("data.zzz", "???") is None
    assert registry.language_for_path("data.zzz") == ""


# ── JS/TS wrapper ─────────────────────────────────────────────────────────

def _wrapper(tsx=None):
    wrapper = _JSTSTreeSitterAdapter.__new__(_JSTSTreeSitterAdapter)
    wrapper._js = FakeAdapter("javascript", (".js",), error="js rejects", parsed="js")
    wrapper._ts = FakeAdapter("typescript", (".ts",), error="ts rejects", parsed="ts")
    wrapper._tsx = tsx
    return wrapper


def test_the_js_wrapper_dispatches_typescript_and_tsx():
    wrapper = _wrapper()
    assert wrapper.syntax_error("a.ts", "") == "ts rejects"
    assert wrapper.syntax_error("a.tsx", "") == "ts rejects", "tsx falls back to ts"
    assert wrapper.syntax_error("a.js", "") == "js rejects"
    assert wrapper.parse("a.ts", "") == "ts"
    assert wrapper.parse("a.tsx", "") == "ts"
    assert wrapper.parse("a.js", "") == "js"


def test_the_js_wrapper_uses_tsx_when_it_exists():
    tsx = FakeAdapter("tsx", (".tsx",), error="tsx rejects", parsed="tsx")
    wrapper = _wrapper(tsx)
    assert wrapper.syntax_error("a.tsx", "") == "tsx rejects"
    assert wrapper.parse("a.tsx", "") == "tsx"


def test_the_wrapper_declares_every_js_extension():
    wrapper = _wrapper()
    assert {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"} <= set(wrapper.file_extensions)
    assert wrapper.can_parse("x.TSX")


# ── tree-sitter availability ──────────────────────────────────────────────

def test_javascript_falls_back_to_the_regex_parser_without_tree_sitter(monkeypatch):
    monkeypatch.setattr(
        _JSTSTreeSitterAdapter, "_has_parser", staticmethod(lambda _language: False)
    )
    registry = build_default_parser_registry()
    assert registry.language_for_path("app.ts") == "javascript"
    assert registry.syntax_error("app.ts", "any text") is None, (
        "the regex fallback has no grammar, so it must not claim an error"
    )


def test_a_broken_tree_sitter_import_falls_back_instead_of_crashing(monkeypatch):
    monkeypatch.setattr(
        _JSTSTreeSitterAdapter, "_has_parser", staticmethod(lambda _language: True)
    )

    def boom(self):
        raise RuntimeError("native parser missing")

    monkeypatch.setattr(_JSTSTreeSitterAdapter, "__init__", boom)
    registry = build_default_parser_registry()
    assert registry.language_for_path("app.js") == "javascript"
    assert isinstance(registry.get_by_file_path("app.js"), JSTSParserAdapter)


# ── the process-wide registry ─────────────────────────────────────────────

def test_the_global_registry_is_shared_and_complete():
    registry = get_parser_registry()
    assert registry is get_parser_registry()
    assert "python" in registry.supported_languages()
    assert ".py" in registry.supported_extensions()


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
