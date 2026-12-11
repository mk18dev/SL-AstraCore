"""The non-Python/non-JS resolvers: conservative, and only when unambiguous.

`resolve_language_import` turns a Go/Rust/Java/C#/C/C++/Ruby/PHP import string
into a parsed file. The rule everywhere is the same one the docstring states: a
candidate is returned only when exactly one parsed file matches, because a wrong
edge is worse than a missing one. These tests pin the refusal cases as much as
the hits.
"""

from __future__ import annotations

import pytest

from astra.resolver.language_paths import (
    _relative_to_source,
    _resolve_c_family,
    _resolve_csharp,
    _resolve_java,
    _resolve_php,
    _resolve_ruby,
    _resolve_rust,
    _resolve_go,
    _suffix_by_directory,
    _suffix_by_path,
    _unique,
    resolve_language_import,
)


# ── shared helpers ─────────────────────────────────────────────────────────


def test_a_unique_candidate_is_returned_and_a_tie_is_not():
    assert _unique(["/a.py", "/a.py"]) == "/a.py", "duplicates are one candidate"
    assert _unique(["/a.py", "/b.py"]) is None
    assert _unique([]) is None


def test_a_relative_target_is_joined_to_the_source_directory():
    assert _relative_to_source("src/app/main.c", "../include/lib.h") == "src/include/lib.h"


def test_the_directory_rule_skips_files_of_another_language_and_the_root(tmp_path):
    parsed = {
        "README.md": "/readme",
        "billing.go": "/root-go",
        "shop/billing/charge.go": "/charge-go",
    }

    assert _suffix_by_directory("shop/billing", parsed, (".go",)) == "/charge-go"
    assert _suffix_by_directory("example.com/shop/billing", parsed, (".go",)) == "/charge-go"
    assert _suffix_by_directory("billing", parsed, (".go",)) is None, "the import must end with a whole directory"


def test_the_directory_rule_refuses_a_directory_that_two_files_share():
    parsed = {"a/shop/billing/x.go": "/x", "b/shop/billing/y.go": "/y"}

    assert _suffix_by_directory("shop/billing", parsed, (".go",)) is None


def test_the_path_rule_skips_files_of_another_language():
    assert _suffix_by_path("Charge", {"Charge.go": "/go"}, ".java") is None
    assert _suffix_by_path("Charge", {"pkg/Charge.java": "/java"}, ".java") == "/java"


# ── Go / Rust ──────────────────────────────────────────────────────────────


def test_go_imports_resolve_through_the_package_directory():
    parsed = {"shop/billing/charge.go": "/charge"}

    assert _resolve_go("example.com/shop/billing", parsed) == "/charge"
    assert _resolve_go("example.com/unknown", parsed) is None


def test_a_rust_import_without_a_module_resolves_to_nothing():
    assert _resolve_rust("crate::", {}) is None
    assert _resolve_rust("super::super::", {}) is None


def test_a_rust_import_resolves_directly_then_by_suffix_then_by_mod_file():
    direct = {"billing/charge.rs": "/charge"}
    assert _resolve_rust("crate::billing::charge", direct) == "/charge"

    suffixed = {"src/billing/charge.rs": "/suffixed"}
    assert _resolve_rust("billing::charge", suffixed) == "/suffixed"

    modular = {"src/billing/mod.rs": "/mod"}
    assert _resolve_rust("crate::billing", modular) == "/mod"

    assert _resolve_rust("crate::unknown", direct) is None


def test_a_rust_module_can_fall_back_to_a_unique_file_in_its_directory():
    assert _resolve_rust("crate::billing", {"billing/other.rs": "/other"}) == "/other"


def test_a_rust_alias_is_ignored_when_resolving():
    parsed = {"billing/charge.rs": "/charge"}

    assert _resolve_rust("crate::billing::charge as pay", parsed) == "/charge"


# ── Java / C# ──────────────────────────────────────────────────────────────


