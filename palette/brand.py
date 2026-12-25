#!/usr/bin/env python3
"""Render a repository's README banner and link card from two JSON files.

The look is the family style: ink field, one turquoise signal, a faint grid, a
symmetric wave and a glow, with poster type and a few slow loops drawn in SMIL
so they still move when the file is opened as an image.

    python palette/brand.py                      # write both SVGs in place
    python palette/brand.py --site               # write the GitHub Pages showcase
    python palette/brand.py --png preview.png    # plus a screenshot of the banner
    python palette/brand.py --root PATH          # render another repository

Output is deterministic: same tokens, same bytes.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import tempfile
import xml.etree.ElementTree as ET  # nosec B405 - parses our own markup only
from html import escape as escape_html
from pathlib import Path
from urllib.parse import urlparse

BANNER = (880, 230)
SOCIAL = (1200, 630)
HERE = Path(__file__).resolve().parent


def load(root: Path) -> tuple[dict[str, object], dict[str, object]]:
    tokens = json.loads((root / "palette" / "tokens.json").read_text(encoding="utf-8"))
    project = json.loads((root / "palette" / "project.json").read_text(encoding="utf-8"))
    for name, data in (("tokens.json", tokens), ("project.json", project)):
        if not isinstance(data, dict):
            raise ValueError(f"{name} must be an object")
    return tokens, project


def version(root: Path, tokens: dict[str, object]) -> str:
    return (root / str(tokens.get("version_source", "VERSION"))).read_text(encoding="utf-8").strip()


def colors(tokens: dict[str, object]) -> dict[str, str]:
    palette = tokens["palette"]
    assert isinstance(palette, dict)
    return {name: str(entry["hex"]) for name, entry in palette.items() if isinstance(entry, dict)}


def font(tokens: dict[str, object], key: str) -> str:
    families = tokens["font"][key]  # type: ignore[index]
    assert isinstance(families, list)
    return ", ".join(f"'{name}'" if " " in str(name) else str(name) for name in families)


def face(root: Path, filename: str, family: str) -> str:
    """One woff2, inline, so the poster type looks the same on every machine."""
    path = root / "palette" / "fonts" / filename
    if not path.exists():
        return ""
    body = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"  @font-face {{ font-family: '{family}'; src: url(data:font/woff2;base64,{body}) format('woff2'); }}\n"


def stylesheet(root: Path) -> str:
    return (
        "  <style>\n"
        + face(root, "latin-display.woff2", "PosterLatin")
        + face(root, "fa-display.woff2", "PosterPersian")
        + "  </style>\n"
    )


def defs(colors: dict[str, str], step: int) -> str:
    return f"""  <defs>
    <radialGradient id="glow" cx="0.14" cy="0.35" r="0.62">
      <stop offset="0" stop-color="{colors["signal"]}" stop-opacity="0.22"/>
      <stop offset="1" stop-color="{colors["signal"]}" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="sweep" x1="0" x2="1">
      <stop offset="0" stop-color="{colors["signal"]}" stop-opacity="0"/>
      <stop offset="0.5" stop-color="{colors["signal"]}" stop-opacity="0.16"/>
      <stop offset="1" stop-color="{colors["signal"]}" stop-opacity="0"/>
    </linearGradient>
    <pattern id="grid" width="{step}" height="{step}" patternUnits="userSpaceOnUse">
      <path d="M {step} 0 L 0 0 0 {step}" fill="none" stroke="{colors["paper"]}" stroke-opacity="0.035" stroke-width="1"/>
    </pattern>
  </defs>
