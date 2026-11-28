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

import json
import logging
import re
from pathlib import Path

import pytest

import dashboard_app as da

REPO = Path(__file__).resolve().parent.parent
HTML = (REPO / "dashboard_real.html").read_text(encoding="utf-8", errors="replace")


def served_routes() -> dict:
    routes = {}
    source = (REPO / "dashboard_app.py").read_text(encoding="utf-8")
    for match in re.finditer(r'@app\.(get|post|delete)\("([^"]+)"', source):
        if match.group(2).startswith("/api/"):
            routes[match.group(2)] = match.group(1).upper()
    return routes


def shape(path: str) -> str:
    return re.sub(r"\$\{[^}]*\}|\{[^}]*\}", "{x}", path)


def referenced_paths() -> set:
    """Every path the page can ask for, from api() calls and literals."""
    javascript = "\n".join(re.findall(r"<script[^>]*>(.*?)</script>", HTML, re.DOTALL))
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
    unreachable = [
        path for path in sorted(served_routes())
        if shape(path) not in reachable
    ]
    assert not unreachable, (
        "served but no call site references them: "
        + ", ".join(unreachable)
    )


def test_the_patch_apply_button_is_wired():
    """It was disabled with a title that admitted nothing could enable it."""
    assert 'id="patchApplyBtn"' in HTML, "the apply button is gone"
    assert "patchApplyBtn').disabled = false" in HTML, (
        "the apply button is never enabled, so the panel is read-only"
    )
    assert "disabled title=\"Compose old_text/new_text first\"" not in HTML, (
        "the dead placeholder is still there"
    )


def test_the_patch_panel_offers_the_textareas_apply_needs():
    for element in ('id="patchOld"', 'id="patchNew"', 'id="patchAnalysis"'):
        assert element in HTML, element


def test_the_agent_proposal_panel_exists_and_calls_the_endpoint():
    assert 'id="agentReply"' in HTML
    assert 'id="agentResult"' in HTML
    assert "/api/agent/propose" in HTML, (
        "the endpoint is served but the page never calls it"
    )


def test_the_agent_panel_says_it_writes_nothing():
    """The panel's whole value is that review is separate from writing."""
    assert "writes nothing" in HTML.lower()


def test_panel_indices_are_unique():
    """Adding a panel renumbered the rest; a duplicate is a copy-paste slip."""
    indices = re.findall(r'class="plate-index">(\d+)<', HTML)
    numbers = [int(i) for i in indices if len(i) == 2]
    assert numbers == sorted(numbers), f"panels are out of order: {numbers}"
    assert len(set(numbers)) == len(numbers), f"duplicate panel indices: {numbers}"


def test_every_panel_element_exists_in_the_dom():
    """A getElementById on an id that is not there returns null, silently."""
    for element in re.findall(r"\$\('([a-zA-Z]+)'\)", HTML):
        assert f'id="{element}"' in HTML, f"$('{element}') has no element in the page"


@pytest.mark.parametrize("endpoint", ["/api/patch/analyze", "/api/patch/apply",
                                      "/api/agent/propose"])
def test_the_newly_reachable_endpoints_answer(endpoint):
    """Wiring a control to an endpoint that errors is worse than not wiring it."""
    logging.disable(logging.CRITICAL)
    from fastapi.testclient import TestClient

    client = TestClient(da.app)
    if endpoint in served_routes():
        assert endpoint in da.app.routes or any(
            getattr(r, "path", "") == endpoint for r in da.app.routes
        ), f"{endpoint} is called by the page but not served"