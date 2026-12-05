# Hosting the dashboard

The dashboard needs its FastAPI process to index a repository, so a host that
only serves files cannot run it. The static snapshot is the way around that: the
exporter records every response the page asks for and the page reads those files
instead of a server.

Live snapshot: <https://mk18dev.github.io/SL-AstraCore/>

## GitHub Pages (used here)

Pages serves the repository's `gh-pages` branch (`build_type: legacy`, path
`/`). The branch holds generated output only; it is rebuilt, not edited.

```bash
astra serve --port 8765                  # copy the printed token
python -m astra.snapshot --token <token> --out /tmp/pages-snap
```

Then publish the directory:

```bash
cd /tmp/pages-snap
printf '' > .nojekyll                    # keep files starting with _ (none today)
git init -b gh-pages
git add -A
git commit -m "docs: publish the dashboard snapshot"
git push --force <repo> gh-pages
```

The repository's Pages source is already set to `gh-pages:/`, so a push is the
whole deploy. Verify with:

```bash
curl -s https://mk18dev.github.io/SL-AstraCore/ | grep -c ASTRA_SNAPSHOT
```

## Vercel

Vercel can serve the same directory as a static project; no build step is
needed. Either point a project at `gh-pages` or deploy the output directory with
`vercel deploy --prebuilt` after `vercel build`. The snapshot is read-only, so
there is no database or environment variable to configure.

It can also host the **live** server, which is what `api/index.py` and
`vercel.json` in this repository do: every path is rewritten to one Python
function, that function imports `dashboard_app:app`, and `includeFiles: "**"`
ships the source tree with it. At cold start the entry point registers and
indexes the deployed tree (about 2 seconds for 269 files), so the hosted page
shows a real graph instead of a recording.

```bash
vercel deploy --prod          # after `vercel link` to the project
```

Two details are not optional on a function host:

- `ASTRA_HOME=/tmp/astra` (set in `api/index.py`): the filesystem is read-only
  except `/tmp`, and the graph database, registry and journal are written there.
  An instance recycle rebuilds them; no state survives and none is meant to.
- `ASTRA_TOKEN` as a project environment variable. A generated token only
  reaches a terminal log, which a hosted instance does not have. Share the link
  as `https://<host>/?token=<ASTRA_TOKEN>`; the page stores it in
  `sessionStorage` and removes it from the address bar.

The hosted instance can only index what is inside its own bundle. "Add
repository" with a path from your machine is a local-server feature; on a
function host the path does not exist and the route answers 400.

## Railway, Render, Fly.io

These run a process, so they can host the *live* dashboard instead of a
snapshot. That needs:

- `astra serve --host 0.0.0.0 --port $PORT` as the start command,
- a persistent volume for the store (`SL-AstraCore_*.db`) and the manifest,
- one repository indexed at build time, because the container cannot see the
  reader's disk,
- `ASTRA_TOKEN` set explicitly, since the generated token only reaches a
  terminal log.

Without the volume and a pre-indexed repository the live dashboard starts empty:
it is honest, but it shows nothing.
