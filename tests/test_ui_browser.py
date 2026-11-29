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

            page.screenshot(path=str(ROOT / "tests-output-dashboard.png"))
        finally:
            browser.close()

    assert console_errors == [], f"the page logged errors: {console_errors}"