"""


def traces(width: int, colors: dict[str, str], animated: bool) -> str:
    """Three circuit lines with dashes that keep walking."""
    rows = ((64, 0.10), (170, 0.08), (206, 0.07))
    markup = ""
    for y, alpha in rows:
        d = f"M 0 {y} H {width * 0.3} L {width * 0.36} {y - 16} H {width * 0.62} L {width * 0.68} {y} H {width}"
        dash = (
            '<animate attributeName="stroke-dashoffset" values="0;-96" dur="7s" '
            'repeatCount="indefinite"/>' if animated else ""
        )
        markup += (
            f'  <path d="{d}" fill="none" stroke="{colors["signal"]}" stroke-opacity="{alpha}" '
            f'stroke-width="1.2" stroke-dasharray="10 6" stroke-dashoffset="0">{dash}</path>\n'
        )
    return markup


def emblem(root: Path, project: dict[str, object], cx: float, cy: float, radius: float,
           colors: dict[str, str]) -> str:
    """Two official modes: a monogram tile, or an image the project already has."""
    mark = project.get("emblem")
    mode = str((mark or {}).get("mode", "monogram")) if isinstance(mark, dict) else "monogram"
    size = radius * 2
    tile = (
        f'  <rect x="{cx - radius}" y="{cy - radius}" width="{size}" height="{size}" '
        f'rx="{radius * 0.34}" fill="{colors["paper"]}" fill-opacity="0.04"/>\n'
        f'  <rect x="{cx - radius}" y="{cy - radius}" width="{size}" height="{size}" '
        f'rx="{radius * 0.34}" fill="none" stroke="{colors["signal"]}" stroke-opacity="0.35" stroke-width="1.4"/>\n'
    )
    if mode == "image" and isinstance(mark, dict) and mark.get("path"):
        body = base64.b64encode((root / str(mark["path"])).read_bytes()).decode("ascii")
        suffix = str(mark["path"]).rsplit(".", 1)[-1].lower()
        mime = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}.get(suffix, "image/png")
        return tile + (
            f'  <image x="{cx - radius * 0.72}" y="{cy - radius * 0.72}" width="{radius * 1.44}" '
            f'height="{radius * 1.44}" href="data:{mime};base64,{body}"/>\n'
        )
    if mode == "none":
        return ""
    wordmark = project["wordmark"]
    assert isinstance(wordmark, dict)
    letters = f"{str(wordmark['lead'])[0]}{str(wordmark['accent'])[0]}".upper()
    return tile + (
        f'  <text x="{cx}" y="{cy + radius * 0.3}" text-anchor="middle" font-family="PosterLatin" '
        f'font-size="{radius * 0.82:.0f}" fill="{colors["signal"]}">{letters}</text>\n'
    )


def mark_text(project: dict[str, object]) -> tuple[str, str]:
    wordmark = project["wordmark"]
    assert isinstance(wordmark, dict)
    return str(wordmark["lead"]).upper(), str(wordmark["accent"]).upper()


def banner_svg(root: Path, tokens: dict[str, object], project: dict[str, object]) -> str:
    palette = colors(tokens)
    voice = project["voice"]
    assert isinstance(voice, dict)
    maker = voice["maker"]
    assert isinstance(maker, dict)
    lead, accent = mark_text(project)
    width, height = BANNER
    latin = font(tokens, "latin")
    persian = font(tokens, "fa")
    version_label = version(root, tokens)
    caption = str(voice.get("banner_en", voice["definition_en"]))
    animated = bool(project.get("animation", True))

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">
  <title id="title">{lead} {accent}</title>
  <desc id="desc">{voice["tagline_fa"]} - v{version_label}</desc>
{stylesheet(root)}{defs(palette, 40)}  <rect width="{width}" height="{height}" rx="20" fill="{palette["ink"]}"/>
  <rect width="{width}" height="{height}" rx="20" fill="url(#grid)"/>
  <rect width="{width}" height="{height}" rx="20" fill="url(#glow)"><animate attributeName="opacity" values="0.55;1;0.55" dur="7s" repeatCount="indefinite"/></rect>
{traces(width, palette, animated)}{emblem(root, project, 88, 104, 44, palette)}  <text x="152" y="100" font-family="PosterLatin, {latin}" font-size="44" letter-spacing="0.5"><tspan fill="{palette["paper"]}">{lead}</tspan><tspan fill="{palette["signal"]}"> {accent}</tspan></text>
  <text x="154" y="124" font-family="PosterLatin, {latin}" font-size="10" letter-spacing="3.4" fill="{palette["muted"]}">{caption.upper()}</text>
  <text x="828" y="96" text-anchor="start" direction="rtl" font-family="PosterPersian, {persian}" font-size="30" fill="{palette["paper"]}">{voice["tagline_fa"]}</text>
  <text x="828" y="126" text-anchor="start" direction="rtl" font-family="PosterPersian, {persian}" font-size="13" fill="{palette["muted"]}">{voice["subtitle_fa"]}</text>
  <path d="M 152 152 L 828 152" stroke="{palette["paper"]}" stroke-opacity="0.09" stroke-width="1" stroke-dasharray="18 8"><animate attributeName="stroke-dashoffset" values="0;-104" dur="9s" repeatCount="indefinite"/></path>
  <rect x="-160" y="0" width="160" height="{height}" fill="url(#sweep)"><animate attributeName="x" values="-160;{width}" dur="11s" repeatCount="indefinite"/></rect>
  <circle cx="20" cy="203" r="2.6" fill="{palette["signal"]}"><animate attributeName="opacity" values="1;1;0;0;1" keyTimes="0;0.45;0.5;0.95;1" dur="3.6s" repeatCount="indefinite"/></circle>
  <text x="30" y="207" font-family="PosterLatin, {latin}" font-size="10" letter-spacing="1.6" fill="{palette["muted"]}">V{version_label}</text>
  <text x="828" y="207" text-anchor="end" font-family="PosterLatin, {latin}" font-size="10" letter-spacing="3" fill="{palette["muted"]}">{str(maker["lead"]).upper()} {str(maker["name"]).upper()}</text>
</svg>
"""


