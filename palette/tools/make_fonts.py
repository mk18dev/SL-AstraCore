#!/usr/bin/env python3
"""Shrink the two display faces to the glyphs the banner and link card draw.

The glyph set is read from `palette/project.json`, so a new project or a new
tagline brings its own letters instead of borrowing this repository's. The
output is committed, so rendering the SVGs needs no font library at all.

    python palette/tools/make_fonts.py
    python palette/tools/make_fonts.py --root ../another-repo

That needs `fonttools` and `brotli`; rendering the banner does not.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_ROOT = HERE.parents[1]

# The poster Latin face draws uppercase labels and a middle dot; keep all of
# printable ASCII so a reworded caption never loses a glyph.
LATIN_ALWAYS = "".join(chr(code) for code in range(32, 127)) + "·"
PERSIAN_PUNCT = " ·،؛؟«»"


def drawn_text(root: Path) -> tuple[str, str]:
    """The exact strings brand.py puts on the two SVGs, plus safe punctuation."""
    project = json.loads((root / "palette" / "project.json").read_text(encoding="utf-8"))
    voice = project.get("voice", {})
    wordmark = project.get("wordmark", {})
    maker = voice.get("maker", {})
    version = (root / "VERSION").read_text(encoding="utf-8").strip()

    latin = "".join(
        [
            str(wordmark.get("lead", "")),
            str(wordmark.get("accent", "")),
            str(voice.get("banner_en", "")),
            str(voice.get("definition_en", "")),
            str(maker.get("lead", "")),
            str(maker.get("name", "")),
            f"V{version}",
        ]
    )
    persian = "".join(str(voice.get(key, "")) for key in ("tagline_fa", "subtitle_fa", "definition_fa", "motto_fa"))
    return latin + LATIN_ALWAYS, persian + PERSIAN_PUNCT


def require_brotli() -> None:
    """woff2 is brotli-compressed; fail with a line that names the package."""
    try:
        import brotli  # noqa: F401
    except ImportError:
        raise SystemExit("woff2 needs brotli: python -m pip install brotli") from None


def subset(source: Path, output: Path, text: str) -> None:
    command = [
        sys.executable, "-m", "fontTools.subset", str(source),
        f"--output-file={output}",
        f"--text={text}",
        "--flavor=woff2",
        "--layout-features=*",
        "--no-hinting",
        "--desubroutinize",
        "--name-IDs=*",
    ]
    subprocess.run(command, check=True)
    print(f"{output.name}: {output.stat().st_size} bytes from {source.name}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(DEFAULT_ROOT), help="repository that holds palette/ and VERSION")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    require_brotli()
    latin, persian = drawn_text(root)
    fonts = root / "palette" / "fonts"
    subset(fonts / "Anton-Regular.woff2", fonts / "latin-display.woff2", latin)
    subset(fonts / "Vazirmatn-Black.ttf", fonts / "fa-display.woff2", persian)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
