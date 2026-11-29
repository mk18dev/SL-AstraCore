"""Unit-level rules for resolving non-Python, non-JS imports to files.

The end-to-end ground-truth corpus proves the happy path per language. This
file pins the *edges of the rules*: what happens when two candidates match,
when a system header matches nothing, when a module is inside a directory, and
when an alias or a `mod.rs` changes the answer. A resolver that guesses here
would put a wrong edge in every graph it builds.
"""

from __future__ import annotations

import pytest

from astra.resolver.language_paths import resolve_language_import


def _files(*paths: str) -> dict[str, str]:
    return {path: f"/repo/{path}" for path in paths}


# --- Go -------------------------------------------------------------------


def test_go_package_path_matches_its_directory():
    files = _files("billing/charge.go", "main.go")
    assert (
        resolve_language_import("example.com/shop/billing", "main.go", files)
        == "/repo/billing/charge.go"
    )


def test_go_prefers_the_longest_matching_directory():
    files = _files("billing/charge.go", "shop/billing/charge.go", "main.go")
    assert (
        resolve_language_import("example.com/shop/billing", "main.go", files)
        == "/repo/shop/billing/charge.go"
    )


def test_go_standard_library_import_stays_unresolved():
    files = _files("billing/charge.go", "main.go")
    assert resolve_language_import("fmt", "main.go", files) is None


def test_go_two_files_in_one_package_stay_unresolved():
    files = _files("billing/charge.go", "billing/refund.go", "main.go")
    assert resolve_language_import("example.com/shop/billing", "main.go", files) is None


# --- Rust -----------------------------------------------------------------


def test_rust_crate_path_matches_a_module_file():
    files = _files("src/billing.rs", "src/main.rs")
    assert resolve_language_import("crate::billing", "src/main.rs", files) == "/repo/src/billing.rs"


def test_rust_nested_module_path():
    files = _files("src/billing/charge.rs", "src/main.rs")
    assert (
        resolve_language_import("crate::billing::charge", "src/main.rs", files)
        == "/repo/src/billing/charge.rs"
    )


def test_rust_module_directory_with_mod_file():
    files = _files("src/billing/mod.rs", "src/main.rs")
    assert resolve_language_import("crate::billing", "src/main.rs", files) == "/repo/src/billing/mod.rs"


def test_rust_alias_is_stripped():
    files = _files("src/billing.rs", "src/main.rs")
    assert (
        resolve_language_import("crate::billing as pay", "src/main.rs", files)
        == "/repo/src/billing.rs"
    )


def test_rust_standard_library_stays_unresolved():
    files = _files("src/billing.rs", "src/main.rs")
    assert resolve_language_import("std::collections::HashMap", "src/main.rs", files) is None


# --- Java -----------------------------------------------------------------


def test_java_fully_qualified_import_matches_the_package_path():
    files = _files("com/shop/billing/Charge.java", "com/shop/app/Main.java")
    assert (
        resolve_language_import(
            "com.shop.billing.Charge", "com/shop/app/Main.java", files
        )
        == "/repo/com/shop/billing/Charge.java"
    )


def test_java_import_with_a_source_root_prefix():
    """A Maven-style root: the class lives under src/main/java."""
    files = _files("src/main/java/shop/Charge.java", "src/main/java/app/Main.java")
    assert (
        resolve_language_import(
            "shop.Charge", "src/main/java/app/Main.java", files
        )
        == "/repo/src/main/java/shop/Charge.java"
    )


def test_java_unknown_class_stays_unresolved():
    files = _files("com/shop/billing/Charge.java")
    assert resolve_language_import("org.junit.Test", "com/shop/billing/Charge.java", files) is None


# --- C# -------------------------------------------------------------------


def test_csharp_namespace_matches_a_file_in_that_directory():
    files = _files("Shop/Billing/Charge.cs", "Shop/App/Main.cs")
    assert (
        resolve_language_import("Shop.Billing", "Shop/App/Main.cs", files)
        == "/repo/Shop/Billing/Charge.cs"
    )


def test_csharp_namespace_matches_a_same_named_file():
    files = _files("Shop/Billing.cs", "Shop/App/Main.cs")
    assert (
        resolve_language_import("Shop.Billing", "Shop/App/Main.cs", files)
        == "/repo/Shop/Billing.cs"
    )


def test_csharp_unknown_namespace_stays_unresolved():
    files = _files("Shop/Billing/Charge.cs")
    assert resolve_language_import("System.Text", "Shop/Billing/Charge.cs", files) is None


# --- C / C++ --------------------------------------------------------------


def test_c_include_next_to_the_source_file():
    files = _files("src/billing.h", "src/charge.c")
    assert resolve_language_import("billing.h", "src/charge.c", files) == "/repo/src/billing.h"


def test_c_include_from_another_directory():
    files = _files("include/billing.h", "src/charge.c")
    assert (
        resolve_language_import("billing.h", "src/charge.c", files) == "/repo/include/billing.h"
    )


def test_c_system_header_stays_unresolved():
    files = _files("include/billing.h", "src/charge.c")
    assert resolve_language_import("stdio.h", "src/charge.c", files) is None


def test_c_include_with_two_matches_stays_unresolved():
    files = _files("include/billing.h", "vendor/billing.h", "src/charge.c")
    assert resolve_language_import("billing.h", "src/charge.c", files) is None


def test_cpp_include_uses_the_cpp_extensions():
    files = _files("src/billing.hpp", "src/main.cpp")
    assert (
        resolve_language_import("billing.hpp", "src/main.cpp", files) == "/repo/src/billing.hpp"
    )


# --- Ruby -----------------------------------------------------------------


def test_ruby_require_relative_resolves_against_the_source_directory():
    files = _files("lib/billing.rb", "app.rb")
    assert resolve_language_import("lib/billing", "app.rb", files) == "/repo/lib/billing.rb"


def test_ruby_require_relative_from_a_nested_file():
    files = _files("lib/billing.rb", "lib/app.rb")
    assert (
        resolve_language_import("billing", "lib/app.rb", files) == "/repo/lib/billing.rb"
    )


def test_ruby_missing_file_stays_unresolved():
    files = _files("lib/billing.rb")
    assert resolve_language_import("nope", "lib/app.rb", files) is None


# --- PHP ------------------------------------------------------------------


def test_php_namespace_import_matches_the_class_file():
    files = _files("Shop/Billing/Charge.php", "app.php")
    assert (
        resolve_language_import("Shop\\Billing\\Charge", "app.php", files)
        == "/repo/Shop/Billing/Charge.php"
    )


def test_php_import_with_a_psr4_root():
    files = _files("src/Shop/Billing/Charge.php", "app.php")
    assert (
        resolve_language_import("Shop\\Billing\\Charge", "app.php", files)
        == "/repo/src/Shop/Billing/Charge.php"
    )


def test_php_unknown_class_stays_unresolved():
    files = _files("Shop/Billing/Charge.php")
    assert resolve_language_import("Other\\Thing", "app.php", files) is None


# --- Boundaries -----------------------------------------------------------


@pytest.mark.parametrize("target", ["", "   "])
def test_empty_target_resolves_to_nothing(target):
    assert resolve_language_import(target, "main.go", _files("a.go")) is None


def test_an_unsupported_source_extension_resolves_nothing():
    files = _files("src/billing")
    assert resolve_language_import("billing", "src/app.txt", files) is None
