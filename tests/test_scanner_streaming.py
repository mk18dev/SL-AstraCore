"""The scanner's streaming path and its refusal branches.

`scan_repository` is exercised end to end elsewhere. `scan_iter` is the
streaming sibling with its own resume handling, and the metadata step has
three ways to fail — an oversized file, a permission error, an unreadable
path — none of which the happy-path tests reach.
"""

from __future__ import annotations

import os

import pytest

from astra.models.file_node import FileCategory
from astra.models.repository import ScanFailure
from astra.scanner import RepositoryScanner


class Config:
    def __init__(self, values=None):
        self.values = values or {}

    def get(self, key, default=None):
        return self.values.get(key, default)


def write(root, rel_path, content="X = 1\n"):
    path = os.path.join(root, rel_path)
    os.makedirs(os.path.dirname(path), exist_ok=True) if os.path.dirname(path) else None
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(content)
    return path


# ── streaming with resume ─────────────────────────────────────────────────

def test_scan_iter_resume_skips_unchanged_files(tmp_path):
    write(tmp_path, "a.py")
    write(tmp_path, "b.py")
    checkpoint = {"scanner.checkpoint_path": str(tmp_path / ".astra" / "cp.json"),
                  "scanner.checkpoint_every": 10}
    first = RepositoryScanner(tmp_path, Config(checkpoint))
    assert len(list(first.scan_iter())) == 2

    second = RepositoryScanner(tmp_path, Config(checkpoint))
    assert list(second.scan_iter(resume=True)) == []

    write(tmp_path, "a.py", "X = 2\n")
    third = RepositoryScanner(tmp_path, Config(checkpoint))
    changed = [item.rel_path for item in third.scan_iter(resume=True)]
    assert changed == ["a.py"]


def test_scan_iter_reports_a_scan_failure(tmp_path):
    write(tmp_path, "a.py")
    scanner = RepositoryScanner(tmp_path)
    scanner._build_file_metadata = lambda full, rel: (None, "boom")
    failures = [item for item in scanner.scan_iter() if isinstance(item, ScanFailure)]
    assert [failure.error for failure in failures] == ["boom"]


def test_an_oversized_file_is_counted_and_reported(tmp_path):
    write(tmp_path, "big.py", "x = 1\n" * 200)
    scanner = RepositoryScanner(tmp_path, Config({"scanner.max_file_size_kb": 0}))
    index = scanner.scan_repository()

    assert index.failures
    assert index.metadata.failures_count == len(index.failures)
    assert index.metadata.skipped_large_files == 1


# ── metadata errors ───────────────────────────────────────────────────────

def test_a_permission_error_becomes_a_scan_failure(tmp_path):
    write(tmp_path, "p.py")
    scanner = RepositoryScanner(tmp_path)

    def denied(*_args, **_kwargs):
        raise PermissionError("locked")

    scanner._metadata.extract = denied
    item = scanner._consume_pending(_pending(scanner, "p.py", str(tmp_path / "p.py")))
    assert isinstance(item, ScanFailure)
    assert item.error.startswith("permission denied")


def test_an_os_error_becomes_a_scan_failure(tmp_path):
    write(tmp_path, "p.py")
    scanner = RepositoryScanner(tmp_path)

    def broken(*_args, **_kwargs):
        raise OSError("disk gone")

    scanner._metadata.extract = broken
    item = scanner._consume_pending(_pending(scanner, "p.py", str(tmp_path / "p.py")))
    assert isinstance(item, ScanFailure)
    assert item.error == "disk gone"


def _pending(scanner, rel_path, full_path):
    from collections import deque
    from concurrent.futures import Future

    future: Future = Future()
    future.set_result(scanner._build_file_metadata(full_path, rel_path))
    return deque([(rel_path, future)])


# ── classification ────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "name,language,expected",
    [
        ("m.py", "python", FileCategory.SOURCE),
        ("notes.md", "markdown", FileCategory.KNOWLEDGE),
        ("astra.yaml", "", FileCategory.CONFIG),
        ("rows.csv", "", FileCategory.DATA),
        ("paper.pdf", "", FileCategory.DOCUMENT),
        ("logo.png", "", FileCategory.ASSET),
        ("deploy.tf", "", FileCategory.SYSTEM),
        # Unknown extension but a detected language is still source.
        ("Makefile", "make", FileCategory.SOURCE),
        ("blob.zzz", "", FileCategory.UNKNOWN),
    ],
)
def test_extension_classification(tmp_path, name, language, expected):
    scanner = RepositoryScanner(tmp_path)
    ext = os.path.splitext(name)[1].lower()
    assert scanner._classify(ext, language) == expected
