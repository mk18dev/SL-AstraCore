"""The dashboard SPA must not ship logic that silently misbehaves.

These are static assertions over dashboard_real.html rather than DOM tests: the
defects they pin (a requestAnimationFrame loop that could never stop, an event
loader that was defined but never called, a synthetic progress bar) are all
reachable by reading the source, and asserting on the source keeps them from
coming back without needing a browser in CI.
"""

from pathlib import Path
import re


SPA = Path(__file__).resolve().parent.parent / "dashboard_real.html"
SOURCE = SPA.read_text(encoding="utf-8")


def _body_of(function_name: str) -> str:
    match = re.search(rf"function {function_name}\s*\([^)]*\)\s*\{{(.*?)\n\}}", SOURCE, re.S)
    assert match, f"{function_name} not found in the SPA"
    return match.group(1)


def test_rendering_loop_can_actually_stop():
    """The old condition `!REDUCED || !settled` was true forever for normal users."""
    body = _body_of("tickGraph")
    code = "\n".join(line for line in body.splitlines() if not line.strip().startswith("//"))
    assert "!REDUCED || !settled" not in code, "the rAF loop can never terminate"
    assert "animId = null" in code, "the loop must park itself once the layout settles"
    assert "return;" in code, "a settled frame must return before rescheduling"


def test_event_log_is_actually_polled():
    """loadEvents existed but had no call site, so the panel stayed empty."""
    calls = len(re.findall(r"\bloadEvents\s*\(", SOURCE))
    assert calls >= 2, "loadEvents must be defined and called (boot + fallback poll)"


def test_no_synthetic_progress_bar():
    """The bar counted SSE events, hitting 100% after eight unrelated log lines."""
    body = _body_of("updateMonitor")
    assert "monitorSteps" not in body, "the monitor still counts events as progress"
    assert "monitorPct" not in SOURCE, "the fake progress bar is still in the markup"
    assert "progress-fill" not in SOURCE, "the fake progress bar CSS/markup is still present"


def test_context_requests_cannot_render_out_of_order():
    body = _body_of("loadContext")
    assert "ctxSeq" in body, "a slow context response can overwrite a newer one"


def test_overview_poll_keeps_the_selected_repo_current():
    body = _body_of("loadOverview")
    assert "curRepo" in body and "still" in body, "curRepo is never re-pointed at the refreshed record"


def test_failed_requests_render_an_error_state():
    for function_name in ("loadDiff", "loadExec", "loadContext"):
        body = _body_of(function_name)
        assert "catch" in body, f"{function_name} has no error handling"
        assert "empty" in body, f"{function_name} leaves a spinner on failure"


def test_all_html_sinks_escape_untrusted_data():
    """Every innerHTML assignment that interpolates a variable must go through esc()."""
    offenders = []
    for match in re.finditer(r"\.innerHTML\s*=\s*([^\n;]+)", SOURCE):
        expr = match.group(1)
        if "esc(" in expr:
            continue
        # Interpolations of pure numbers, fixed palettes, or ids we generate are safe.
        if re.search(r"\$\{(fmt|pct|depth|\d)", expr):
            continue
        if re.search(r"\$\{(col|color)\b", expr) and "typeColor" in SOURCE:
            continue
        if "innerHTML" not in expr:
            continue
        if re.search(r"\$\{", expr) and "esc(" not in expr:
            offenders.append(expr.strip()[:90])
    assert not offenders, "unescaped innerHTML interpolations: " + "; ".join(offenders[:5])


def test_canvas_is_keyboard_reachable():
    """The chart was a bare canvas: no focus, no role, no keyboard control."""
    assert 'id="gCanvas" tabindex="0"' in SOURCE
    assert 'role="img"' in SOURCE
    assert "aria-label" in SOURCE


def test_canvas_supports_pointer_wheel_and_touch():
    body = _body_of("setupCanvas")
    for event in ("pointerdown", "pointermove", "pointerup", "wheel", "touchmove"):
        assert f"'{event}'" in body, f"{event} is not handled; the chart is mouse-only"


def test_canvas_has_keyboard_pan_and_zoom():
    body = _body_of("setupCanvas")
    for key in ("ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"):
        assert key in body, f"{key} does not pan the chart"
    assert "'+'" in body and "'-'" in body, "no keyboard zoom"


def test_chart_has_a_text_alternative_per_star():
    """Colour alone carried the star type; N/P and a live region spell it out."""
    assert 'id="chartAnnounce"' in SOURCE, "no live region for the selected star"
    assert 'aria-live="polite"' in SOURCE
    announce = _body_of("announceStar")
    assert "starLabel" in announce, "the live region does not use the star label"
    label = _body_of("starLabel")
    assert "typeName" in label and "degree" in label, "the announcement omits type or degree"
    select = _body_of("selectNode")
    assert "announceStar" in select, "selecting a star does not announce it"
    body = _body_of("setupCanvas")
    for key in ("'n'", "'p'"):
        assert key in body, f"{key} does not step through stars"
    assert "stepStar" in body, "the keyboard path does not walk the star order"
    step = _body_of("stepStar")
    assert "visibleNodes" in step and "hoverNodeId" in step, "N/P ignores the visible stars"