def social_svg(root: Path, tokens: dict[str, object], project: dict[str, object]) -> str:
    palette = colors(tokens)
    voice = project["voice"]
    assert isinstance(voice, dict)
    maker = voice["maker"]
    assert isinstance(maker, dict)
    lead, accent = mark_text(project)
    width, height = SOCIAL
    latin = font(tokens, "latin")
    persian = font(tokens, "fa")
    version_label = version(root, tokens)
    animated = bool(project.get("animation", True))

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">
  <title id="title">{lead} {accent}</title>
  <desc id="desc">{voice["tagline_fa"]} - {voice["definition_en"]}</desc>
{stylesheet(root)}{defs(palette, 56)}  <rect width="{width}" height="{height}" fill="{palette["ink"]}"/>
  <rect width="{width}" height="{height}" fill="url(#grid)"/>
  <rect width="{width}" height="{height}" fill="url(#glow)"><animate attributeName="opacity" values="0.55;1;0.55" dur="8s" repeatCount="indefinite"/></rect>
{traces(width, palette, animated)}{emblem(root, project, 144, 150, 72, palette)}  <text x="248" y="150" font-family="PosterLatin, {latin}" font-size="92" letter-spacing="0.5"><tspan fill="{palette["paper"]}">{lead}</tspan></text>
  <text x="252" y="240" font-family="PosterLatin, {latin}" font-size="92" letter-spacing="0.5" fill="{palette["signal"]}">{accent}</text>
  <text x="256" y="278" font-family="PosterLatin, {latin}" font-size="14" letter-spacing="3.6" fill="{palette["muted"]}">ONE FORMAT · EVERY REPOSITORY</text>
  <text x="1128" y="132" text-anchor="start" direction="rtl" font-family="PosterPersian, {persian}" font-size="26" fill="{palette["muted"]}">{voice["subtitle_fa"]}</text>
  <text x="1128" y="330" text-anchor="start" direction="rtl" font-family="PosterPersian, {persian}" font-size="58" fill="{palette["paper"]}">{voice["tagline_fa"]}</text>
  <text x="1128" y="384" text-anchor="start" direction="rtl" font-family="PosterPersian, {persian}" font-size="20" fill="{palette["muted"]}">{voice["definition_fa"]}</text>
  <path d="M 96 452 L 1128 452" stroke="{palette["paper"]}" stroke-opacity="0.09" stroke-width="1" stroke-dasharray="18 8"><animate attributeName="stroke-dashoffset" values="0;-104" dur="9s" repeatCount="indefinite"/></path>
  <text x="96" y="512" font-family="PosterLatin, {latin}" font-size="13" letter-spacing="3.4" fill="{palette["muted"]}">{str(maker["lead"]).upper()}</text>
  <text x="96" y="548" font-family="PosterLatin, {latin}" font-size="22" letter-spacing="2" fill="{palette["paper"]}">{str(maker["name"]).upper()}</text>
  <g>
    <rect x="1004" y="500" width="124" height="46" rx="23" fill="none" stroke="{palette["signal"]}" stroke-opacity="0.35"/>
    <text x="1066" y="530" text-anchor="middle" direction="rtl" font-family="PosterPersian, {persian}" font-size="18" fill="{palette["signal"]}">{voice["motto_fa"]}</text>
  </g>
  <rect x="-200" y="0" width="200" height="{height}" fill="url(#sweep)"><animate attributeName="x" values="-200;{width}" dur="12s" repeatCount="indefinite"/></rect>
  <text x="1128" y="592" text-anchor="end" font-family="PosterLatin, {latin}" font-size="13" letter-spacing="2" fill="{palette["muted"]}">V{version_label}</text>
