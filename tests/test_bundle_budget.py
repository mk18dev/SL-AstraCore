"""The shipped shell is small, and its hashed assets do not grow without a decision.

The dashboard ships as a small HTML shell (``dashboard_real.html``) plus
content-hashed JavaScript and CSS under ``static/assets/``. That split lets the
edge cache the assets for a year while the shell revalidates with its ETag, and
it keeps the page fast to paint. The total payload is the product decision: a
bundle that quietly doubles is a slow first load for every user of the console.

The files are committed so ``astra serve``, the snapshot exporter and the wheel
never need Node at runtime.
"""

import gzip
import re
from pathlib import Path

PAGE = Path(__file__).resolve().parent.parent / "dashboard_real.html"
ROOT = PAGE.parent
ASSET_REF = re.compile(r'(?:src|href)="(?:\./)?(static/assets/[^"]+\.(?:js|css))"')

# 347 KiB raw / 103 KiB gzip at 2.1.0. The ceiling leaves room for a real
# feature, not for a second framework.
MAX_RAW_BYTES = 420_000
MAX_GZIP_BYTES = 130_000
MAX_SHELL_BYTES = 20_000


def _html() -> str:
    return PAGE.read_text(encoding="utf-8")


def _assets() -> list[Path]:
    refs = sorted(set(ASSET_REF.findall(_html())))
    return [ROOT / ref for ref in refs]


def test_the_page_is_a_small_shell_over_hashed_local_assets():
    html = _html()
    assert "<!--ASTRA_SNAPSHOT-->" in html, "the snapshot marker is where export injects data"
    assert len(html.encode("utf-8")) <= MAX_SHELL_BYTES, "the shell grew back into the bundle"
    refs = sorted(set(ASSET_REF.findall(html)))
    assert any(ref.endswith(".js") for ref in refs), "the shell references no JavaScript asset"
    assert any(ref.endswith(".css") for ref in refs), "the shell references no stylesheet"
    for ref in refs:
        assert not ref.startswith("/"), f"root-absolute asset breaks a sub-path host: {ref}"
        assert re.search(r"-[A-Za-z0-9_-]{8,}\.(?:js|css)$", ref), f"asset is not content-hashed: {ref}"
        assert (ROOT / ref).is_file(), f"the shell references a missing asset: {ref}"
    for tag in re.findall(r"<link\b[^>]*>", html):
        if 'rel="stylesheet"' not in tag:
            continue
        assert "href=" not in tag or 'href="./static/assets/' in tag, f"unexpected stylesheet: {tag}"
    assert html.rstrip().endswith("</html>")


def test_the_page_and_its_assets_stay_inside_the_bundle_budget():
    html = PAGE.read_bytes()
    assets = _assets()
    assert assets, "no built assets found"
    raw = len(html) + sum(path.stat().st_size for path in assets)
    packed = len(gzip.compress(html, compresslevel=6)) + sum(
        len(gzip.compress(path.read_bytes(), compresslevel=6)) for path in assets
    )
    assert raw <= MAX_RAW_BYTES, (
        f"the dashboard payload is {raw:,} bytes; the budget is {MAX_RAW_BYTES:,}. "
        "Trim a dependency or raise the budget on purpose."
    )
    assert packed <= MAX_GZIP_BYTES, (
        f"the dashboard payload is {packed:,} bytes gzipped; the budget is {MAX_GZIP_BYTES:,}."
    )


def test_the_page_ships_no_source_map_or_debug_asset():
    html = _html()
    assert "sourceMappingURL" not in html, "a source map makes the shell larger for no user"
    for asset in _assets():
        assert "sourceMappingURL" not in asset.read_text(encoding="utf-8", errors="replace"), asset
    assert not re.search(r"""src=["']/""", html), "root-absolute references break sub-path hosts"
