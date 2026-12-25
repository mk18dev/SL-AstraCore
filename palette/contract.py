"""Hold a README pair to the repository it describes.

Nothing here knows what the project does. It is given a folder, the token file
that lists the sections, and the two page names; it returns a list of problems.
A test that expects an empty list is the whole enforcement.

    contract = Contract(root=Path("."))
    self.assertEqual(contract.problems(), [])

The rules are the ones that kept rotting by hand: a version number that drifted
from VERSION, a test count that outlived the tests, two languages whose headings
fell out of order, shell blocks that diverged, prose that links to a file or a
commit that no longer exists, and marketing words that say nothing.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

DIGITS_FA = "۰۱۲۳۴۵۶۷۸۹"
SHA = re.compile(r"`([0-9a-f]{7,40})`")
LINK = re.compile(r"\]\(([^)\s]+)\)")
SRC = re.compile(r'(?:src|href)="([^"]+)"')
BADGE = re.compile(r"img\.shields\.io/badge/tests-(\d+)")
VERSION_BADGE = re.compile(r"img\.shields\.io/badge/version-([0-9A-Za-z.%]+?)-(?:[0-9A-Fa-f]{3,8}|[a-z]+)\?")
LICENSE_BADGE = re.compile(r"img\.shields\.io/badge/license-([A-Za-z0-9._%-]+)")
SITE = re.compile(r"^>? ?🌐 \*\*[^*]+\*\*.+\]\((https?://[^)\s]+)\)", flags=re.MULTILINE)
CODE = re.compile(r"```.*?```", flags=re.DOTALL)
HERE = Path(__file__).resolve().parent


def latin(markup: str) -> str:
    """Persian digits back to ASCII, so one regex reads both pages."""
    return markup.translate(str.maketrans(DIGITS_FA, "0123456789"))


def kit_version() -> str:
    """The version of the kit on disk, or of the installed package."""
    local = HERE.parent / "VERSION"
    if local.is_file():
        return local.read_text(encoding="utf-8").strip()
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("readme-palette")
    except PackageNotFoundError:
        return "unknown"


def fenced(markup: str) -> list[tuple[str, str]]:
    return [(info, body.strip()) for info, body in re.findall(r"```(\w*)\n(.*?)```", markup, flags=re.DOTALL)]


@dataclass(frozen=True)
class Contract:
    root: Path
    readme: str = "README.md"
    mirror: str = "README.fa.md"
    tokens: str = "palette/tokens.json"
    version_file: str = "VERSION"
    tests_glob: str = "tests/test_*.py"
    count_label_en: str = "Tests"
    count_label_fa: str = "تست"
    banned_extra: tuple[str, ...] = field(default_factory=tuple)

    # -- reading ---------------------------------------------------------
    def text(self, name: str) -> str:
        return (self.root / name).read_text(encoding="utf-8")

    def payload(self) -> dict[str, object]:
        return json.loads(self.text(self.tokens))

    def sections(self) -> list[dict[str, str]]:
        return list(self.payload()["sections"])  # type: ignore[arg-type]

    def assets(self) -> dict[str, str]:
        """The files the tokens promise: banner, link card, the project's picture, the strip."""
        return {str(name): str(path) for name, path in dict(self.payload().get("assets", {})).items()}

    def live(self) -> str:
        """The address the live card points at, empty when the project has no site."""
        path = self.root / "palette" / "project.json"
        if not path.is_file():
            return ""
        data = json.loads(path.read_text(encoding="utf-8"))
        return str(data.get("live", "")).strip() if isinstance(data, dict) else ""

    def headings(self, name: str) -> list[str]:
        return re.findall(r"^## (.+)$", self.text(name), flags=re.MULTILINE)

    def version(self) -> str:
        return (self.root / self.version_file).read_text(encoding="utf-8").strip()

    def counted(self) -> int:
        """Only test methods of a TestCase count.

        A module-level helper whose name starts with `test` is not a test, and
        counting it makes the README wrong by one.
        """
        total = 0
        for path in sorted(self.root.glob(self.tests_glob)):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.ClassDef):
                    continue
                if not any("TestCase" in ast.unparse(base) for base in node.bases):
                    continue
                total += sum(
                    1
                    for child in node.body
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name.startswith("test")
                )
        return total

    def status_row(self, name: str, label: str, unit: str) -> str | None:
        """The value cell of the first Status row with this label.

        A leading emoji is allowed, because the palette puts one in front of
        every label; the label itself must still be there.
        """
        pattern = rf"\|\s*[^|\n]*?{re.escape(label)}\s*\|\s*(\d+)\s*{re.escape(unit)}"
        found = re.search(pattern, latin(self.text(name)))
        return found.group(1) if found else None

    def bash_blocks(self, name: str) -> list[str]:
        return [body for info, body in fenced(self.text(name)) if info == "bash"]

    # -- rules -----------------------------------------------------------
    def problems(self) -> list[str]:
        found: list[str] = []
        version = self.version()
        if f"`{version}`" not in self.text(self.readme) or version not in latin(self.text(self.mirror)):
            found.append(f"version {version} is not on both pages")

        sections = self.sections()
        if self.headings(self.readme) != [section["en"] for section in sections]:
            found.append("README.md headings do not follow the token order")
        if self.headings(self.mirror) != [section["fa"] for section in sections]:
            found.append("README.fa.md headings do not follow the token order")

        if self.bash_blocks(self.readme) != self.bash_blocks(self.mirror):
            found.append("a shell block differs between the two languages")

        if SITE.findall(self.text(self.readme)) != SITE.findall(self.text(self.mirror)):
            found.append("the 🌐 site line differs between the two languages")

        for name, path in self.assets().items():
            if not (self.root / path).exists():
                found.append(f"tokens: the {name} asset {path} is missing")

        live = self.live()
        if live:
            if not (self.root / "docs" / "brand" / "live.svg").exists():
                found.append("the live card docs/brand/live.svg is missing")
            for name in (self.readme, self.mirror):
                if live not in self.text(name):
                    found.append(f"{name}: the live card does not link to {live}")
                if "docs/brand/live.svg" not in self.text(name):
                    found.append(f"{name}: the live card image docs/brand/live.svg is not embedded")

        count = str(self.counted())
        for name, label, unit in (
            (self.readme, self.count_label_en, "tests"),
            (self.mirror, self.count_label_fa, "تست"),
        ):
            stated = self.status_row(name, label, unit)
            if stated is None:
                found.append(f"{name}: no Status row for the test count")
            elif stated != count:
                found.append(f"{name}: Status row says {stated} tests, the tree has {count}")

        banned = [str(word) for word in self.payload().get("banned", [])] + list(self.banned_extra)
        prose = {name: CODE.sub("", self.text(name)).lower() for name in (self.readme, self.mirror)}
        for word in banned:
            for name, body in prose.items():
                if word.lower() in body:
                    found.append(f"{name}: banned word {word!r}")

        licence = None
        path = self.root / "LICENSE"
        if path.exists():
            first = path.read_text(encoding="utf-8").split()
            licence = first[0].strip().lower() if first else None

        for name in (self.readme, self.mirror):
            body = self.text(name)
            for badge_count in BADGE.findall(body):
                if badge_count != count:
                    found.append(f"{name}: badge says {badge_count} tests, the tree has {count}")

            declared = [badge.replace("--", "-").lower() for badge in LICENSE_BADGE.findall(body)]
            if licence is not None and not declared:
                found.append(f"{name}: a LICENSE file exists but no license badge names it")
            if licence is not None and declared and not any(
                badge.startswith(licence) or licence.startswith(badge) for badge in declared
            ):
                found.append(f"{name}: license badge {declared[0]} does not match LICENSE ({licence})")

            for badge_version in VERSION_BADGE.findall(body):
                if badge_version != version:
                    found.append(f"{name}: version badge says {badge_version}, VERSION says {version}")

            targets = LINK.findall(body) + SRC.findall(body)
            for target in targets:
                clean = target.split("#")[0].split("?")[0]
                if clean.startswith(("http", "mailto:", "data:")) or not clean:
                    continue
                if not (self.root / clean).exists():
                    found.append(f"{name}: link target {clean} is missing")

            if not (self.root / ".git").exists():
                continue
            for line_number, line in enumerate(self.text(name).splitlines(), 1):
                for sha in SHA.findall(line):
                    done = subprocess.run(
                        ["git", "-C", str(self.root), "cat-file", "-e", f"{sha}^{{commit}}"],
                        capture_output=True,
                    )
                    if done.returncode != 0:
                        found.append(f"{name}:{line_number}: commit {sha} does not exist")
        return found