</svg>
"""


def live_card_svg(root: Path, tokens: dict[str, object], project: dict[str, object]) -> str:
    """The live address as a rounded chat bubble, drawn rather than typed.

    Markdown cannot round a box, so the box is an SVG: a lavender bubble with
    a tail, the host in the largest type, two ticks and the version. The page
    links the image to the site, and the contract checks that link.
    """
    live = str(project.get("live", "")).strip()
    if not live:
        return ""
    url = live if "//" in live else "https://" + live
    host = urlparse(url).netloc or live
    label = str(project.get("live_label") or "Live").strip() or "Live"
    version_label = version(root, tokens)
    latin = font(tokens, "latin")
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="560" height="124" viewBox="0 0 560 124" role="img" aria-labelledby="title desc">
  <title id="title">{escape_html(label)}: {escape_html(host)}</title>
  <desc id="desc">{escape_html(url)}</desc>
  <path d="M 32 4 H 528 Q 556 4 556 32 V 76 Q 556 104 528 104 H 68 L 38 122 L 46 104 H 32 Q 4 104 4 76 V 32 Q 4 4 32 4 Z" fill="#F2F0FF" stroke="#DCD6FF" stroke-width="1.5" stroke-linejoin="round"/>
  <circle cx="34" cy="34" r="5" fill="#5A49D6"/>
  <text x="50" y="39" font-family="{latin}" font-size="12" letter-spacing="2.6" fill="#5A49D6">{escape_html(label.upper())}</text>
  <text x="34" y="70" font-family="{latin}" font-size="24" font-weight="600" fill="#211C3A">{escape_html(host)}</text>
  <text x="34" y="92" font-family="{latin}" font-size="12" fill="#6E678A">checked by hand · v{escape_html(version_label)}</text>
  <text x="522" y="70" text-anchor="end" font-family="{latin}" font-size="20" fill="#5A49D6">✓✓</text>
</svg>
"""


def motion(svg: str) -> str:
    """The same drawing with every SMIL animation removed.

    `<picture>` picks this file when the reader asks for less motion, because a
    media query cannot reach the animation inside an SVG loaded by `<img>`.
    """
    return re.sub(r"<animate\b[^>]*/>", "", svg)


def write_assets(root: Path) -> tuple[Path, Path]:
    tokens, project = load(root)
    markup = (("banner.svg", banner_svg(root, tokens, project)), ("social.svg", social_svg(root, tokens, project)))
    for name, svg in markup:
        try:
            ET.fromstring(svg)
        except ET.ParseError as error:
            raise SystemExit(f"{name} is not well-formed XML: {error}") from error
    folder = root / str(tokens["assets"]["banner"])  # type: ignore[index]
    folder = folder.parent
    folder.mkdir(parents=True, exist_ok=True)
    for name, svg in markup:
        (folder / name).write_text(svg, encoding="utf-8", newline="\n")
    (folder / "banner-static.svg").write_text(motion(markup[0][1]), encoding="utf-8", newline="\n")
    card = live_card_svg(root, tokens, project)
    if card:
        try:
            ET.fromstring(card)
        except ET.ParseError as error:
            raise SystemExit(f"live.svg is not well-formed XML: {error}") from error
        (folder / "live.svg").write_text(card, encoding="utf-8", newline="\n")
    return folder / "banner.svg", folder / "social.svg"


