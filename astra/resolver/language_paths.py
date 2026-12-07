"""Resolve import strings from Go, Rust, Java, C#, C/C++, Ruby and PHP to files.

The Python and JS/TS resolvers know their ecosystems' rules: dotted module
paths, ``__init__.py`` packages, relative specifiers and ``index`` files. The
other grammars hand back a bare string - ``example.com/shop/billing``,
``use crate::billing::charge``, ``import com.shop.billing.Charge`` - and before
this module existed those strings were recorded as dependencies and then never
turned into edges, so the graph claimed an import it could not follow.

Every rule here is deliberately conservative: a candidate is returned only when
exactly one parsed file matches. An ambiguous or unknown module resolves to
nothing, because a wrong edge is worse than a missing one.
"""

from __future__ import annotations

import posixpath

_CSHARP_EXT = ".cs"
_JAVA_EXT = ".java"
_PHP_EXT = ".php"
_RUBY_EXT = ".rb"
_RUST_EXT = ".rs"
_C_FAMILY = (".c", ".h")
_CPP_FAMILY = (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".h")


def _unique(candidates: list[str]) -> str | None:
    unique = sorted(set(candidates))
    return unique[0] if len(unique) == 1 else None


def _relative_to_source(source_file: str, target: str) -> str:
    return posixpath.normpath(posixpath.join(posixpath.dirname(source_file), target))


def _suffix_by_directory(
    target: str,
    parsed_files: dict[str, str],
    extensions: tuple[str, ...],
) -> str | None:
    """The one file whose directory is the longest suffix of `target`.

    Go and Java put the package path in the import string, so
    ``example.com/shop/billing`` names the directory ``shop/billing``. The
    longest matching directory is the most specific, and a tie means the import
    is ambiguous.
    """
    scored: dict[int, list[str]] = {}
    for rel_path, abs_path in parsed_files.items():
        if posixpath.splitext(rel_path)[1].lower() not in extensions:
            continue
        directory = posixpath.dirname(rel_path)
        if not directory:
            continue
        if target == directory or target.endswith("/" + directory):
            scored.setdefault(len(directory), []).append(abs_path)
    if not scored:
        return None
    best = max(scored)
    return _unique(scored[best])


def _suffix_by_path(
    target: str,
    parsed_files: dict[str, str],
    extension: str,
) -> str | None:
    """The one file whose path (without extension) ends with `target`."""
    candidates = []
    for rel_path, abs_path in parsed_files.items():
        if posixpath.splitext(rel_path)[1].lower() != extension:
            continue
        stem_path = rel_path[: -len(extension)]
        if stem_path == target or stem_path.endswith("/" + target):
            candidates.append(abs_path)
    return _unique(candidates)


def _resolve_go(target: str, parsed_files: dict[str, str]) -> str | None:
    return _suffix_by_directory(target, parsed_files, (".go",))


def _resolve_rust(target: str, parsed_files: dict[str, str]) -> str | None:
    module = target
    for prefix in ("crate::", "self::", "super::", "::"):
        while module.startswith(prefix):
            module = module[len(prefix) :]
    module = module.split(" as ")[0].strip()
    if not module:
        return None
    path = module.replace("::", "/")
    for candidate in (f"{path}{_RUST_EXT}", f"{path}/mod{_RUST_EXT}"):
        if candidate in parsed_files:
            return parsed_files[candidate]
    # A use statement may name a module inside a directory the parsed file sits
    # in; the suffix rule covers `crate::billing::charge` -> `billing/charge.rs`.
    for candidate in (f"{path}{_RUST_EXT}", f"{path}/mod{_RUST_EXT}"):
        hit = _suffix_by_path(candidate[: -len(_RUST_EXT)], parsed_files, _RUST_EXT)
        if hit:
            return hit
        if candidate.endswith(f"/mod{_RUST_EXT}"):
            hit = _suffix_by_directory(path, parsed_files, (_RUST_EXT,))
            if hit:
                return hit
    return None


def _resolve_java(target: str, parsed_files: dict[str, str]) -> str | None:
    path = target.replace(".", "/")
    direct = f"{path}{_JAVA_EXT}"
    if direct in parsed_files:
        return parsed_files[direct]
    return _suffix_by_path(path, parsed_files, _JAVA_EXT)


def _resolve_csharp(target: str, parsed_files: dict[str, str]) -> str | None:
    path = target.replace(".", "/")
    direct = f"{path}{_CSHARP_EXT}"
    if direct in parsed_files:
        return parsed_files[direct]
    # A `using` names a namespace, which need not match a file name; the
    # directory or the last segment matching a file is the best evidence there
    # is, and it has to be unique.
    hit = _suffix_by_path(path, parsed_files, _CSHARP_EXT)
    if hit:
        return hit
    return _suffix_by_directory(path, parsed_files, (_CSHARP_EXT,))


def _resolve_c_family(
    target: str,
    source_file: str,
    parsed_files: dict[str, str],
    extensions: tuple[str, ...],
) -> str | None:
    local = _relative_to_source(source_file, target)
    if local in parsed_files:
        return parsed_files[local]
    # A project header included from another directory: match on the trailing
    # path, but only when one file matches.
    candidates = []
    for rel_path, abs_path in parsed_files.items():
        if not rel_path.lower().endswith(extensions):
            continue
        if rel_path == target or rel_path.endswith("/" + target):
            candidates.append(abs_path)
    return _unique(candidates)


def _resolve_ruby(target: str, source_file: str, parsed_files: dict[str, str]) -> str | None:
    name = target[: -len(_RUBY_EXT)] if target.endswith(_RUBY_EXT) else target
    for candidate in (
        _relative_to_source(source_file, f"{name}{_RUBY_EXT}"),
        f"{name}{_RUBY_EXT}",
    ):
        if candidate in parsed_files:
            return parsed_files[candidate]
    return _suffix_by_path(name, parsed_files, _RUBY_EXT)


def _resolve_php(target: str, parsed_files: dict[str, str]) -> str | None:
    path = target.replace("\\", "/")
    direct = f"{path}{_PHP_EXT}"
    if direct in parsed_files:
        return parsed_files[direct]
    return _suffix_by_path(path, parsed_files, _PHP_EXT)


def resolve_language_import(
    target: str,
    source_file: str,
    parsed_files: dict[str, str],
) -> str | None:
    """Resolve `target` for a non-Python, non-JS source file, or return None.

    `parsed_files` maps a root-relative POSIX path to the absolute path that
    was parsed. The source file's extension decides which ecosystem's rules
    apply, so a Go import string is never resolved by Java's rules.
    """
    if not target:
        return None
    suffix = posixpath.splitext(source_file)[1].lower()
    if suffix == ".go":
        return _resolve_go(target, parsed_files)
    if suffix == ".rs":
        return _resolve_rust(target, parsed_files)
    if suffix == ".java":
        return _resolve_java(target, parsed_files)
    if suffix == _CSHARP_EXT:
        return _resolve_csharp(target, parsed_files)
    if suffix in _C_FAMILY:
        return _resolve_c_family(target, source_file, parsed_files, _C_FAMILY)
    if suffix in _CPP_FAMILY:
        return _resolve_c_family(target, source_file, parsed_files, _CPP_FAMILY)
    if suffix == _RUBY_EXT:
        return _resolve_ruby(target, source_file, parsed_files)
    if suffix == _PHP_EXT:
        return _resolve_php(target, parsed_files)
    return None
