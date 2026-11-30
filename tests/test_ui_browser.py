"""The dashboard, driven by a real browser.

`TestClient` proves the routes answer; it cannot prove the page wires them up,
because the template's JavaScript never runs. This test starts a real uvicorn
process, drives Chromium, and asserts on what a person would see: the star
chart has pixels, the runtime panel reads the live parser registry, and a
context query renders a token count.

It is skipped unless Playwright is importable, so the ordinary test job does
not need a browser. CI runs it in its own job.
"""

from __future__ import annotations

import contextlib
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

playwright_api = pytest.importorskip(
    "playwright.sync_api", reason="playwright is not installed"
)

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "ui-browser-token"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_health(base: str, headers: dict[str, str], timeout: float = 60.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            request = urllib.request.Request(base + "/api/health", headers=headers)
            with urllib.request.urlopen(request, timeout=3) as response:
                if response.status == 200:
                    return True
        except (urllib.error.URLError, OSError):
            time.sleep(0.25)
    return False


@pytest.fixture(scope="module")
def live_server(tmp_path_factory):
    home = tmp_path_factory.mktemp("ui-browser-home")
    port = _free_port()
    env = dict(os.environ)
    env.update(
        ASTRA_HOME=str(home),
        ASTRA_TOKEN=TOKEN,
        PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), env.get("PYTHONPATH")])),
    )
    process = subprocess.Popen(
        [
            sys.executable, "-m", "uvicorn", "dashboard_app:app",
            "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning",
        ],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    base = f"http://127.0.0.1:{port}"
    headers = {"Authorization": f"Bearer {TOKEN}"}
    if not _wait_for_health(base, headers):
        process.terminate()
        with contextlib.suppress(Exception):
            output = process.stdout.read().decode("utf-8", "replace")[-2000:]
            pytest.fail(f"dashboard did not start:\n{output}")
        pytest.fail("dashboard did not start")
    try:
        yield base, headers
    finally:
        process.terminate()
        with contextlib.suppress(Exception):
            process.wait(timeout=15)


def _launch(browser_type):
    # A bundled Chromium is what CI installs. A developer machine can point at
    # an already-installed Chrome or Edge instead of downloading one.
    channel = os.environ.get("PLAYWRIGHT_CHANNEL") or None
    return browser_type.launch(headless=True, **({"channel": channel} if channel else {}))


def _register_and_wait(page, base: str, headers: dict[str, str]) -> dict:
    response = page.request.post(
        base + "/api/repos/add", headers=headers, data={"path": str(ROOT)}
    )
    assert response.ok, response.text()
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        status = page.request.get(base + "/api/status", headers=headers).json()
        for repo in status.get("repos_detail", []):
            if repo.get("status") == "active" and repo.get("nodes", 0) > 0:
                return repo
        page.wait_for_timeout(500)
    raise AssertionError("the repository never became active")


@pytest.mark.ui
def test_the_dashboard_renders_live_data_in_a_real_browser(live_server):
    base, headers = live_server
    console_errors: list[str] = []

    with playwright_api.sync_playwright() as playwright:
        browser = _launch(playwright.chromium)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on(
            "console",
            lambda message: console_errors.append(message.text)
            if message.type == "error"
            else None,
        )
        page.on("pageerror", lambda error: console_errors.append(str(error)))
        try:
            # The token lives in sessionStorage, so it has to be set on the
            # origin before the dashboard script runs.
            page.goto(base + "/docs")
            page.evaluate(
                "token => sessionStorage.setItem('astra.token', token)", TOKEN
            )
            page.goto(base)
            expect = playwright_api.expect
            expect(page.locator("#repoSelect")).to_be_visible(timeout=20000)

            repo = _register_and_wait(page, base, headers)

            page.reload()
            expect(page.locator("#repoSelect")).to_contain_text(
                repo["name"], timeout=30000
            )

            # The chart is canvas-only: a blank canvas still "exists", so the
            # assertion is on painted pixels.
            page.wait_for_function(
                """() => {
                    const canvas = document.getElementById('gCanvas');
                    if (!canvas || canvas.width < 10) return false;
                    const ctx = canvas.getContext('2d');
                    const { data } = ctx.getImageData(0, 0, canvas.width, canvas.height);
                    let lit = 0;
                    for (let i = 0; i < data.length; i += 4) {
                        if (data[i] + data[i + 1] + data[i + 2] > 90) lit += 1;
                        if (lit > 500) return true;
                    }
                    return false;
                }""",
                timeout=45000,
            )
            expect(page.locator("#runtimeGrid")).to_contain_text("Parsers")

            # The panel must show the numbers the API reports, not constants.
            status = page.request.get(base + "/api/status", headers=headers).json()
            languages = len(status["parsers"]["languages"])
            extensions = len(status["parsers"]["extensions"])
            runtime_text = page.locator("#runtimeGrid").inner_text()
            assert str(languages) in runtime_text
            assert str(extensions) in runtime_text

            page.fill("#ctxQuery", "how does patch apply validate an anchor")
            expect(page.locator("#ctxStats")).to_be_visible(timeout=60000)
            stats = page.locator("#ctxStats").inner_text().lower()
            assert "est. tokens" in stats
            assert "/ 8,000" in stats or "/ 8000" in stats

            # Relevance arrives on the ranker's own scale; the panel must show
            # a share of the pack, never "2827%".
            scores = page.eval_on_selector_all(
                ".tf-score", "els => els.map(e => e.textContent.trim())"
            )
            assert scores, "the context pack rendered no file rows"
            for score in scores:
                assert 0 <= int(score.rstrip("%")) <= 100, score

            page.screenshot(path=str(ROOT / "tests-output-dashboard.png"))
        finally:
            browser.close()

    assert console_errors == [], f"the page logged errors: {console_errors}"


TABS = [
    ("context", "tab-context"),
    ("monitor", "tab-monitor"),
    ("patch", "tab-patch"),
    ("proposal", "tab-proposal"),
    ("runtime", "tab-runtime"),
    ("telemetry", "tab-telemetry"),
    ("signals", "tab-signals"),
]


def _open_dashboard(page, base: str, name: str) -> None:
    page.goto(base + "/docs")
    page.evaluate("token => sessionStorage.setItem('astra.token', token)", TOKEN)
    page.goto(base)
    playwright_api.expect(page.locator("#repoSelect")).to_contain_text(
        name, timeout=30000
    )


@pytest.mark.ui
def test_the_workspace_switches_panels_without_clipping(live_server):
    """Every panel opens fully, and the layout never spills sideways.

    The page used to stack four panels in a 215px row, so the Proposal panel
    was sliced in half and the Context call to action sat below the fold. Those
    are visible defects, so the test measures the rendered boxes instead of
    trusting the markup.
    """
    base, headers = live_server
    out = ROOT / "ui-artifacts"
    out.mkdir(exist_ok=True)

    with playwright_api.sync_playwright() as playwright:
        browser = _launch(playwright.chromium)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors: list[str] = []
        page.on(
            "console",
            lambda message: errors.append(message.text)
            if message.type == "error"
            else None,
        )
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            repo = _register_and_wait(page, base, headers)
            _open_dashboard(page, base, repo["name"])
            page.wait_for_timeout(1500)

            # Exactly one panel is visible, and it fits inside the dock.
            for slug, pane_id in TABS:
                page.click(f"#tabbtn-{slug}")
                page.wait_for_timeout(200)
                layout = page.evaluate(
                    """paneId => {
                        const dock = document.querySelector('.dock');
                        const dockBox = dock.getBoundingClientRect();
                        const panes = [...document.querySelectorAll('.dock-pane')];
                        const visible = panes.filter(p => !p.hidden);
                        const pane = document.getElementById(paneId);
                        const box = pane.getBoundingClientRect();
                        return {
                            visible: visible.length,
                            ids: visible.map(p => p.id),
                            height: Math.round(box.height),
                            bottom: Math.round(box.bottom),
                            dockBottom: Math.round(dockBox.bottom),
                            tabIndex: [...document.querySelectorAll('.dock-tab')]
                                .filter(b => b.getAttribute('aria-selected') === 'true').length,
                        };
                    }""",
                    pane_id,
                )
                assert layout["visible"] == 1, f"{slug} shows {layout['ids']}"
                assert layout["tabIndex"] == 1
                assert layout["height"] >= 120, f"{slug} pane is only {layout['height']}px"
                assert layout["bottom"] <= layout["dockBottom"] + 2, (
                    f"{slug} pane overflows the dock by "
                    f"{layout['bottom'] - layout['dockBottom']}px"
                )
                page.screenshot(path=str(out / f"panel-{slug}.png"))

            # Nothing may slide sideways at any working width.
            for width, height in ((1440, 900), (1280, 800), (390, 844)):
                page.set_viewport_size({"width": width, "height": height})
                page.wait_for_timeout(250)
                over = page.evaluate(
                    """() => ({
                        scrollWidth: document.documentElement.scrollWidth,
                        innerWidth: window.innerWidth,
                    })"""
                )
                assert over["scrollWidth"] <= over["innerWidth"] + 1, (
                    f"page scrolls sideways at {width}px: {over}"
                )

            # No readable text may be smaller than 11px.
            page.set_viewport_size({"width": 1440, "height": 900})
            page.wait_for_timeout(250)
            tiny = page.evaluate(
                """() => {
                    const bad = [];
                    document.querySelectorAll('body *').forEach(el => {
                        const style = getComputedStyle(el);
                        if (style.display === 'none' || style.visibility === 'hidden') return;
                        if (el.children.length) return;
                        const text = el.textContent.trim();
                        if (!text) return;
                        const px = parseFloat(style.fontSize);
                        if (px < 11) bad.push(text.slice(0, 30) + ' @' + px);
                    });
                    return bad;
                }"""
            )
            assert tiny == [], f"text below 11px: {tiny}"

            page.screenshot(path=str(out / "final-desktop.png"))
        finally:
            browser.close()

    assert errors == [], f"the page logged errors: {errors}"


@pytest.mark.ui
def test_the_shortcuts_palette_and_tree_filters_work(live_server):
    """The discovery affordances actually do something in a browser."""
    base, headers = live_server
    out = ROOT / "ui-artifacts"
    out.mkdir(exist_ok=True)

    with playwright_api.sync_playwright() as playwright:
        browser = _launch(playwright.chromium)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors: list[str] = []
        page.on(
            "console",
            lambda message: errors.append(message.text)
            if message.type == "error"
            else None,
        )
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            repo = _register_and_wait(page, base, headers)
            _open_dashboard(page, base, repo["name"])
            page.wait_for_timeout(1500)

            # Ctrl+K opens the palette; typing filters it; Escape closes it.
            page.evaluate("document.activeElement && document.activeElement.blur()")
            page.keyboard.press("Control+k")
            playwright_api.expect(page.locator("#palette")).to_be_visible(timeout=5000)
            page.fill("#paletteInput", "patch")
            page.wait_for_timeout(200)
            assert page.eval_on_selector_all(".palette-item", "els => els.length") > 0
            page.screenshot(path=str(out / "palette.png"))
            page.keyboard.press("Escape")
            playwright_api.expect(page.locator("#palette")).to_be_hidden()

            # Number keys jump straight to a panel.
            page.evaluate("document.activeElement && document.activeElement.blur()")
            page.keyboard.press("5")
            page.wait_for_timeout(250)
            assert page.evaluate(
                "() => !document.getElementById('tab-runtime').hidden"
            )

            # The explorer starts folded and narrows when filtered.
            page.click("#tabbtn-context")
            page.wait_for_timeout(250)
            all_rows = page.eval_on_selector_all(".tree-item", "els => els.length")
            page.fill("#explorerFilter", "orchestrator")
            page.wait_for_timeout(250)
            filtered = page.eval_on_selector_all(".tree-item", "els => els.length")
            assert 0 < filtered < all_rows, (
                f"filter kept {filtered} of {all_rows} rows"
            )
            assert page.eval_on_selector_all(".tree-item mark", "els => els.length") > 0
            page.screenshot(path=str(out / "explorer-filter.png"))
            page.fill("#explorerFilter", "")

            # Roving tabindex: exactly one row is a Tab stop, not every row.
            stops = page.eval_on_selector_all(
                '.tree-item[tabindex="0"]', "els => els.length"
            )
            assert stops == 1, f"{stops} tree rows are in the Tab order"

            # The chart is usable from the keyboard alone: focus it and press
            # Enter to inspect the best-connected star. N/P step through the
            # stars and the live region reads out each one.
            page.fill("#ctxQuery", "")
            page.focus("#gCanvas")
            page.wait_for_timeout(150)
            page.keyboard.press("n")
            page.wait_for_timeout(150)
            said = page.locator("#chartAnnounce").inner_text()
            assert said and "links" in said, f"N read out no star: {said!r}"
            page.keyboard.press("p")
            page.wait_for_timeout(100)
            assert page.locator("#chartAnnounce").inner_text(), "P announced nothing"
            page.keyboard.press("Enter")
            page.wait_for_timeout(400)
            chosen = page.input_value("#ctxQuery")
            assert chosen, "Enter on the focused chart selected no node"

            # The add dialog keeps Tab inside and returns focus when it closes.
            page.click('.topbar button:has-text("Add repository")')
            page.wait_for_selector("#mAdd.open", timeout=5000)
            for _ in range(7):
                page.keyboard.press("Tab")
            inside = page.evaluate(
                "() => document.getElementById('mAdd').contains(document.activeElement)"
            )
            assert inside, "Tab escaped the modal dialog"
            page.keyboard.press("Escape")
            returned = page.evaluate("() => document.activeElement?.textContent || ''")
            assert "Add repository" in returned, "focus did not return to the trigger"

            # Theme choice survives a reload.
            page.click("#themeToggle")
            page.wait_for_timeout(200)
            assert page.evaluate(
                "() => document.documentElement.dataset.theme"
            ) == "light"
            page.screenshot(path=str(out / "light-theme.png"))
            page.reload()
            page.wait_for_timeout(1500)
            assert page.evaluate(
                "() => document.documentElement.dataset.theme"
            ) == "light", "the theme choice did not survive a reload"
            page.click("#themeToggle")
            page.wait_for_timeout(200)
        finally:
            browser.close()

    assert errors == [], f"the page logged errors: {errors}"