SITE_TEMPLATE = """<!doctype html>
<html lang="{html_lang}" dir="{dir}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="{favicon}">
<meta name="description" content="{description}">
<meta name="theme-color" content="{ink}">
<meta name="color-scheme" content="dark light">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{title}">
<meta property="og:title" content="{og_title}">
<meta property="og:description" content="{description}">
{og_url}{og_image}<meta name="twitter:card" content="summary_large_image">
<link rel="alternate" hreflang="en" href="{en_href}">
<link rel="alternate" hreflang="fa" href="{fa_href}">
<title>{title}</title>
<style>
  :root {{
    --ink: {ink};
    --paper: {paper};
    --signal: {signal};
    --muted: {muted};
    --on-signal: {ink};
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: var(--ink);
    color: var(--paper);
    font-family: {body_font};
    line-height: 1.6;
  }}
  main {{ width: min(880px, calc(100% - 48px)); margin: 0 auto; padding: 40px 0 72px; }}
  .lang {{ display: flex; flex-wrap: wrap; gap: 8px; justify-content: flex-end; margin: 0 0 24px; font-size: 0.9rem; color: var(--muted); }}
  .lang a {{ text-decoration: none; }}
  .lang [aria-current="page"] {{ color: var(--paper); font-weight: 600; }}
  img.banner {{ display: block; width: 100%; height: auto; border-radius: 14px; }}
  h1 {{ margin: 40px 0 8px; font-size: clamp(2.2rem, 7vw, 4rem); line-height: 1.05; letter-spacing: -0.02em; }}
  h1 span {{ color: var(--signal); }}
  .tag {{ margin: 0 0 28px; color: var(--muted); font-size: 1.05rem; }}
  .defs {{ display: grid; gap: 18px; margin: 0 0 40px; }}
  .defs p {{ margin: 0; }}
  h2 {{ margin: 0 0 14px; font-size: 0.8rem; letter-spacing: 0.14em; text-transform: uppercase; color: var(--muted); font-weight: 600; }}
  .swatches {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin: 0 0 44px; }}
  .swatch {{ border: 1px solid rgb(247 247 247 / 12%); border-radius: 10px; overflow: hidden; }}
  .swatch .chip {{ height: 72px; }}
  .swatch .meta {{ padding: 9px 11px; font-size: 0.78rem; color: var(--muted); }}
  .swatch .meta b {{ display: block; color: var(--paper); font-weight: 600; }}
  footer {{ border-top: 1px solid rgb(247 247 247 / 12%); padding-top: 22px; display: flex; flex-wrap: wrap; gap: 10px 22px; font-size: 0.92rem; }}
  a {{ color: var(--signal); text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  a:focus-visible {{ outline: 2px solid var(--signal); outline-offset: 4px; border-radius: 4px; text-decoration: underline; }}
  .skip {{ position: absolute; left: -9999px; top: 12px; background: var(--signal); color: var(--on-signal); padding: 10px 14px; border-radius: 8px; font-weight: 600; }}
  .skip:focus-visible {{ left: 12px; }}
  .version {{ color: var(--muted); }}
  @media (max-width: 560px) {{ .swatches {{ grid-template-columns: repeat(2, 1fr); }} }}
  @media (prefers-color-scheme: light) {{
    :root {{ --ink: {paper}; --paper: {ink}; --muted: #4C5B5F; }}
    .swatch, footer {{ border-color: rgb(2 8 10 / 14%); }}
    .skip {{ --on-signal: {ink}; }}
  }}
</style>
</head>
<body>
<a class="skip" href="#content">{skip}</a>
<main id="content">
  <nav class="lang" aria-label="{lang_label}">{lang_nav}</nav>
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="{base}brand/banner-static.svg">
    <img class="banner" src="{base}brand/banner.svg" alt="{title} banner">
  </picture>
  <h1 aria-label="{title}">{lead}<span>{accent}</span></h1>
  <p class="tag">{tagline}</p>
  <div class="defs">
    <p>{definition}</p>
  </div>
  <h2>{palette_label}</h2>
  <div class="swatches">
{swatches}
  </div>
  <footer>
{links}
    <span class="version">v{version}</span>
  </footer>
</main>
</body>
</html>
"""


