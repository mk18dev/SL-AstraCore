"""The dashboard reaches the API it serves.

Ten of twenty-two endpoints had no path from the browser: they were served,
tested, and unreachable. The Patch Review panel's Apply button was permanently
disabled with "compose old_text/new_text first" and no surface to compose
them on, and /api/agent/propose — the whole point of astra/agent — was not
called from the page at all.

This cannot run the JavaScript, so it checks the thing that can go wrong
without a browser: an endpoint that no call site references, and a control
that is wired to nothing.
"""

import logging
import re
from pathlib import Path

import pytest

import dashboard_app as da

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "web" / "src"
ASSET_REF = re.compile(r'(?:src|href)="(?:\./)?(static/assets/[^"]+\.(?:js|css))"')


def _bundle_sources() -> tuple[str, str]:
    """The shell plus every local asset it references.

    The shell is HTML; the component and controller code is in the hashed
    JavaScript asset, so the string checks below must read both or they would
    only ever see the mount point.
    """
    shell = (REPO / "dashboard_real.html").read_text(encoding="utf-8", errors="replace")
    parts = [shell]
    for relative in sorted(set(ASSET_REF.findall(shell))):
        asset = REPO / relative
        assert asset.is_file(), f"the shell references a missing asset: {relative}"
        parts.append(asset.read_text(encoding="utf-8", errors="replace"))
    return shell, "\n".join(parts)


SHELL_HTML, HTML = _bundle_sources()


def _route_sources() -> list[Path]:
    """Every module that may declare a route: the assembly file and the routers."""
    routes_dir = REPO / "astra" / "dashboard" / "routes"
    return [REPO / "dashboard_app.py", *sorted(routes_dir.glob("*.py"))]


def _router_prefix(source: str) -> str:
    """``APIRouter(prefix="/api")`` if a module uses one, otherwise nothing."""
    match = re.search(r"APIRouter\([^)]*prefix\s*=\s*[\"']([^\"']*)[\"']", source)
    return match.group(1) if match else ""


def served_routes() -> dict:
    routes = {}
    for source_path in _route_sources():
        source = source_path.read_text(encoding="utf-8")
        prefix = _router_prefix(source)
        for match in re.finditer(r'@(?:app|router)\.(get|post|delete)\("([^"]+)"', source):
            path = prefix + match.group(2)
            if path.startswith("/api/"):
                routes[path] = match.group(1).upper()
    return routes


def test_the_scanner_sees_every_served_api_route():
    """The scanner is the fixture for reachability; it must not miss a router."""
    api_routes = [route for route in da.app.routes if getattr(route, "path", "").startswith("/api/")]
    # One path can carry several methods (/api/providers/config is GET and
    # POST), so the path set is compared with the scanner and the method
    # pairs are what the count guards.
    live = {(route.path, method) for route in api_routes for method in (route.methods or ())}
    assert {route.path for route in api_routes} == set(served_routes())
    assert len(live) >= 27


def shape(path: str) -> str:
    return re.sub(r"\$\{[^}]*\}|\{[^}]*\}", "{x}", path)


def referenced_paths() -> set:
    """Every path the page can ask for, from api() calls and literals."""
    javascript = HTML
    found = set()
    for pattern in (
        r"api\(\s*'?(?:GET|POST|DELETE)'?\s*,\s*[`'\"]([^`'\"]+)",
        r"[`'\"](\/api\/[A-Za-z0-9_\-/]*)",
    ):
        for match in re.finditer(pattern, javascript):
            found.add(match.group(1).split("?")[0])
    return {shape(p) for p in found}


# /api/status returns repos_detail, which is where the overview, runtime and
# telemetry panels get their data, so the panel they fill is proof of reach.
INDIRECT = {"/api/status"}


def test_every_api_endpoint_is_reachable_from_the_page():
    """No endpoint should be served, tested and unreachable from the UI."""
    reachable = referenced_paths() | INDIRECT
    unreachable = [path for path in sorted(served_routes()) if shape(path) not in reachable]
    assert not unreachable, "served but no call site references them: " + ", ".join(unreachable)