def test_a_java_import_matches_the_qualified_path_then_a_unique_suffix():
    parsed = {"com/shop/Charge.java": "/qualified"}
    assert _resolve_java("com.shop.Charge", parsed) == "/qualified"

    suffixed = {"src/main/java/com/shop/Charge.java": "/suffixed"}
    assert _resolve_java("com.shop.Charge", suffixed) == "/suffixed"

    assert _resolve_java("com.shop.Missing", parsed) is None


def test_a_csharp_using_can_name_a_namespace_directory():
    parsed = {"Shop/Billing/Charge.cs": "/charge"}

    assert _resolve_csharp("Shop.Billing", parsed) == "/charge"

    suffixed = {"src/Shop/Billing.cs": "/suffixed"}
    assert _resolve_csharp("Shop.Billing", suffixed) == "/suffixed"

    assert _resolve_csharp("Shop.Unknown", parsed) is None


# ── C family / Ruby / PHP ──────────────────────────────────────────────────


def test_a_c_include_resolves_next_to_the_source_then_by_a_unique_suffix():
    parsed = {"src/app/lib.h": "/local", "vendor/lib.h": "/vendor"}
    assert _resolve_c_family("lib.h", "src/app/main.c", parsed, (".c", ".h")) == "/local"

    only_vendor = {"vendor/shop/lib.h": "/vendor-lib", "README.md": "/readme"}
    assert _resolve_c_family("shop/lib.h", "src/main.c", only_vendor, (".c", ".h")) == "/vendor-lib"

    assert _resolve_c_family("missing.h", "src/main.c", only_vendor, (".c", ".h")) is None


def test_a_ruby_require_resolves_relative_then_at_the_root():
    parsed = {"lib/billing.rb": "/lib"}
    assert _resolve_ruby("billing", "lib/shop/charge.rb", parsed) == "/lib"

    root = {"billing.rb": "/root"}
    assert _resolve_ruby("billing.rb", "lib/shop/charge.rb", root) == "/root"

    assert _resolve_ruby("missing", "lib/shop/charge.rb", parsed) is None


def test_a_php_include_uses_forward_slashes_and_a_unique_suffix():
    parsed = {"app/Billing.php": "/billing"}
    assert _resolve_php("app\\Billing", parsed) == "/billing"
    assert _resolve_php("Billing", parsed) == "/billing"
    assert _resolve_php("Missing", parsed) is None


# ── dispatch ───────────────────────────────────────────────────────────────


def test_the_source_extension_picks_the_rule():
    parsed = {"shop/charge.go": "/go", "shop/Charge.java": "/java"}

    assert resolve_language_import("shop", "main.go", parsed) == "/go"
    assert resolve_language_import("shop.Charge", "Main.java", parsed) == "/java"
    assert resolve_language_import("shop/charge", "Main.MD", parsed) is None, "an unknown language has no rule"
    assert resolve_language_import("", "main.go", parsed) is None, "an empty import names nothing"


@pytest.mark.parametrize(
    ("source", "resolved"),
    [
        ("main.rs", "/rust"),
        ("Program.cs", "/csharp"),
        ("main.c", "/c"),
        ("main.cpp", "/cpp"),
        ("charge.rb", "/ruby"),
        ("index.php", "/php"),
    ],
)
def test_every_supported_extension_is_dispatched(source, resolved):
    tree = {
        "charge.rs": "/rust",
        "Program.cs": "/csharp",
        "charge.c": "/c",
        "charge.cpp": "/cpp",
        "charge.rb": "/ruby",
        "charge.php": "/php",
    }
    target = {
        "main.rs": "charge",
        "Program.cs": "Program",
        "main.c": "charge.c",
        "main.cpp": "charge.cpp",
        "charge.rb": "charge",
        "index.php": "charge",
    }[source]

    assert resolve_language_import(target, source, tree) == resolved


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