def site_page(root: Path, lang: str = "en") -> str:
    """The showcase page in one language, built from the tokens.

    English is docs/index.html and Persian is docs/fa/index.html: each page
    carries one language, its own direction and a link to its mirror.
    """
    tokens, project = load(root)
    palette = tokens["palette"]
    voice = project["voice"]
    wordmark = project["wordmark"]
    fa = lang == "fa"
    base = "../" if fa else ""
    swatches = "\n".join(
        '    <div class="swatch"><div class="chip" style="background:{hex}"></div>'
        '<div class="meta"><b>{name}</b>{hex}</div></div>'.format(
            hex=palette[key]["hex"], name=key
        )
        for key in ("ink", "paper", "signal", "muted")
    )
    home = str(project.get("home", "")).rstrip("/")
    links = ""
    if home:
        rows = (
            ("", "GitHub repository", "مخزن در گیت‌هاب"),
            ("/blob/main/README.md", "README", "ریدمی"),
            ("/blob/main/README.fa.md", "README (فارسی)", "README (English)"),
            ("/blob/main/docs/FAQ.md", "FAQ", "پرسش‌های متداول"),
            ("/blob/main/LICENSE", "MIT license", "مجوز MIT"),
        )
        links = "\n".join(
            f'    <a href="{escape_html(home + path)}">{label_fa if fa else label_en}</a>'
            for path, label_en, label_fa in rows
        )
    support = str(project.get("support", "")).strip()
    if support:
        slug = support.rstrip("/").rsplit("/", 1)[-1]
        sticker = (
            "https://img.buymeacoffee.com/button-api/?text=Buy%20me%20a%20coffee&emoji=%E2%98%95"
            f"&slug={escape_html(slug)}&button_colour=23D4D4&font_colour=02080A"
            "&font_family=Poppins&outline_colour=02080A&coffee_colour=ffffff"
        )
        alt = "حمایت با خرید یک قهوه" if fa else "Buy me a coffee"
        line = (
            f'    <a class="support" href="{escape_html(support)}">'
            f'<img src="{sticker}" alt="{alt}" height="36"></a>'
        )
        links = f"{links}\n{line}" if links else line
    favicon = (
        "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
        f"%3Crect width='32' height='32' rx='8' fill='%23{str(palette['ink']['hex']).lstrip('#')}'/%3E"
        f"%3Ctext x='16' y='23' font-size='19' font-weight='700' text-anchor='middle' "
        f"fill='%23{str(palette['signal']['hex']).lstrip('#')}'%3ER%3C/text%3E%3C/svg%3E"
    )
    card = root / "docs" / "brand" / "social.png"
    og_image = ""
    if card.is_file():
        where = f"{home}/raw/main/docs/brand/social.png" if home else f"{base}brand/social.png"
        og_image = f'<meta property="og:image" content="{escape_html(where)}">\n'
    site = str(project.get("site", "")).rstrip("/")
    og_url = ""
    if site:
        og_url = f'<meta property="og:url" content="{escape_html(site + ("/fa/" if fa else "/"))}">\n'
    if site:
        en_href, fa_href = f"{site}/", f"{site}/fa/"
    else:
        en_href, fa_href = ("../", "../fa/") if fa else ("index.html", "fa/")
    if fa:
        title = f"{wordmark['lead']} {wordmark['accent']} · {voice['subtitle_fa']}"
        tagline = str(voice["subtitle_fa"])
        definition = str(voice["definition_fa"])
        lang_nav = (
            '<a href="../" hreflang="en" lang="en">English</a>'
            ' <span aria-hidden="true">·</span> <span aria-current="page">فارسی</span>'
        )
    else:
        title = f"{wordmark['lead']} {wordmark['accent']} · {voice['banner_en']}"
        tagline = str(voice["banner_en"])
        definition = str(voice["definition_en"])
        lang_nav = (
            '<span aria-current="page">English</span> <span aria-hidden="true">·</span>'
            ' <a href="fa/" hreflang="fa" lang="fa">فارسی</a>'
        )
    return SITE_TEMPLATE.format(
        favicon=favicon,
        html_lang="fa" if fa else "en",
        dir="rtl" if fa else "ltr",
        title=escape_html(title),
        description=escape_html(definition),
        og_title=escape_html(title),
        og_url=og_url,
        og_image=og_image,
        en_href=escape_html(en_href),
        fa_href=escape_html(fa_href),
        lead=escape_html(str(wordmark["lead"])),
        accent=escape_html(str(wordmark["accent"])),
        skip="پرش به محتوای اصلی" if fa else "Skip to content",
        lang_label="زبان" if fa else "Language",
        lang_nav=lang_nav,
        base=base,
        tagline=escape_html(tagline),
        definition=escape_html(definition),
        palette_label="پالت" if fa else "Palette",
        swatches=swatches,
        links=links,
        ink=palette["ink"]["hex"],
        paper=palette["paper"]["hex"],
        signal=palette["signal"]["hex"],
        muted=palette["muted"]["hex"],
        body_font=", ".join(tokens["font"]["fa"]) if fa else ", ".join(tokens["font"]["latin"]),
        version=version(root, tokens),
    )


