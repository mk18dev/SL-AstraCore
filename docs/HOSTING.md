# Hosting the dashboard

The dashboard needs its FastAPI process to index a repository, so a host that
only serves files cannot run it. The static snapshot is the way around that: the
exporter records every response the page asks for and the page reads those files
instead of a server.

Live snapshot: <https://mk18dev.github.io/SL-AstraCore/>

## GitHub Pages (used here)

Pages deploys the repository's generated snapshot through GitHub Actions
(`build_type: workflow`), not from a branch. The snapshot is committed under
`docs/pages-snapshot/` on `main`; `.github/workflows/pages.yml` uploads that
directory as the Pages artifact and deploys it on every push to `main` that
touches the snapshot or the workflow, and on manual `workflow_dispatch`. The
folder holds generated output only; it is rebuilt, not edited.

```bash
astra serve --port 8765                  # copy the printed token
python -m astra.snapshot --token <token> --out /tmp/pages-snap
```

Then replace the snapshot directory on `main` and push:

```bash
rm -rf docs/pages-snapshot
cp -R /tmp/pages-snap docs/pages-snapshot
printf '' > docs/pages-snapshot/.nojekyll   # keep files starting with _ (none today)
git add -A docs/pages-snapshot
git commit -m "docs: refresh the Pages snapshot"
git push origin main
```

The push runs `.github/workflows/pages.yml`: `actions/configure-pages`, then
`actions/upload-pages-artifact` with `path: docs/pages-snapshot` (hidden files
included, so `.nojekyll` ships too), then `actions/deploy-pages` in the
`github-pages` environment. The workflow needs `contents: read`, `pages: write`
and `id-token: write`; the repository's Pages source must be **GitHub Actions**
and the `github-pages` environment must allow deployments from `main`. Verify
with:

```bash
curl -s https://mk18dev.github.io/SL-AstraCore/ | grep -c ASTRA_SNAPSHOT
```

Rollback: re-run the Pages workflow on an earlier commit, or restore the previous
`docs/pages-snapshot/` on `main`. Before the migration from branch-based Pages,
the old `gh-pages` branch was archived as tag `archive/gh-pages-70ab8bfdf8`.

## Vercel

The live dashboard runs here: <https://sl-astracore-eight.vercel.app/> (the
production alias of the `sl-astracore` project; reads are public, writes need
the token).
Two layers, split on purpose: `/` is the committed `dashboard_real.html` - a
~1 KB shell that references content-hashed JS and CSS under `static/assets/` -
served as static assets with their own edge headers, and everything else is the
single FastAPI function `api/index.py`. Vercel checks the filesystem before
`rewrites`, so `/` and its assets never enter Python: measured 2026-12-11, the
shell answers without loading the runtime at all, and the same commit before the
split paid the full import on every first paint (7.9s TTFB through the same
route). The shell revalidates with an ETag and the hashed assets are served with
`Cache-Control: public, max-age=31536000, immutable`. The function still
registers the deployed tree at import and indexes it on the first data request,
which is why the shell is instant but `/api/status` can be slow on a cold
instance.

`prepare_vercel.py` builds the directory that is deployed, because two things
about a function host differ from a checkout:

- DuckDB's Linux build alone is larger than the 225 MB function limit. The
  staged `requirements.txt` therefore omits it and the instance runs the same
  graph schema on SQLite (`ASTRA_STORAGE_BACKEND=sqlite` in the project).
- Local build state (virtualenv, `node_modules`, caches, `pyproject.toml`) is
  copied out; everything else in the staged tree is also what gets indexed, so
  shipping junk would show up as junk in the graph.

```bash
python scripts/prepare_vercel.py --out ../vercel-stage
vercel deploy --prod ../vercel-stage
```

Three details are not optional on a function host:

- `ASTRA_HOME=/tmp/astra` (set in `api/index.py`): the filesystem is read-only
  except `/tmp`, and the graph database, registry and journal are written there.
  An instance recycle rebuilds them; no state survives and none is meant to.
- `ASTRA_TOKEN` as a project environment variable. A generated token only
  reaches a terminal log, which a hosted instance does not have, and writes
  need it. Readers need nothing: open
  `https://<host>/?token=<ASTRA_TOKEN>` once to change data, and the page keeps
  the token for the tab and removes it from the address bar.
- `_vendor/` and `___vc/` in `.astraignore`: the function installs its own
  dependencies next to the source, and without those lines the indexer counted
  989 files instead of 274.

The hosted instance can only index what is inside its own bundle. "Add
repository" with a path from your machine is a local-server feature; on a
function host the path does not exist and the route answers 400.

## Monitoring and rollback

`.github/workflows/uptime.yml` probes the production alias after every green CI on
`main`, and on a `*/15` schedule that GitHub actually fires far less often, and
fails the job - so GitHub mails the owner - when any of these breaks:

