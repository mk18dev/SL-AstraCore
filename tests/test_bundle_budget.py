"""The shipped page is one file, and it does not grow without a decision.

The dashboard is inlined into a single committed HTML file so that `astra serve`,
the static exporter and the wheel never need Node. That property is easy to lose
by adding an external stylesheet or a second script, and the file size is a
product decision rather than an accident: a bundle that quietly doubles is a
slow first paint for every user of the local console.
"""

import gzip
import re
from pathlib import Path

PAGE = Path(__file__).resolve().parent.parent / "dashboard_real.html"

# 347 KiB raw / 103 KiB gzip at 2.1.0. The ceiling leaves room for a real
# feature, not for a second framework.
MAX_RAW_BYTES = 420_000
MAX_GZIP_BYTES = 130_000


def _html() -> str:
    return PAGE.read_text(encoding="utf-8")


def test_the_page_is_a_single_self_contained_file():
    html = _html()
    assert "<!--ASTRA_SNAPSHOT-->" in html, "the snapshot marker is where export injects data"
    assert "<script src=" not in html, "the bundle must be inlined"
    for tag in re.findall(r"<link\b[^>]*>", html):
        if 'rel="stylesheet"' not in tag:
            continue
        assert "href=" not in tag or "data:" in tag, f"external stylesheet: {tag}"
    assert html.rstrip().endswith("</html>")


def test_the_page_stays_inside_the_bundle_budget():
    raw = PAGE.read_bytes()
    packed = gzip.compress(raw, compresslevel=6)
    assert len(raw) <= MAX_RAW_BYTES, (
        f"dashboard_real.html is {len(raw):,} bytes; the budget is {MAX_RAW_BYTES:,}. "
        "Trim a dependency or raise the budget on purpose."
    )
    assert len(packed) <= MAX_GZIP_BYTES, (
        f"dashboard_real.html is {len(packed):,} bytes gzipped; the budget is "
        f"{MAX_GZIP_BYTES:,}."
    )


def test_the_page_ships_no_source_map_or_debug_asset():
    html = _html()
    assert "sourceMappingURL" not in html, "a source map makes the single file larger for no user"
    assert not re.search(r"""src=["']/""", html), "root-absolute references break Pages sub-paths"
