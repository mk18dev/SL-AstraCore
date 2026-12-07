"""Export a read-only snapshot of the dashboard for a static host.

The live dashboard talks to a FastAPI process that owns the index. A static
host (GitHub Pages, an S3 bucket, a CDN) cannot run that process, so this module
captures the responses the page needs and rewrites ``api()`` calls to read the
captured files instead. Mutations are refused: a snapshot is read-only by
design, and saying so is more honest than a button that silently does nothing.

Any callable with the shape ``(method: str, path: str) -> Any`` can serve as the
transport, which is what lets the test suite exercise the exporter against a
``TestClient`` without starting a server.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit

CALL = Callable[[str, str], Any]

#: Responses every snapshot carries, regardless of which repos were captured.
GLOBAL_PATHS: tuple[str, ...] = (
    "/api/status",
    "/api/repos",
    "/api/health",
    "/api/metrics/snapshot",
    "/api/timeline?limit=12",
    "/api/executions/journal?limit=10",
    "/api/logs?limit=24",
)

#: How many stars the app asks the chart endpoint for. The client sends this
#: literal (`web/src/controllers.js`), and a snapshot that captured a different
#: number would answer "not captured" to the only chart request the page makes.
CHART_SAMPLE_LIMIT = 240

#: Responses captured once per indexed repository. ``{path}`` is url-encoded.
REPO_PATHS: tuple[str, ...] = (
    "/api/explorer?path={path}",
    f"/api/graph/sample?path={{path}}&limit={CHART_SAMPLE_LIMIT}",
    "/api/execution?path={path}",
)

#: Responses captured for every node in the star chart, so clicking a star in
#: the snapshot reaches the same inspector data the live page shows.
NODE_PATHS: tuple[str, ...] = (
    "/api/graph/node?path={path}&node_id={node}",
    "/api/graph/impact?path={path}&node_id={node}&depth=2",
)

_MARKER = "<!--ASTRA_SNAPSHOT-->"  # replaced by the injected script block

#: Root files the page links to; a static host that lacks them logs a 404.
ROOT_ASSETS: tuple[str, ...] = ("favicon.ico", "manifest.webmanifest")


def canonical_key(path: str) -> str:
    """Normalise a request path the way the page does before a lookup.

    The page sorts query parameters with ``URLSearchParams.sort()`` and rebuilds
    the string with ``toString()``; sorting and re-encoding here produces the
    same key, which is why ``/api/graph/sample?limit=1&path=x`` and
    ``/api/graph/sample?path=x&limit=1`` map to one entry.
    """
    parts = urlsplit(path)
    pairs = sorted(parse_qsl(parts.query, keep_blank_values=True))
    query = urlencode(pairs)
    return parts.path + (f"?{query}" if query else "")


def _file_for(key: str) -> str:
    """A stable, filesystem-safe name for one captured response."""
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]
    slug = key.split("?")[0].removeprefix("/api/").replace("/", "-") or "root"
    return f"data/{slug}-{digest}.json"


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


def _collect(call: CALL, paths: Iterable[str]) -> dict[str, Any]:
    """Fetch every path and return canonical-key -> response."""
    captured: dict[str, Any] = {}
    for path in paths:
        key = canonical_key(path)
        if key in captured:
            continue
        captured[key] = call("GET", path)
    return captured


def _node_ids(sample: Any) -> list[str]:
    """Node ids from a graph sample payload, in chart order."""
    if not isinstance(sample, dict):
        return []
    nodes = sample.get("nodes") or []
    ids: list[str] = []
    for node in nodes:
        if isinstance(node, dict) and node.get("id") is not None:
            ids.append(str(node["id"]))
    return ids


def _inject(template: str, files: dict[str, str], banner: str) -> str:
    """Add the snapshot manifest to the page and a read-only banner to the body."""
    script = (
        "<script id=\"astra-snapshot\">\n"
        "window.ASTRA_SNAPSHOT = '.';\n"
        f"window.ASTRA_SNAPSHOT_FILES = {json.dumps(files, ensure_ascii=False, indent=1)};\n"
        "</script>\n"
    )
    if "</head>" not in template:
        raise ValueError("dashboard template has no </head>; cannot inject the snapshot manifest")
    page = template.replace("</head>", script + "</head>", 1)
    if _MARKER in page:
        page = page.replace(_MARKER, banner, 1)
    return page


def export_snapshot(
    call: CALL,
    out_dir: str | Path,
    template: str | Path,
    static_dir: str | Path | None = None,
    extra_assets: Sequence[str | Path] = (),
) -> dict[str, Any]:
    """Write the whole static snapshot and return a short summary.

    ``call`` performs one authenticated request. ``out_dir`` is replaced, so the
    caller must pass a directory it owns; this is what keeps a half-written
    snapshot from being published.
    """
    out = Path(out_dir)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    repos = call("GET", "/api/repos")
    repo_list = repos if isinstance(repos, list) else []
    captured: dict[str, Any] = _collect(call, GLOBAL_PATHS)

    for repo in repo_list:
        raw_path = str(repo.get("path", "")) if isinstance(repo, dict) else ""
        if not raw_path:
            continue
        quoted = urlencode({"path": raw_path})[len("path=") :]
        for pattern in REPO_PATHS:
            captured.update(_collect(call, [pattern.format(path=quoted)]))

        sample_key = canonical_key(f"/api/graph/sample?path={quoted}&limit={CHART_SAMPLE_LIMIT}")
        for node_id in _node_ids(captured.get(sample_key)):
            node = urlencode({"node_id": node_id})[len("node_id=") :]
            for pattern in NODE_PATHS:
                captured.update(_collect(call, [pattern.format(path=quoted, node=node)]))

    files: dict[str, str] = {}
    for key, payload in captured.items():
        name = _file_for(key)
        _write_json(out / name, payload)
        files[key] = name

    banner = (
        '<div class="snapshot-banner" role="region" aria-label="Static snapshot">'
        "Static snapshot — read-only. Run <code>astra serve</code> locally for the live dashboard."
        "</div>\n"
    )
    page = _inject(Path(template).read_text(encoding="utf-8"), files, banner)
    (out / "index.html").write_text(page, encoding="utf-8")

    if static_dir is not None:
        src = Path(static_dir)
        if src.is_dir():
            shutil.copytree(src, out / "static", dirs_exist_ok=True)
    for name in ROOT_ASSETS:
        root_asset = Path(template).parent / name
        if root_asset.is_file():
            shutil.copy2(root_asset, out / name)
    for asset in extra_assets:
        item = Path(asset)
        if item.is_file():
            shutil.copy2(item, out / item.name)

    return {
        "repos": len(repo_list),
        "responses": len(files),
        "bytes": sum((out / name).stat().st_size for name in files.values()),
        "out": str(out),
    }


def http_transport(base_url: str, token: str) -> CALL:
    """A ``call`` that talks to a running dashboard."""
    import urllib.error
    import urllib.request

    root = base_url.rstrip("/")

    def call(_method: str, path: str) -> Any:
        request = urllib.request.Request(
            root + path,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return json.loads(response.read() or b"null")
        except urllib.error.HTTPError as exc:  # a snapshot keeps the error shape
            return json.loads(exc.read() or b'{"detail": "request failed"}')

    return call


def main(argv: list[str] | None = None) -> int:
    import argparse
    import os

    project = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Write a static snapshot of the dashboard.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8765")
    parser.add_argument("--token", default=os.environ.get("ASTRA_TOKEN", ""))
    parser.add_argument("--out", required=True, help="directory to write (replaced)")
    parser.add_argument("--template", default=str(project / "dashboard_real.html"))
    parser.add_argument("--static-dir", default=str(project / "static"))
    parser.add_argument("--asset", action="append", default=[], help="extra file to copy (repeatable)")
    args = parser.parse_args(argv)

    if not args.token:
        parser.error("--token is required (or set ASTRA_TOKEN)")

    summary = export_snapshot(
        http_transport(args.base_url, args.token),
        args.out,
        args.template,
        args.static_dir,
        args.asset,
    )
    print(
        f"snapshot: {summary['repos']} repos, {summary['responses']} responses, "
        f"{summary['bytes'] // 1024} KiB -> {summary['out']}"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised through main()
    raise SystemExit(main())