The reader-facing status page is `/status` (`status.html`, a static file outside
the Python function). It runs the same shell, API and anonymous-write checks
from the reader's browser, so an outage report is never behind the function
that is down.

| Probe | Passes when | Budget |
|---|---|---|
| `GET /` | 200, `<!DOCTYPE html`, `id="root"`, `ETag` present, CSP has `frame-ancestors` | 3 s TTFB |
| `GET /api/status` | 200 and a JSON body | 15 s |
| `POST /api/repos/add` anonymous | 401 | - |
| `GET /api/providers/config` anonymous | 401 | - |

The budgets are deliberately loose: the point is to catch a page that stopped
being static, an API that stopped answering, or a write gate that opened, not to
track a few hundred milliseconds. The first two budgets are what the shell split
buys: the page must never pay a Python import again.

Three facts about that workflow, measured on 2026-12-11 and 2026-12-12, are worth
knowing before trusting it:

- **The `*/15` schedule fires, but not every 15 minutes.** The workflow landed at
  20:59 UTC on 2026-12-11; its first scheduled run is `event: schedule` at
  11:30:19 UTC on 2026-12-12, green on `2395d22`. That is one tick in 14.5 hours,
  so GitHub is dropping most of the `*/15` slots on a quiet repository: treat the
  cron as a bonus, not as the guarantee. Check
  `GET /repos/:owner/:repo/actions/workflows/uptime.yml/runs` and read the
  `event` field rather than assuming the YAML is enough.
- **It runs after every green CI on `main`, which is the guarantee.**
  `on.workflow_run` fires the same probe when the `CI` workflow completes
  successfully, so each push tests the alias whether or not the scheduler wakes
  up. Verified on 2026-12-12: four runs, all green - one `workflow_dispatch`, two
  `workflow_run` (09:22:51 after `2395d22`) and the one scheduled tick above.
- **The deploy itself is a gate too.**
  `scripts/deploy_vercel.ps1` runs `scripts/smoke_production.py` after
  `vercel deploy --prod` and fails the deploy when the shell is not the page
  this checkout commits (compared by sha256, because the previous release's page
  has the same size and would pass a floor), a referenced JS/CSS asset is
  missing or differs from the committed file under `static/assets/`, a security
  header is gone, `/docs` has no ETag (i.e. it is being served by the function
  again), `/api/status` lists no active graph, or an anonymous write is accepted.
  A READY build is not a working release.

There is a second path that does not depend on GitHub's scheduler: the
operator's OpenBot runs the same three requests every 30 minutes and stays silent
while they pass. It reports only when a check fails three times in a row, and it
stops when that machine is off, so it is a fallback for the cron, not a
replacement for it.

Rollback is one command against the previous deployment, no rebuild:

```bash
vercel ls sl-astracore                    # find the last READY deployment
vercel rollback <deployment-url>
```

`/api/health` is the cheap liveness probe for a process host; the scheduler above
uses `/api/status` because it also proves that the deferred index can answer.

Limits worth knowing: a function instance lives for at most 60 seconds
(`maxDuration`), so the SSE connection drops and the footer switches from
`stream: live` to `retrying` until the client reconnects; and the instance
filesystem is per-invocation, so the first data request after a recycle pays the
scan, and the registry under `/tmp/astra` does not survive it. Measured on
2026-12-09: when the scan ran at import, `/docs` took 8.9s on a cold instance
(about 4s of imports plus 5s of scanning). The scan now starts with the first
`/api/status` call instead, and the same deployment measured `/` at 1.9s and
`/docs` at 2.8s while `/api/status` took 7.7s on the first request, because it
built the index. A later instance that had to build it again took 12.0s, so a
cold *data* request still pays the whole scan: deferring it moved the cost off
the shell, not off the API. The same scan takes 41s on the Windows dev box for
300 files, and the graph database is 3.2 MB.

`.astraignore` has to be inside the bundle. It is the only thing that keeps the
function from indexing its own dependency directory: with the file excluded from
the upload, the live graph reported 18,096 nodes over 1,104 files — `_vendor/`
holding duckdb, click and anyio. The pipeline holds 3,699 nodes over 4,292 edges and 355 files on this tree
(measured 2026-12-20; 355 files match the commit after the build bundle is
ignored), which is the committed snapshot itself.

## Railway, Render, Fly.io

These run a process, so they can host the *live* dashboard instead of a
snapshot. That needs:

- `astra serve --host 0.0.0.0 --port $PORT` as the start command,
- a persistent volume for the store (`SL-AstraCore_*.db`) and the manifest,
- one repository indexed at build time, because the container cannot see the
  reader's disk,
- `ASTRA_TOKEN` set explicitly, since the generated token only reaches a
  terminal log and the write routes need it.

Without the volume and a pre-indexed repository the live dashboard starts empty:
it is honest, but it shows nothing.
