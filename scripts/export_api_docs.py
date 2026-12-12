"""Write the two host assets that describe the API: `/docs` and `/openapi.json`.

Both used to be served by the function. They describe routes, not data, so the
first visitor of a cold instance paid the Python import for a static answer:
measured 6.8 s for `/docs` on 2026-12-11 while `/api/status` on the same instance
answered in 0.93 s once warm. `scripts/prepare_vercel.py` runs this while staging,
`vercel.json` rewrites `/docs` to the generated file, and `/openapi.json` is
found by Vercel's filesystem check before any rewrite.

    python scripts/export_api_docs.py --out <stage>
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS_ASSET = "api_docs.html"
SCHEMA_ASSET = "openapi.json"


def build(out: str | Path) -> dict[str, int]:
    """Write both assets into `out` and return their sizes."""
    out_path = Path(out)
    out_path.mkdir(parents=True, exist_ok=True)

    # Importing the app builds the dashboard state, which opens the run journal
    # under ASTRA_HOME. Staging must not write into the user's home, so the
    # import happens against a throwaway home that is removed afterwards.
    home = tempfile.mkdtemp(prefix="astra-docs-")
    previous = os.environ.get("ASTRA_HOME")
    os.environ["ASTRA_HOME"] = home
    try:
        sys.path.insert(0, str(ROOT))
        from dashboard_app import app

        from astra.dashboard.routes.system import render_api_index

        docs = render_api_index(app.routes)
        # Compact separators, because that is what Starlette's JSONResponse
        # writes for the live route; a test compares this file with the app's
        # own answer byte for byte.
        schema = json.dumps(app.openapi(), separators=(",", ":"), ensure_ascii=False)
    finally:
        if previous is None:
            os.environ.pop("ASTRA_HOME", None)
        else:
            os.environ["ASTRA_HOME"] = previous
        shutil.rmtree(home, ignore_errors=True)
        if str(ROOT) in sys.path:
            sys.path.remove(str(ROOT))

    (out_path / DOCS_ASSET).write_text(docs, encoding="utf-8")
    (out_path / SCHEMA_ASSET).write_text(schema, encoding="utf-8")
    return {DOCS_ASSET: len(docs.encode("utf-8")), SCHEMA_ASSET: len(schema.encode("utf-8"))}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, help="directory to write the assets into")
    args = parser.parse_args(argv)

    sizes = build(args.out)
    print(", ".join(f"{name} {size} bytes" for name, size in sizes.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