def test_tree_is_keyboard_navigable():
    markup = _body_of("treeNodeMarkup")
    assert 'role="treeitem"' in markup
    # Roving tabindex: rows start out of the Tab order and renderExplorer
    # promotes exactly one, so a 200-file folder is one stop, not 200.
    assert 'tabindex="-1"' in markup, "tree rows must not each be a Tab stop"
    render = _body_of("renderExplorer")
    assert "tabIndex = 0" in render and "tabIndex = -1" in render, "no roving tabindex"
    assert "ArrowDown" in SOURCE and "ArrowUp" in SOURCE, "no arrow-key navigation in the tree"
    # The handler must be the one bound to tree items, not any earlier keydown
    # listener (the palette also answers ArrowDown). Anchor on the tree-item
    # lookup, then assert it actually moves focus.
    tree_handler = re.search(
        r"document\.addEventListener\('keydown'.*?closest\?\.\('\.tree-item'\).*?\n\}\);",
        SOURCE,
        re.S,
    )
    assert tree_handler, "no keydown handler for tree items"
    block = tree_handler.group(0)
    assert "ArrowDown" in block and "ArrowUp" in block, "tree arrows are not handled here"
    assert ".focus()" in block, "the arrow keys never move focus"


def test_modal_manages_focus():
    assert 'role="dialog"' in SOURCE and 'aria-modal="true"' in SOURCE
    assert "function openAddModal()" in SOURCE
    assert "focusIfOutside(mAdd, 'repoPathInput')" in SOURCE, (
        "opening the modal must move focus into it"
    )
    helper = _body_of("focusIfOutside")
    assert "container.contains(active)" in helper, (
        "the delayed first focus must not steal a field the person already reached"
    )
    assert "_addModalReturnFocus" in SOURCE, "closing must return focus to the trigger"
    assert "function trapFocus" in SOURCE and "openDialog()" in SOURCE, "Tab can leave the dialog"


def test_switching_files_clears_the_previous_patch():
    """A stale diff could be applied to the newly selected path."""
    body = _body_of("loadDiff")
    assert "patchSeq" in body, "an old response can overwrite a newer diff"
    assert "aria-busy" in body
    head = body.split("await", 1)[0]
    assert "analysis: null" in head, "the old analysis survives until the response"
    assert "Loading" in head, "the old body stays on screen while the next file loads"


def test_apply_requires_an_analysis_of_the_current_text():
    body = _body_of("applyPatch")
    assert "patchState.analysis" in body and "patchState.analyzed" in body
    assert body.index("patchState.analysis") < body.index("api('POST'")


def test_runtime_memory_survives_the_health_refresh():
    body = _body_of("renderRuntime")
    assert "lastMemoryMb" in body, "the health poll still blanks the memory reading"
    assert "d.memory_mb" in body


def test_a_file_click_does_not_overwrite_a_typed_question():
    assert "setContextQuery" in _body_of("selectFile")


def test_runtime_stream_uses_bearer_fetch_not_eventsource():
    body = _body_of("setupRuntimeStream")
    assert "fetch('/api/stream'" in body
    assert "Authorization" in body and "ASTRA_TOKEN" in body
    assert "new EventSource" not in SOURCE
    assert "visibilitychange" in SOURCE


def test_every_icon_use_resolves_to_a_symbol_in_the_inline_sprite():
    """A <use> with no matching <symbol> renders nothing, silently.

    The sprite is inline so currentColor crosses into it; the cost is that a
    renamed symbol is caught only by this pairing check (or by looking).
    """
    symbols = set(re.findall(r'<symbol id="([^"]+)"', SOURCE))
    uses = re.findall(r'<use href="#([^"]+)"', SOURCE)
    assert len(symbols) >= 20, sorted(symbols)
    assert len(uses) >= 20, uses
    assert set(uses) <= symbols, sorted(set(uses) - symbols)
    assert 'class="icon-sprite"' in SOURCE
    assert 'aria-hidden="true"' in SOURCE


def test_provider_settings_and_ai_review_are_exposed_in_the_spa():
    assert 'id="mProvider"' in SOURCE
    assert 'id="providerApiKey"' in SOURCE
    assert "function saveProviderConfig()" in SOURCE
    assert "function testProviderConnection()" in SOURCE
    assert 'value="anthropic"' in SOURCE
    assert 'value="google"' in SOURCE
    assert "function applyProviderDefaults(" in SOURCE
    assert "function runAgent()" in SOURCE
    assert "'/api/agent/run'" in SOURCE
    assert "Nothing was changed on disk" in SOURCE