def rasterise(svg_path: Path, png_path: Path, width: int, height: int, scale: float) -> None:  # pragma: no cover
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise SystemExit("rasterise needs playwright: pip install playwright && playwright install chromium") from None
    html = (
        "<!doctype html><meta charset='utf-8'>"
        "<style>html,body{margin:0;background:transparent}"
        f"img{{display:block;width:{width}px;height:{height}px}}</style>"
        f"<img src='{svg_path.name}'>"
    )
    with tempfile.TemporaryDirectory() as folder:
        page_path = Path(folder) / "page.html"
        page_path.write_text(html, encoding="utf-8")
        (Path(folder) / svg_path.name).write_bytes(svg_path.read_bytes())
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=scale)
            page.goto(page_path.as_uri())
            page.screenshot(path=str(png_path), omit_background=True)
            browser.close()


def main(argv: list[str] | None = None) -> int:  # pragma: no cover  (the suite runs it as a process)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(HERE.parent), help="repository that holds palette/ and VERSION")
    parser.add_argument("--png", metavar="PATH", help="also write a preview PNG of the banner")
    parser.add_argument("--social", metavar="PATH", help="also write a preview PNG of the link card")
    parser.add_argument("--site", action="store_true", help="write both showcase pages for GitHub Pages")
    parser.add_argument("--site-check", action="store_true", help="exit 1 if either showcase page is stale")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if args.site or args.site_check:
        pages = {
            root / "docs" / "index.html": site_page(root, "en"),
            root / "docs" / "fa" / "index.html": site_page(root, "fa"),
        }
        if args.site_check:
            stale = [
                target for target, page in pages.items()
                if (target.read_text(encoding="utf-8") if target.exists() else "") != page
            ]
            if stale:
                for target in stale:
                    print(f"{target.relative_to(root)} is stale; run python palette/brand.py --site")
                return 1
            print("both showcase pages match the tokens")
            return 0
        for target, page in pages.items():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(page, encoding="utf-8", newline="\n")
            print(f"wrote {target.relative_to(root)}")
        return 0
    banner, social = write_assets(root)
    print(f"wrote {banner.relative_to(root)}")
    if args.png:
        rasterise(banner, Path(args.png), *BANNER, 2)
        print(f"wrote {args.png}")
    if args.social:
        rasterise(social, Path(args.social), *SOCIAL, 1)
        print(f"wrote {args.social}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