def main(argv: list[str] | None = None) -> int:  # pragma: no cover  (tests/test_contract_cli.py runs it)
    """Check one repository from the command line.

    The test suite is the gate; this is the same answer without a test runner,
    so a repository can wire it into CI, a pre-commit hook or a release script.

        python palette/contract.py --root ../repo
    """
    parser = argparse.ArgumentParser(description="Compare a README pair with the repository it describes.")
    parser.add_argument("--root", default=".", help="repository that holds the two pages and VERSION")
    parser.add_argument("--json", action="store_true", help="print one JSON object instead of lines")
    parser.add_argument("--version", action="version", version=f"readme-palette {kit_version()}")
    args = parser.parse_args(argv)

    contract = Contract(root=Path(args.root).resolve())
    try:
        problems = contract.problems()
    except FileNotFoundError as missing:
        print(f"missing {missing.filename}", file=sys.stderr)
        return 2

    if args.json:
        print(
            json.dumps(
                {
                    "root": str(contract.root),
                    "version": contract.version(),
                    "tests": contract.counted(),
                    "ok": not problems,
                    "problems": problems,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        for problem in problems:
            print(f"  {problem}")
        if problems:
            print(f"{len(problems)} problem(s): the page is behind the tree", file=sys.stderr)
        else:
            print(f"OK: {contract.counted()} tests, version {contract.version()}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
