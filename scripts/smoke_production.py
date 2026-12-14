"""Fail the deploy when production does not answer the way the release expects.

`vercel deploy` exits 0 once the build is READY, which says nothing about the
running function: the graph can be refused (and the first request pays a scan),
the shell can lose its security headers, or the API can answer 500 on a cold
start. This probe is run by `scripts/deploy_vercel.ps1` after a production
deploy, so a bad release fails the person who shipped it instead of the user who
opened the page.

    python scripts/smoke_production.py                       # the production alias
    python scripts/smoke_production.py --base http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_BASE = "https://sl-astracore-eight.vercel.app"
PROXY = "http://127.0.0.1:10808"

# The page this checkout commits. A deploy can answer 200 with the *previous*
# release's page, and the size floor below cannot tell the two apart: both are
# the same ~380 KB document.
SHELL_PATH = Path(__file__).resolve().parents[1] / "dashboard_real.html"

# The edge config sets all of these on every response (vercel.json). If one
# disappears the page is still served, which is exactly why nobody notices.
REQUIRED_HEADERS = (
    "content-security-policy",
    "x-frame-options",
    "x-content-type-options",
    "strict-transport-security",
    "referrer-policy",
)


def _opener(proxy: str | None) -> urllib.request.OpenerDirector:
    if proxy:
        handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        return urllib.request.build_opener(handler)
    return urllib.request.build_opener()


def shell_digest(path: Path = SHELL_PATH) -> str | None:
    """sha256 of the page this checkout commits, or None outside a checkout."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def check_shell(status: int, body: bytes, headers: dict[str, str], expected_digest: str | None = None) -> list[str]:
    """Problems with the static shell response. Empty means good."""
    problems = []
    if status != 200:
        problems.append(f"shell answered {status}")
    size = len(body)
    if size < 100_000:
        problems.append(f"shell is {size} bytes, which is not the built page")
    for name in REQUIRED_HEADERS:
        if not headers.get(name):
            problems.append(f"shell is missing {name}")
    if not headers.get("etag"):
        problems.append("shell has no ETag, so every tab downloads it again")
    if expected_digest:
        served = hashlib.sha256(body).hexdigest()
        if served != expected_digest:
            problems.append(
                f"the alias serves page {served[:12]}, this build commits {expected_digest[:12]}: "
                "the deploy did not replace the old release"
            )
    return problems


def check_docs(status: int, text: str, headers: dict[str, str]) -> list[str]:
    """Problems with `/docs`, which must be the staged file, not the function.

    A function answer has no ETag; a static asset does. Without that check the
    page can silently go back to paying a cold Python import and still look fine.
    """
    problems = []
    if status != 200:
        problems.append(f"docs answered {status}")
    if "/api/status" not in text:
        problems.append("docs does not list /api/status, so it is not the exported page")
    if not headers.get("etag"):
        problems.append("docs has no ETag, so it is still served by the function")
    return problems


def check_status(payload: dict) -> list[str]:
    """Problems with `/api/status`. A scan instead of the snapshot shows up here."""
    problems = []
    if payload.get("status") != "healthy":
        problems.append(f"status is {payload.get('status')!r}")
    details = payload.get("repos_detail") or []
    if not details:
        problems.append("status lists no repositories")
        return problems
    detail = details[0]
    for key in ("nodes", "edges", "files"):
        value = detail.get(key) or 0
        if value <= 0:
            problems.append(f"graph has no {key}")
    if detail.get("status") != "active":
        problems.append(f"repository is {detail.get('status')!r}, not active")
    return problems


def _shell_path_note(headers: dict[str, str]) -> str:
    """Which of the two delivery paths answered.

    `/` is the committed file on the edge; the FastAPI route is the same file
    with `Cache-Control: no-cache` for hosts that run a process. The probe says
    which one it reached instead of assuming, because a release that silently
    changed paths would still pass every other check.
    """
    edge = headers.get("x-vercel-cache") or headers.get("age")
    if edge:
        return "the shell came from the edge (static asset), not from the function"
    if "no-cache" in (headers.get("cache-control") or ""):
        return "the shell came from the function, which is the self-hosted path"
    return "the shell came from an unidentified path"


def probe(
    base: str, proxy: str | None, timeout: float, expected_digest: str | None = None
) -> tuple[list[str], list[str]]:
    opener = _opener(proxy)
    problems: list[str] = []
    notes: list[str] = []

    with opener.open(base + "/", timeout=timeout) as response:
        headers = {key.lower(): value for key, value in response.headers.items()}
        body = response.read()
        problems += check_shell(response.status, body, headers, expected_digest)
        notes.append(_shell_path_note(headers))

    with opener.open(base + "/api/status", timeout=timeout) as response:
        problems += check_status(json.loads(response.read().decode("utf-8")))

    with opener.open(base + "/docs", timeout=timeout) as response:
        headers = {key.lower(): value for key, value in response.headers.items()}
        problems += check_docs(response.status, response.read().decode("utf-8", "replace"), headers)

    # Reads are public; writes must refuse an anonymous caller.
    request = urllib.request.Request(
        base + "/api/repos/add", data=b'{"path":"/etc"}', method="POST", headers={"content-type": "application/json"}
    )
    try:
        with opener.open(request, timeout=timeout) as response:
            problems.append(f"an anonymous write was accepted ({response.status})")
    except urllib.error.HTTPError as error:
        if error.code not in (401, 403):
            problems.append(f"an anonymous write answered {error.code}, expected 401")

    return problems, notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=DEFAULT_BASE)
    parser.add_argument("--proxy", default=PROXY, help="'' to connect directly")
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args(argv)

    expected = shell_digest()
    if expected is None:
        print(f"info: no local {SHELL_PATH.name}; the page digest was not compared")

    problems, notes = probe(args.base, args.proxy or None, args.timeout, expected)
    for note in notes:
        print(f"info: {note}")
    for problem in problems:
        print(f"FAIL {problem}")
    if problems:
        return 1
    print(f"production looks good: {args.base}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