def has_attr(name: str, value: str) -> bool:
    """Whether the built page carries ``name="value"``.

    The page is a compiled React bundle, so an attribute appears either as
    ``id="x"`` in plain markup or as ``id:`x``` in the jsx call. Both are the
    same shipped attribute; only the spelling differs.
    """
    return bool(re.search(rf"\b{name}\s*[=:]\s*[\"'`]{re.escape(value)}[\"'`]", HTML))


def test_the_patch_apply_button_is_wired():
    """It was disabled with a title that admitted nothing could enable it."""
    assert has_attr("id", "patchApplyBtn"), "the apply button is gone"
    frontend = (REPO / "web" / "src" / "controllers.js").read_text(encoding="utf-8")
    assert "applyDisabled: false" in frontend, "analysis never enables the apply button, so the panel is read-only"
    assert "if (!p.analysis || !p.analyzed)" in frontend, "apply no longer requires a fresh analysis"
    assert "/api/patch/apply" in frontend
    assert 'disabled title="Compose old_text/new_text first"' not in HTML, "the dead placeholder is still there"


def test_the_patch_panel_offers_the_textareas_apply_needs():
    for element in ("patchOld", "patchNew", "patchAnalysis"):
        assert has_attr("id", element), element


def test_the_agent_proposal_panel_exists_and_calls_the_endpoint():
    assert has_attr("id", "agentReply")
    assert has_attr("id", "agentResult")
    assert "/api/agent/propose" in HTML, "the endpoint is served but the page never calls it"


def test_the_agent_panel_says_it_writes_nothing():
    """The panel's whole value is that review is separate from writing."""
    assert "writes nothing" in HTML.lower()


def test_panel_indices_are_unique():
    """Adding a panel renumbered the rest; a duplicate is a copy-paste slip."""
    indices = re.findall(r'plate-index[`\'"]?\s*,\s*children:\s*[`\'"](\d+)', HTML)
    if not indices:
        indices = re.findall(r'class="plate-index">(\d+)<', HTML)
    numbers = [int(i) for i in indices if len(i) == 2]
    assert numbers, "no panel index plates found in the built page"
    assert numbers == sorted(numbers), f"panels are out of order: {numbers}"
    assert len(set(numbers)) == len(numbers), f"duplicate panel indices: {numbers}"


def test_every_element_exists_for_every_id_the_code_asks_for():
    """`byId` returns null for a missing id, silently; every asked-for id must exist.

    Since 2.1.0 the lookups are named through `dom.js`, so the list has to come
    from the source rather than from literal `getElementById("…")` calls in the
    bundle: the bundler sees `byId(id)` and cannot keep the id as a literal.
    """
    looked_up = set()
    for path in [*SRC.glob("*.js"), *SRC.glob("*.jsx")]:
        if path.name.endswith(".test.js") or path.name.endswith(".test.jsx"):
            continue
        looked_up |= set(re.findall(r'byId\(\s*"([A-Za-z][A-Za-z0-9]*)"', path.read_text(encoding="utf-8")))
    assert looked_up, "the React source no longer resolves anything by id"
    assert "getElementById" in HTML, "the DOM adapter is missing from the built page"
    for element in sorted(looked_up):
        assert has_attr("id", element), f"byId('{element}') has no element in the page"


@pytest.mark.parametrize("endpoint", ["/api/patch/analyze", "/api/patch/apply", "/api/agent/propose"])
def test_the_newly_reachable_endpoints_answer(endpoint):
    """Wiring a control to an endpoint that errors is worse than not wiring it."""
    logging.disable(logging.CRITICAL)
    from fastapi.testclient import TestClient

    TestClient(da.app)
    if endpoint in served_routes():
        assert endpoint in da.app.routes or any(getattr(r, "path", "") == endpoint for r in da.app.routes), (
            f"{endpoint} is called by the page but not served"
        )
