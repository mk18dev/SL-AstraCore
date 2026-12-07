"""The React dashboard must not ship logic that silently misbehaves.

These are static assertions over the front-end source (``web/src``) rather than
DOM tests. The defects they pin — a requestAnimationFrame loop that could never
stop, an event loader defined but never called, unescaped HTML sinks — are all
reachable by reading the source, and asserting on the source keeps them from
coming back without needing a browser in CI. The browser suite
(``test_ui_browser.py``) is what proves the rendered DOM still matches.

The dashboard was a 3,283-line single file. It is now a Vite + React app whose
build is still committed as one self-contained ``dashboard_real.html``; the
ids, roles and data attributes the browser tests use are unchanged.
"""

from pathlib import Path
import re


ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "web" / "src"


def _read(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


APP = "\n".join(
    path.read_text(encoding="utf-8") for path in sorted(SRC.glob("*.jsx")) if not path.name.endswith(".test.jsx")
)
CONTROLLERS = _read("controllers.js")
CHART = _read("chart.js")
STORE = _read("store.js")
CSS = _read("styles.css")
API = _read("api.js")
SOURCE = "\n".join((APP, CONTROLLERS, CHART, STORE, API))


def _function_body(source: str, name: str) -> str:
    """The body of a top-level ``function name(...)`` or ``const name = (...)``.

    Braces are counted rather than matched with a regex, because the code uses
    template literals and object literals that a non-greedy pattern would cut.
    """
    match = re.search(rf"(?:export\s+)?(?:async\s+)?function {name}\s*\([^)]*\)\s*\{{", source)
    if not match:
        match = re.search(rf"(?:export\s+)?const {name}\s*=\s*(?:async\s*)?\([^)]*\)\s*=>\s*\{{", source)
    assert match, f"{name} not found in the front-end source"
    start = match.end()
    depth = 1
    for index in range(start, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[start:index]
    raise AssertionError(f"unbalanced braces after {name}")


def test_rendering_loop_can_actually_stop():
    """The old condition `!REDUCED || !settled` was true forever for normal users."""
    body = _function_body(CHART, "tickGraph")
    code = "\n".join(line for line in body.splitlines() if not line.strip().startswith("//"))
    assert "!REDUCED || !settled" not in code, "the rAF loop can never terminate"
    assert "animId = null" in code, "the loop must park itself once the layout settles"
    assert "return;" in code, "a settled frame must return before rescheduling"


def test_event_log_is_actually_polled():
    """loadEvents must be called by boot and by the fallback poll."""
    calls = len(re.findall(r"\bloadEvents\s*\(", SOURCE))
    assert calls >= 2, "loadEvents must be defined and called (boot + fallback poll)"


def test_no_synthetic_progress_bar():
    """The bar counted SSE events, hitting 100% after eight unrelated log lines."""
    body = _function_body(CONTROLLERS, "updateMonitor")
    assert "monitorSteps" not in SOURCE
    assert "monitorPct" not in SOURCE
    assert "progress-fill" not in CSS
    assert "%" not in body, "the monitor still turns event counts into a percentage"


def test_context_requests_cannot_render_out_of_order():
    body = _function_body(CONTROLLERS, "loadContext")
    assert "ctxSeq" in body, "a slow context response can overwrite a newer one"
    assert body.index("ctxSeq") < body.index("api("), "the sequence check must guard the request"


def test_overview_poll_keeps_the_selected_repo_current():
    body = _function_body(CONTROLLERS, "loadOverview")
    assert "curRepo: nextRepo" in body, "curRepo is never re-pointed at the refreshed record"
    assert "still" in body, "the refreshed record is not looked up by path"


def test_failed_requests_render_an_error_state():
    for name in ("loadDiff", "loadExec", "loadContext"):
        body = _function_body(CONTROLLERS, name)
        assert "catch" in body, f"{name} has no error handling"
        assert "error" in body, f"{name} leaves a spinner on failure"
    # Each error state is rendered, not merely stored.
    assert 'className="empty"' in APP


def test_imperative_dom_access_lives_in_one_adapter():
    """React owns rendering; the few imperative escapes are auditable in one place.

    The single-file dashboard read the DOM from anywhere. The rewrite keeps that
    out of React and out of the controllers: `dom.js` is the only module besides
    the canvas engine that may name `document` or `window`, which is what lets
    the controller layer be reasoned about (and later tested) without a browser.
    """
    assert "document." not in CONTROLLERS, "the controller layer must not touch the DOM directly"
    assert "window." not in CONTROLLERS, "the controller layer must not touch globals directly"
    for path in sorted(SRC.glob("*.jsx")):
        if path.name.endswith(".test.jsx"):
            continue
        text = path.read_text(encoding="utf-8")
        assert "document." not in text, f"{path.name} bypasses dom.js for the DOM"
        assert "window." not in text, f"{path.name} bypasses dom.js for a global"
    assert "dom.js" in APP, "the adapter is not even imported"


def test_an_error_boundary_protects_the_shell():
    """A thrown render used to blank the page with no explanation."""
    boundary = _read("ErrorBoundary.jsx")
    assert "getDerivedStateFromError" in boundary
    assert "componentDidCatch" in boundary
    assert 'role="alert"' in boundary
    main = _read("main.jsx")
    assert "<ErrorBoundary>" in main, "the boundary must wrap the application"


def test_no_raw_html_injection():
    """React escapes text by construction; one dangerouslySetInnerHTML would undo it."""
    assert "dangerouslySetInnerHTML" not in SOURCE, (
        "raw HTML injection is back; every panel is JSX precisely so untrusted names are escaped"
    )
    assert "innerHTML" not in SOURCE, "an innerHTML sink survived the React port"


def test_canvas_is_keyboard_reachable():
    """The chart was a bare canvas: no focus, no role, no keyboard control."""
    assert 'id="gCanvas"' in APP
    assert "tabIndex={0}" in APP
    assert 'role="img"' in APP
    assert "aria-label" in APP


def _canvas_input() -> str:
    """Registration plus the handlers it points at.

    The canvas engine is split by concern (pointer, wheel, keyboard) rather than
    one monolithic setup function; the navigation contract spans both.
    """
    return "\n".join(
        _function_body(CHART, name)
        for name in ("setupCanvas", "onKeyDown", "onPointerDown", "onPointerMove", "onWheel", "onTouchMove")
    )


def test_canvas_supports_pointer_wheel_and_touch():
    body = _canvas_input()
    for event in ("pointerdown", "pointermove", "pointerup", "wheel", "touchmove"):
        assert f'"{event}"' in body, f"{event} is not handled; the chart is mouse-only"


def test_canvas_has_keyboard_pan_and_zoom():
    body = _canvas_input()
    for key in ("ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"):
        assert key in body, f"{key} does not pan the chart"
    assert '"+"' in body, "no keyboard zoom"
    assert '"-"' in body, "no keyboard zoom out"


def test_chart_has_a_text_alternative_per_star():
    """Colour alone carried the star type; N/P and a live region spell it out."""
    assert 'id="chartAnnounce"' in APP, "no live region for the selected star"
    assert 'aria-live="polite"' in APP
    announce = _function_body(CHART, "announceStar")
    assert "starLabel" in announce, "the live region does not use the star label"
    label = _function_body(CHART, "starLabel")
    assert "typeName" in label and "degree" in label, "the announcement omits type or degree"
    select = _function_body(CHART, "selectNode")
    assert "announceStar" in select, "selecting a star does not announce it"
    body = _canvas_input()
    for key in ('"n"', '"p"'):
        assert key in body, f"{key} does not step through stars"
    assert "stepStar" in body, "the keyboard path does not walk the star order"
    step = _function_body(CHART, "stepStar")
    assert "visibleNodes" in step and "hoverId" in step, "N/P ignores the visible stars"


def test_tree_is_keyboard_navigable():
    assert 'role="treeitem"' in APP
    # Roving tabindex: rows start out of the Tab order and exactly one is promoted.
    assert "tabIndex={row.path === current ? 0 : -1}" in APP, "tree rows must not each be a Tab stop"
    assert "buildRows" in APP and "focusPath" in APP, "no roving tabindex source"
    handler = _function_body(APP, "Explorer")
    assert '"ArrowDown"' in handler and '"ArrowUp"' in handler, "no arrow-key navigation in the tree"
    assert ".focus()" in handler, "the arrow keys never move focus"


def test_modal_manages_focus():
    assert 'role="dialog"' in APP and 'aria-modal="true"' in APP
    assert "function openAddModal()" in CONTROLLERS
    assert "focusIfOutside" in CONTROLLERS
    helper = _function_body(CONTROLLERS, "focusIfOutside")
    assert "container.contains(active)" in helper, (
        "the delayed first focus must not steal a field the person already reached"
    )
    assert "addReturnFocus" in CONTROLLERS, "closing must return focus to the trigger"
    assert "function trapFocus" in CONTROLLERS and "openDialog()" in APP, "Tab can leave the dialog"


def test_switching_files_clears_the_previous_patch():
    """A stale diff could be applied to the newly selected path."""
    body = _function_body(CONTROLLERS, "loadDiff")
    assert "patchSeq" in body, "an old response can overwrite a newer diff"
    assert "applyDisabled: true" in body, "the old Apply button stays enabled while loading"
    head = body.split("await", 1)[0]
    assert "analysis: null" in head, "the old analysis survives until the response"
    assert "Loading" in APP, "the old body stays on screen while the next file loads"


def test_apply_requires_an_analysis_of_the_current_text():
    body = _function_body(CONTROLLERS, "applyPatch")
    assert "p.analysis" in body and "p.analyzed" in body
    assert body.index("p.analysis") < body.index('api("POST", "/api/patch/apply"')


def test_runtime_memory_survives_the_health_refresh():
    body = _function_body(CONTROLLERS, "loadHealth")
    assert "memoryMb" in body, "the health poll still blanks the memory reading"
    assert "health.memory_mb" in body


def test_a_file_click_does_not_overwrite_a_typed_question():
    assert "setContextQuery(fileName(path))" in _function_body(CONTROLLERS, "selectFile")


def test_runtime_stream_uses_bearer_fetch_not_eventsource():
    body = _function_body(CONTROLLERS, "setupRuntimeStream")
    assert 'fetch("/api/stream"' in body
    assert "Authorization" in body and "getToken" in body
    assert "new EventSource" not in SOURCE
    assert "visibilitychange" in CONTROLLERS


def test_every_icon_use_resolves_to_a_symbol_in_the_inline_sprite():
    """A <use> with no matching <symbol> renders nothing, silently."""
    sprite = _function_body(APP, "Sprite")
    symbols = set(re.findall(r'"(i-[a-z-]+)":', APP))
    assert len(symbols) >= 20, sorted(symbols)
    assert 'className="icon-sprite"' in sprite
    assert 'aria-hidden="true"' in sprite

    used = set(re.findall(r'name="(i-[a-z-]+)"', APP))
    used |= {
        f"i-{slug}"
        for slug in re.findall(r"Icon name=\{`i-\$\{slug\}`\}", APP)
        for slug in ["context", "monitor", "patch", "proposal", "runtime", "telemetry", "signals"]
    }
    used |= set(re.findall(r'Icon name="(i-[a-z-]+)"', APP))
    assert len(used) >= 20, used
    assert used <= symbols, sorted(used - symbols)


def test_provider_settings_and_ai_review_are_exposed_in_the_spa():
    assert 'id="mProvider"' in APP
    assert 'id="providerApiKey"' in APP
    assert "function saveProviderConfig(" in CONTROLLERS
    assert "function testProviderConnection(" in CONTROLLERS
    assert 'value="anthropic"' in APP
    assert 'value="google"' in APP
    assert "function applyProviderDefaults(" in CONTROLLERS
    assert "function runAgent(" in CONTROLLERS
    assert '"/api/agent/run"' in CONTROLLERS
    assert "Nothing was changed on disk" in APP
