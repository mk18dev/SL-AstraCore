"""Release consistency: the version, the changelog and the notices agree.

These are the facts a release is trusted on, and every one of them has drifted
before: the version lived in two files with no test tying them together, the
changelog heading disagreed with the tag, and a vendored MPL-2.0 file shipped
with no notice. A release is a promise; these assertions keep the promise
checkable without reading three files by hand.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import astra

ROOT = Path(__file__).resolve().parents[1]


def test_the_version_is_one_number_in_every_place():
    package = json.loads((ROOT / "web" / "package.json").read_text(encoding="utf-8"))
    assert package["version"] == astra.__version__

    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    headings = re.findall(r"^## \[(\d+\.\d+\.\d+)\]", changelog, re.MULTILINE)
    assert headings, "CHANGELOG.md has no released version heading"
    assert headings[0] == astra.__version__, f"CHANGELOG top release is {headings[0]}, package is {astra.__version__}"


def test_the_package_declares_its_types():
    assert (ROOT / "astra" / "py.typed").is_file(), "astra is type checked but ships no py.typed marker"


def test_vendored_code_has_a_notice():
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "axe-core" in notices and "MPL-2.0" in notices
    assert (ROOT / "tests" / "vendor" / "axe.min.js").is_file()


def test_the_development_dependencies_are_declared():
    """A clone must be able to install what the tests need without reading CI."""
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "[project.optional-dependencies]" in pyproject
    for package in ("pytest", "ruff", "mypy", "coverage", "httpx2"):
        assert package in pyproject, f"{package} is only installed by CI"
    assert (ROOT / "requirements-dev.txt").is_file()
