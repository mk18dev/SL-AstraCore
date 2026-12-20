# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### A burst of page loads could rate-limit the dashboard into a stuck error

The per-address limiter answers 429 with Retry-After. A busy tab treated that as
a hard error and kept polling inside the same window, and the UI test server
shared one address for a dozen page loads, so the Chromium CI leg hit its own
429. `api()` now waits for Retry-After (capped at 30 s) and retries once, then
names the wait; the UI fixture disables the limiter for the test server; three
vitest cases pin the retry, the give-up message and the no-header fallback.

- `web/src/api.js`, `web/src/api.test.js`, `tests/test_ui_browser.py`.

### The dashboard shipped 384 KB of HTML on every build

The React bundle and styles were inlined into one HTML file, so the shell and
the code could not be cached apart. The build now emits a 947-byte HTML shell
(`dashboard_real.html`) that references content-hashed JS and CSS under
`static/assets/`; the edge caches those files for a year as immutable, the shell
revalidates with its ETag, and the first-load gzip total is unchanged (about
117 KB). The deploy probe now verifies each asset against the committed file,
and the snapshot exporter already copies `static/`, so the static snapshot keeps
working.

- `web/vite.config.js`, `web/build.mjs`, `static/assets/*`, `vercel.json`,
  `scripts/smoke_production.py`, and the tests that read the built page.

### Two browser tests and one timing test were load-dependent

The exported snapshot test counted explorer rows immediately after the canvas
lit, which read 0 rows on a loaded runner, and the splash test compared the stage
label with strings that had lost their "در حال" prefix. Both now wait for or
match what the component actually renders. The import resolver benchmark
asserted a wall-clock second and read 2.283s while other projects were using
the machine; it now measures process CPU time and takes the best of three runs.

- `tests/test_ui_browser.py`, `tests/test_import_resolver_relative.py`.

### The rules that decide what a re-index deletes were untestable

`RuntimeOrchestrator._index_locked` carried the whole pipeline in one 290-line
method, and its last third - which nodes and edges a run may delete - is where
six of this project's bugs lived: an incremental run that deleted the whole
repository, a symbol left at an old line number, an import that survived being
deleted from a skipped file, an enrichment failure that erased the analysis it
could not rebuild. Every one of those rules was only reachable through a full
index against a real tree, so none of them had a test that would fail if it were
softened again.

The derivation is now two pure functions in `astra/runtime/graph_reconcile.py`
(ids and edges in, ids and edges out, no database), and the file fingerprint
manifest - the other thing the pipeline could not be run without - moved to
`astra/runtime/file_manifest.py`, which the snapshot builder now uses directly
instead of reaching into a private static method. `orchestrator.py` is 635 lines
instead of 749 and keeps only the sequencing.

- `astra/runtime/graph_reconcile.py`: `reconcile_nodes`, `reconcile_edges`.
- `astra/runtime/file_manifest.py`: `manifest_path`, `load_stamps`, `save_stamps`.
- `tests/test_graph_reconcile.py`: 12 tests, one per historical bug plus the
  ordering that keeps the delete batch stable.
- `tests/test_file_manifest.py`: 7 tests, including a corrupt manifest and a
  failed write that must leave the previous fingerprints in place.

### A keyboard user could not see where they were, and there was no navigation landmark

The repo selector removed the outline and drew its ring on the wrapper with
`:focus-within`; only a keyboard walk shows that WebKit reports no ring on the
control itself. The panel switcher was a bare `section` with no `nav` landmark,
and `#explorerBody` carried `aria-label` while its role was undefined during the
first load, which axe reports as a prohibited attribute. The drawer is now a
`nav`, an empty explorer is a `region`, and a browser test tabs through the
console, requires a visible ring (on the control or its focus-within container),
one `h1` with no skipped levels, `header`/`nav`/`main`/`footer` landmarks, and no
horizontal overflow at 320px and at 200% text.

- `web/src/Dock.jsx`: `section` becomes `nav aria-label="Workspace panels"`.
- `web/src/Explorer.jsx`: `role="region"` while the tree is empty.
- `tests/test_ui_browser.py`: the keyboard, heading, landmark and reflow test.

### The Prometheus export could not be parsed

`export_prometheus` wrote the collector key straight after a prefix, and the
collector keys are dotted - `emit_event` records `events.scan`, for one. A dot
is not legal in a Prometheus metric name, so the whole scrape was rejected, not
just that series: the export advertised Prometheus compatibility while
producing text no Prometheus could read. Names are now sanitised to
`[a-zA-Z0-9_]`, and two keys that sanitise alike are summed into one series
because a duplicate series is also an error for the scraper.

- `astra/runtime/telemetry.py`: `_metric_name`, `export_prometheus`.
- `tests/test_telemetry.py`: 3 tests - dotted counters, gauges and errors come
  out legal; colliding keys merge; no metrics means no text.

### A transaction stub advertised a rollback it did not have

`astra/storage/backend.py` declared `transaction() -> _TransactionCtx` and
carried a private `_TransactionCtx` whose `commit` does not exist, `rollback`
returns `None` and `__exit__` does nothing. No backend used it - both real
backends define their own transaction class with a `commit` - so it was dead
code that gave the protocol the wrong shape for anyone reading it. Removed; the
protocol now says `Any`, which is the truth for the two concrete classes.

- `astra/storage/backend.py`: `StorageBackend.transaction`, dropped the stub.

### `symbol_kind` accepted the same value in two shapes

The helper reads a symbol kind out of stored metadata, where it is a name, and
out of a live graph, where it is already an enum member. Both paths were
covered only by accident of which tests built a graph, so the passthrough for a
real `SymbolKind` never ran. Pinned in its own module, together with the
unknown-name fallback, the node-type map, the symbol id and `repo_key`.

- `tests/test_runtime_support.py`: 10 tests.

### The registry held its database file open

`RepoRegistry` opened a SQLite connection per call and wrote
`with self._connect() as connection:`. In `sqlite3` that context manager only
commits the transaction; it does not close the connection. Every `load()`,
`upsert()`, `delete()` and `counts()` therefore leaked a handle until garbage
collection, and on Windows the file stayed locked after the call returned - a
registry rebuilt while a process was still alive could not replace its own
database. Connections are now closed as well as committed, so a broken registry
file also degrades to "no repositories known" instead of raising on the next
`astra context`.

- `astra/runtime/repo_registry.py`: `closing(...)` around every connection.
- `tests/test_hardening.py`: 2 tests - an `indexing` row left by an older build
  comes back as `registered`, and an unreadable registry reports nothing.

### A rebuilt file came back with no role

`reconstruction.py` read the stored `role` with `FileRole(value)`, but the
orchestrator writes `role.name`, so every rebuilt file fell through to the
`ValueError` branch and came back `UNKNOWN`. No consumer reads the role of a
rebuilt node yet, so no answer was wrong; the rebuild simply described every
skipped file as unclassifiable, and the next consumer would have trusted that.
The lookup is now by name, with the integer form still accepted for a graph
written before this change.

- `astra/runtime/reconstruction.py`: `_stored_role`.
- `tests/test_incremental_reconstruction.py`: 7 tests, including the
  counterfactual that says why the rebuild exists - with it stubbed out, the
  import edge of a skipped file is pruned and nothing reports it.
- `tests/test_profiling_hooks.py`: 4 tests - a block that raises still turns
  profiling back off.

### The shell is now sent the way the budget measures it

`tests/test_bundle_budget.py` has capped `dashboard_real.html` at 130,000 bytes
gzipped since 2.1.0, but the server never sent the compressed form: `/` answered
`no-store` with the raw file, so a local or containerised deployment
(`astra serve`, the Dockerfile, the Railway/Render recipe) paid 384,017 bytes on
every navigation. The route now caches the file in memory by its stat, answers
`/` with gzip when the client allows it (115,267 bytes at level 9, measured on
2.1.4), and carries a content-hash `ETag` with `Cache-Control: no-cache`, so a
returning browser revalidates and gets `304` with no body. The `no-store` header
was there for hot reload; `no-cache` keeps that property, because the file is
still read per request and the ETag changes with it. Vercel was already
compressing and caching the static rewrite, so this changes the other
deployment paths, not the public URL.

- `astra/dashboard/routes/system.py`: `_shell_payload` (stat-keyed cache),
  `_accepts_gzip` (q-values, `*`), and the `/` handler with ETag/304.
- `tests/test_dashboard_shell_delivery.py`: 15 tests - gzip vs identity, `q=0`,
  304 on a repeated visit, a rebuilt file answering 200 with a new ETag, and
  the header-shape table.

### A browser test failed only when the machine was busy

A full run failed once in
`test_the_dashboard_renders_live_data_in_a_real_browser`: the `POST
/api/repos/add` hit Playwright's default 30 s request timeout while the request
was still indexing the tree. The poll that follows already allowed 120 s, so the
test disagreed with itself. The POST now allows the same 120 s, and the comment
says why the registry call is the slow one.

## [2.1.4] - 2026-12-12

### The star chart no longer calls a slow sample "No stars shown"

A full-suite run failed once in `test_the_shortcuts_palette_and_tree_filters_work`:
the live region answered "No stars shown." to `N`. The chart was not empty - the
graph sample is one network round trip and had not landed yet, so the keyboard
path stepped through an empty array. The two states now have two sentences:
"The star chart is still loading." before the first sample, and "No stars shown."
only when a delivered chart truly has nothing visible. The canvas also carries
`data-stars`, so a test waits for the data instead of sleeping 1.5 s - the wait
that made the suite fail only when the machine was busy.

- `web/src/chart.js`: a `hydrated` flag and the honest announcement;
  `canvas.dataset.stars` is set on every `setGraph` (and skipped for the bare
  canvas doubles the unit tests use).
- `web/src/chart.edge.test.js`: a test that separates the two announcements and
  the readiness attribute.
- `tests/test_ui_browser.py`: the keyboard section waits for `data-stars > 0`
  (30 s cap) rather than a fixed delay.
- `dashboard_real.html`: rebuilt bundle.

Measured after the fix: `tests/test_ui_browser.py` 11 passed (184 s); the two
`web` chart suites 28 passed; `tests/test_bundle_budget.py` 3 passed
(384,017 bytes raw).

## [2.1.3] - 2026-12-12

### The last cold-start cost: a static page served by a function

`/docs` and `/openapi.json` describe routes, not data. They were still answered
inside the function, so the first visitor of a fresh instance paid the Python
import: measured **6.8 s** for `/docs`, while `/api/status` on that same instance
answered in **0.93 s** once warm. `scripts/export_api_docs.py` now writes both
files while staging, `vercel.json` rewrites `/docs` to the generated page, and
`/openapi.json` is found by Vercel's filesystem check before any rewrite. A test
compares the exported bytes with the app's own answer, so the static copy cannot
document a route that no longer exists.

The rest is measurement and ratchet, not new architecture:

- **The function is fast; the network was the number.** A 20-client burst against
  `/api/status` produced 20 server-side samples: min 1.4 ms, average 38.1 ms,
  max 367.4 ms (`vercel logs`, 2026-12-12). The 0.8 s client-side TTFB in earlier
  reports is the route through the local proxy, not the origin.
  `scripts/load_test.py` records the client-side distribution (p50/p95/p99,
  throughput, error rate) so a tail regression has a number; on this machine it
  is tunnel-bound (0.6-0.7 rps at 20-50 workers), which is stated in the output.
- **Coverage floors ratcheted to what the suite actually reaches:**
  `coverage.py` 94.0/88.0 -> **96.0 statements / 92.0 branches** (measured 96.3 /
  93.0), and the front end 95/85/96/98 -> **96/86/97/98** (measured 96.29 / 86.46
  / 97.55 / 98.44).
- **The uptime probe has a trigger that does not depend on GitHub's scheduler.**
  The workflow was registered at 2026-12-11T23:02Z and had produced **zero**
  scheduled runs by 00:23Z - five missed `*/15` ticks - while a manual dispatch
  of the same commit was green. It now also runs on `workflow_run` after a
  successful CI on `main`, so every push probes the alias and a silent scheduler
  cannot take the alerting with it.

## [2.1.2] - 2026-12-11

### The deploy now fails when production is broken, and the unused probe is honest

`vercel deploy --prod` exits 0 as soon as the build is `READY`, which says
nothing about the function behind the alias: during 2.1.0 the deploy was green
while every cold instance scanned because it refused the shipped graph. The
deploy script now runs `scripts/smoke_production.py` afterwards and fails when
the shell is not the built page (size, `ETag`, five security headers),
`/api/status` lists no active graph, or an anonymous write is accepted. Five
tests pin the checks, including the 200-with-an-empty-document case.

`docs/HOSTING.md` also records what the uptime workflow has actually done:
`total_count=0` for its `*/15` schedule eleven hours after it landed, while a
manual dispatch of the same commit finished green. A probe that never fires is
not monitoring, so the document no longer implies it is; the deploy-time probe is
the part that runs today.

## [2.1.1] - 2026-12-11

### Two defects the 2.1.0 deploy exposed, fixed against the hosted instance

**The graph was shipped but refused.** 2.1.0 built `deploy/graph.db` at deploy
time and adopted it on a cold instance, and production still scanned on the first
request. The log said why - once the refusal carried a reason at all:

```
graph snapshot was built for a different tree (missing=['web/package-lock.json'] added=['pyproject.toml'])
graph snapshot was built for a different tree (size changed: vercel.json 1357->1105)
graph snapshot was built for a different tree (count 333 != 334)
```

Each line was a real difference between the staged tree and `/var/task`: Vercel
adds a `pyproject.toml` (its Python builder installs with uv when one exists),
drops `web/package-lock.json`, and rewrites `vercel.json` on the way in, and the
staging script dropped `coverage.py` because `SKIP_PREFIXES = ("coverage",)` also
matched the project's own gate script. `.astraignore` now names the three
host-managed files on both sides of the comparison, the skip list names only the
generated report files, and `tests/test_prepare_vercel.py` compares the staged
file set with `git ls-tree -r HEAD` so a tracked file can no longer disappear
from the deploy. Verified in production after the last deploy: the shell is
383,870 bytes with its ETag, `/api/status` reports the snapshot's 3,418 nodes /
3,969 edges / 333 files, and the function logs
`adopted the committed graph snapshot`.

**Adoption depended on which request arrived first.** The page loads seven
endpoints at once. Only `/api/status` ran `ensure_indexed`, so `/api/explorer`
called `get_or_create`, which indexed a registered repository directly: measured
in production, the snapshot was adopted at 22:22:27 and a full scan of the same
tree finished at 22:22:29. `get_or_create` now goes through `ensure_indexed` and
a test drives it with a registered record and a shipped snapshot.

**Every open tab produced a runtime error.** `/api/stream` is an unbounded SSE
loop, which a serverless function cannot hold: production logged
`Vercel Runtime Timeout Error: Task timed out after 60 seconds` once per tab. The
stream now ends itself after `ASTRA_STREAM_MAX_SECONDS` (50 s when `VERCEL` is
set, no limit locally), which the page's reader loop already treats as a normal
EOF and reconnects.

## [2.1.0] - 2026-12-11

### The shell stopped paying for Python, and the graph ships as data - 2026-12-11

`/` was answered inside the FastAPI function, so every first paint waited for the
runtime to import (measured 7.9 s TTFB through the same route on 2026-12-10) and
the deferred index to finish. The page is now the committed
`dashboard_real.html`, served as a static asset by Vercel's filesystem check
before any rewrite; only `/api/*`, `/docs` and `/openapi.json` reach the
function. The edge config carries the same seven security headers the middleware
sets, and `tests/test_deploy_entry.py` fails if the two copies drift.

Two more layers cut the cost that was left on the API:

- **Import 1.42 s -> 0.98 s (median, same machine, cache state alternated).**
  The parser grammars, `psutil`, the provider client and the replay engine are
  imported where they are used, not at module import. `RuntimeOrchestrator`
  builds the parser registry on first access, so a process that only answers a
  count never loads tree-sitter.
- **First data request 4.1-14.4 s -> 0.2-0.7 s.** `astra/runtime/snapshot.py`
  builds the SQLite graph at deploy time and ships it under `deploy/`; on a cold
  instance `ensure_indexed` adopts it when a size-only fingerprint of the tree
  matches, and scans only when it does not. Measured on this machine with a fresh
  `ASTRA_HOME`: a full scan of the same 313-336 files took 4.1 s with a warm file
  cache and 14.4 s without, and adopting the shipped snapshot took 0.20-0.68 s
  (3,400 nodes, 3,950 edges, 334 files, 4.4 MiB). The snapshot is keyed on the
  tool version as well, so a tree that changed after the build is scanned, never
  served from a graph that describes a different tree.
  `scripts/deploy_vercel.ps1` stages, builds the snapshot from the staged tree
  and deploys that directory. It stages `git archive HEAD`, not the working copy:
  `.gitattributes` stores LF and the Windows checkout holds CRLF, and since the
  fingerprint records sizes a CRLF copy could never match a clone or a CI runner.

The staged requirements file was derived from `requirements.txt` instead of
repeating the pins: the copy had drifted to fastapi 0.165.0, uvicorn 0.54.0,
opentelemetry-api 1.45.2 and tree-sitter-language-pack 1.27.4 while the
repository shipped 0.165.1, 0.55.0, 1.45.3 and 1.28.1. A test now compares the
two lists.

The console fixes from this round: the light-theme muted text (`CRAFTED BY`,
subtitle, skip label) moved from 5.39:1 to 6.68:1 on `--bg` and 6.22-7.34:1 on
the panel tokens, pinned by a luminance test; the splash live region now names
the step in progress instead of the next one; Tab/Shift+Tab cycle inside the
splash dialog; and axe-core reports zero violations at 390x844 and 1280x800 with
`target-size` enabled. `chart.js` lost 439 lines to six modules under
`web/src/chart/` (geometry, palette, scale, render, legend, tooltip) behind the
same exported API.

Coverage after the added tests: statements 96.4% (7,871/8,094) and branches
93.0% (2,017/2,168) against 95.5% and 89.6% before; the project's own gate
(`coverage.py`, minimum 94.0% and 88.0%) passes. The suite is 1,235 tests plus 6
skips, the page is 383,870 bytes, and the front end is 389 tests at 96.29%
statements / 86.46% branches.

Operations: `.github/workflows/uptime.yml` probes the production alias every 15
minutes (shell is static and fast, `/api/status` answers, anonymous writes still
401) and fails the job, so GitHub mails the owner; `scripts/deploy_vercel.ps1`
is the deploy path; `scripts/enable_branch_protection.ps1` applies the branch
rule the repository expects and reads it back. `docs/BRANCH_PROTECTION.md` now
records both halves of what is observable: GitHub printed the bypassed required
check on a push to `main` (so the rule exists and names "CI required gate"), and
the same push was accepted (so the account can bypass it, which means
`enforce_admins` is still off); reading the rule over the API still returns 404
for this non-admin automation credential, so the values themselves stay
unverified until an admin runs the verify script.

## [2.0.0] - 2026-12-04

### The first screen is the splash from article-finder, with its defects fixed - 2026-12-11

The console used to open straight onto half-loaded panels. It now opens on the
same brand moment as `mk18-article-finder`: a ringed emblem, `MK18.DEV` set in
the self-hosted Palandis face, the `ASTRACORE` wordmark, a nine-bar symmetric
wave and one line naming the work in progress.

The three defects of that screen were fixed rather than carried over. The
progress bar counted unrelated events and reached 100% on its own; this one has
no percentage, no counter and no progressbar role - it names the two waits it
actually performs (`آماده‌سازی فونت`, `اتصال به رصدخانه`) and then `آماده`. The
skip control was a small glyph; it is a 44×44 px button named `رد کردن`, focused
on arrival, and the console behind it is `inert` until it leaves. The wave was
driven by an animation runtime on the main thread; it is now one CSS keyframe on
`transform`, and the package has no animation dependency at all.

The clock follows real work instead of a fixed six seconds: the first visit gets
a 1.4 s beat, a repeat visit in the same session 0.4 s, a hard cap of 2.6 s even
if the server never answers, one 200 ms beat under `prefers-reduced-motion`, and
a dismiss on click, pointer, `Escape`, `Enter` or `Space`. Palandis ships inside
the page as a base64 `@font-face` (2.9 kB, no network request, `font-display:
swap`), and `?nosplash=1` is a documented off switch for screenshots and for
people who do not want a splash.

Measured in Chromium against the built page on this machine, one run: splash
painted and gone in **1,518 ms** on a first visit and **1,029 ms** on the second
load of the same session, pointer dismiss **446 ms** (of which 320 ms is the
fade), reduced motion gone **614 ms** after navigation with **0** running
animations, CLS **0.0002**, **5** requests for the whole page, no font request,
no console error, and axe-core reports **0** violations on the splash itself.

The suite pins the contract: 24 jsdom tests for the splash (dismissal paths,
storage that throws, a media query that throws, the font step settling or timing
out, the 44 px target, inertness, focus handoff, the cap and the repeat) plus
source guards (no animation runtime, the face is self-hosted, the skip target,
and the splash mounting from the shell rather than from `App`), and one
real-browser test that measures the first and repeat visits, audits the splash
with axe, and proves the console is clickable once it leaves.

Verified on the production deployment
(`sl-astracore-eight.vercel.app`, deployment `sl-astracore-e221pknva`) with no
token in the browser: the splash paints, `document.fonts.check('16px Paladins')`
is true, the skip control measures 44×44 px, the console is `inert` behind it,
axe reports **0** violations, the console takes focus back on `repoSelect` when
it leaves, and the page logs no error. Anonymous reads answer `200`
(`/api/status`: 1 repository, 3,438 nodes, 3,945 edges), `/api/providers/config`
answers `401`, and `POST /api/repos/add` answers `401`. `/?nosplash=1` renders
no splash at all.

The honest gap on that deployment is the function, not the splash: navigation to
first paint measured **6.3 s** cold and **9.1 s** on a later cold instance (the
page is served by the same function that imports the indexer), and the splash's
own beat is capped at 2.6 s regardless. A warm load left the splash painted for
**2.3 s** (cap plus fade) and a second page load in a new context for **2.3 s**
in page time. That cold start is the largest remaining number in this report and
is not something a splash can hide.

### Reads are public, writes need a token - 2026-12-11

The dashboard demanded a bearer token to read status, the graph and the event
stream, so a page whose job is showing a graph opened behind a password prompt.
The public link now opens: `GET`/`HEAD`/`OPTIONS` are served to an anonymous
visitor as a viewer, and only a request that changes state - registering a
repository, applying a patch, running the agent, saving provider settings -
needs the token. Provider configuration stays private even as a read, because it
names the model endpoint and whether a key exists; so does `/openapi.json`'s
predecessor rule, which is now public like `/docs` since the schema carries no
data. A write that arrives without a token answers `401` with the reason, and the
page asks for the token once, retries once and then stops instead of retrying on
every request. The full-screen "token expired" overlay is gone with the state
flag behind it; the stream connects anonymously and reports a refused read as a
message.

The suite now pins the split: anonymous reads succeed, anonymous writes get
`401`, a wrong token is anonymous rather than privileged, a query string cannot
authenticate a write, and every write route is discovered from the app's own
routes and called without a token. 1,025 passing tests (6 skipped) at 94.3%
statements (7,456 / 7,802) and 89.6% branches (1,877 / 2,094) over `astra/`; the
dashboard is 348 tests in 21 files at 95.94% statements / 85.81% branches /
97.5% functions / 98.39% lines.

### Gates that measure the shipped tree - 2026-12-09

The deployed function indexed the repository at import time, so every cold
start spent its budget before it could answer a request, and the upload left
`.astraignore` behind, so the hosted graph indexed `_vendor/` (duckdb, click,
anyio) instead of the project. Registration is now O(1) and the index is built
on the first data request behind a lock; `.astraignore` ships with the function.

Three functions above the new complexity ceiling were split instead of
exempted: `apply_review` 25 → 6, `build_task_context_pack` 31 → 8 (its
closures became module-level helpers), `_index_locked` 27 → 17. Ruff now fails
a pull request above a cyclomatic complexity of 20, a ratchet recorded in
`ruff.toml`.

The dashboard suite grew to 348 tests in 21 files, measured at **95.94%
statements / 85.81% branches / 97.5% functions / 98.39% lines**, and the
Vitest floors were raised to 95 / 85 / 96 / 98 so the numbers can only move up.
An axe-core suite now renders the top bar, explorer, dock and panes and asserts
zero violations; a deliberately broken control keeps it honest. The Python
suite measured 1,025 passing tests (6 skipped) at 94.3% statements (7,456 /
7,802) and 89.6% branches (1,877 / 2,094).

`CODE_OF_CONDUCT.md`, `.github/CODEOWNERS` and `.editorconfig` join the
repository hygiene files, and `CONTRIBUTING.md` now reports the coverage the
gate actually enforces instead of an older baseline.

The React dashboard and the hardening that made it verifiable.

### The console is rebuilt as an instrument - 2026-12-06

The dashboard was dense but not legible. Six equal KPI boxes read as a table,
the bottom drawer cut its own tabs on a tablet, tree rows were 26 px tall with
one icon for every file, and the chart drew 180 of 2,372 nodes with no labels,
so the centre of the page said the least.

The shell is now a single instrument surface: a 58 px command bar, a KPI strip
that steps from six columns to three to two, a three-pane workspace and a
console drawer that folds to its tab strip when the viewport is short. The
inspector opens on a repository summary with KPI tiles and a graph-density
bar, and switches to links-in/links-out, dependencies and blast radius once a
star is selected. Tree rows carry their file kind - code, test, doc, config -
and the search field reports `n of total` while filtering.

The chart was rewritten around the same contract: phyllotaxis seeding, a
cooling force layout with distance-capped repulsion, curved edges cached as
depth buckets, per-colour glow sprites instead of `shadowBlur`, collision-tested
labels with leader lines, and a 240-node sample instead of 180 so the graph has
structure rather than a single hub. Selected stars get a double ring,
neighbours stay lit and the rest fade. The layout has no rim clamp: clamped
stars used to collect into an evenly spaced bead necklace along the canvas
edge, and the camera now frames the cloud instead. The page's decorative drift
and spark animations were removed: they kept the compositor busy every frame
(33.6 ms vs 16.4 ms per frame measured) and the chart itself costs about 2 ms.

### The hosted tree describes the repository - 2026-12-07

Serving the app from `/var/task` exposed four things a checkout hides:

- The explorer listed the directory it was mounted in: a `task` root and 1,185
  entries, including the function's own `_vendor` dependencies, next to "274
  files indexed". It now applies the scanner's `.astraignore` rules and takes
  its root name from the repository record.
- `scripts/prepare_vercel.py` copied the working tree, so a Windows
  `desktop.ini` and a screenshot left behind by a test shipped as source. It
  stages `git ls-files` instead.
- The chart sample grew from the highest-degree node, and on the deployed tree
  that node was `tests/vendor/axe.min.js` (553 KB, 193 definition edges), then
  `naming:snake_case` (202 links). Generated bundles and derived annotations no
  longer seed the sample; they stay in the graph and can still appear as
  neighbours.
- The snapshot exporter still captured `limit=180` after the chart began asking
  for 240, so an exported page had no graph at all. Both numbers are one
  constant now, with a test that compares it to the client.

The browser suite's legibility check also caught the new shell: the micro-type
was 9.5-10.5 px. Every rendered label is at least 11 px again.

Verified at 390, 768, 1024 and 1440 px: no horizontal overflow, zero axe
WCAG A/AA violations, seven icon-only console tabs on a phone, `prefers-
reduced-motion` honoured. The hosted build was re-deployed and checked on
https://sl-astracore-eight.vercel.app: page hash equals the local bundle,
240 stars / 635 links, 273 files / 3,193 nodes / 3,597 edges, LIVE pill,
`stream: live`, zero console errors and zero 4xx. The full Python suite is
990 passed, 6 skipped.

### The dashboard can be hosted as a live server

The published page used to be a recording: `astra/snapshot.py` captured every
response and the page replayed the files, so "Add repository", context packs and
agent runs explained that they needed a server. `api/index.py` and `vercel.json`
now deploy the FastAPI app itself as a Python function. The function indexes the
deployed tree at cold start (2 s for 269 files), keeps its graph database and
registry under `/tmp/astra` because the function filesystem is read-only, and
serves the same routes the local server does.

Two things had to change for a hosted instance to be usable rather than
merely reachable:

- A link can carry the access token as `?token=…`. The page adopts it at boot
  and strips it from the address bar immediately, so it does not stay in
  history or leak through a referrer.
- The cross-origin guard compared `Origin` only against loopback names, so
  every POST from a tunnel or a real hostname was refused with 403. It now also
  accepts an `Origin` whose host equals the request's own `Host`; a foreign
  origin still fails both checks, and a lookalike host is refused.

### Hardening - 2026-12-04

No user-facing feature and no route change: the dashboard keeps the same DOM
contract, which is why the browser suite passes unchanged. This part is about
the things that made a quality claim impossible — no front-end checks, a
1,659-line component file, DOM access scattered through the controllers, and a
build that CI never reproduced.

### Front-end tooling that CI actually runs

`web/` now has ESLint (flat config), Prettier, an incremental `tsconfig.json`
that type-checks the pure modules (`format.js`, `store.js`, `api.js`, `dom.js`)
with `checkJs` instead of pretending the JSX tree is typed, and Vitest with v8
coverage thresholds (80% statements/lines/functions, 75% branches). Measured on
this tree: 54 unit tests, 96.7% statements, 95.7% branches over the checked
modules. A new CI job runs `npm ci`, lint, formatting, types, tests, `npm run
build`, and then `git diff --exit-code dashboard_real.html`: a source change
that was not rebuilt can no longer ship a stale page. `npm audit
--audit-level=high` and an npm Dependabot entry close the supply-chain gap the
pip job already covered.

### The dashboard source is split by feature

`App.jsx` went from 1,659 lines to a 100-line shell over `ui.jsx`, `Stats`,
`Topbar`, `Explorer`, `Workspace`, `Panes`, `Dock`, `Footer` and `Overlays`.
All imperative DOM access (theme attribute, focus return, the file tree's roving
tab stop, visibility) moved into `web/src/dom.js`; `controllers.js` no longer
names `document` at all, and a static test keeps it that way. `ErrorBoundary`
catches a render fault and shows a readable page instead of unmounting the app.

### Claims turned into tests

- `prefers-reduced-motion: reduce` is measured in computed style in a real
  browser, with a moving control so a page that never animates cannot pass.
- `dashboard_real.html` has a raw (420 KB) and gzip (130 KB) budget plus a
  single-file audit, so the committed bundle cannot quietly double.
- `web/package.json`'s version is asserted equal to `astra.__version__`.

### React rewrite and graph-sample work - 2026-12-04

The dashboard source is now a React application. The 3,283-line single file was
a script, a stylesheet and a page in one. It is now a Vite + React 19 app under
`web/`, built back into the same self-contained `dashboard_real.html` that
`astra serve` and the static exporter already ship.
`vite-plugin-singlefile` inlines the JS and CSS, so the published artifact has
the same shape as before; CI still needs no Node toolchain.

The DOM contract did not move: every id, role, class and data attribute the
browser suite asserts on was preserved, which is why `tests/test_ui_browser.py`
passes unchanged. The components own the shell, state, tabs, modals, palette,
explorer, chart chrome and every panel; `web/src/chart.js` keeps the canvas
engine and its keyboard/pointer contract. `dangerouslySetInnerHTML` and
`innerHTML` are absent by construction, and `tests/test_dashboard_frontend.py`
now runs its static assertions against `web/src`.

Also new:

- An animation layer: staggered panel and stat entrances, count-up statistic
  values, pane cross-fades, legend and file-row reveals, a pulsing live dot,
  modal/palette/toast transitions and a slow star-field drift. All of it is
  opacity/transform only, and `prefers-reduced-motion` switches the whole layer
  off at the stylesheet level.
- `web/build.mjs` rebuilds the page and refuses to write it without the
  `<!--ASTRA_SNAPSHOT-->` marker, so a build cannot silently break snapshot
  export.

Verified by [CI run 47259552181](https://github.com/mk18dev/SL-AstraCore/actions/runs/47259552181)
on `99f4aea`: all 17 jobs green, including the browser UI matrix on Chromium,
Firefox and WebKit. The UI rubric, the axe results and the contrast
measurements are in `docs/UI_AUDIT.md`.

### Published-snapshot fix - 2026-12-04

The dashboard linked its favicon, icon set and web manifest from the domain
root (`/favicon.ico`, `/static/icons/...`, `/manifest.webmanifest`). That works
for `astra serve` at `/`, but Pages publishes this project under
`/SL-AstraCore/`, so every one of those requests 404ed: no tab icon, no
apple-touch icon, and WebKit logged a missing manifest on each load. The
template now uses relative links, so it works at the root and under any
sub-path. Two export tests guard it: the head may not contain a root-absolute
asset link, and every linked asset must exist inside the snapshot.

### Visual design pass - 2026-12-03

The console was rebuilt from a flat table into an instrument deck: a fixed CSS
star field (four gradient layers, no images), a serif brand lockup, a
live-status pill bound to `setStreamState`, numbered stat cards, panel chrome
with an inset highlight, and a chart that sizes and brightens its stars by
degree, rings its hubs, gives each star one specular dot and puts every label
on a backplate. The chart's nebula and vignette are CSS behind the transparent
canvas, and 72 degree ticks were added to the graticule. Nothing new is
invented: the pill, cards and stars read the payloads the page already had.

The pass found a real layout defect: at 1024px the single-column `.wrap` grid
sized its column by min-content, so `.main` rendered 1043px inside a 1024px
viewport and the graph and inspector panels crossed the edge. A `minmax(0,1fr)`
column fixes it.

Measured after the change: axe 0 violations in both themes, at 390 wide and in
all three dialogs; no page scroll at 1440/1280/1120/1024/768/390/320; no
element crossing the edge; 0 console errors; no text under 11px. A disabled
primary button was 2.3:1 because it faded with `opacity: .45`; it now uses
solid disabled colours (9.67:1 dark, 5.16:1 light) and the browser suite audits
that state. The audit also waits for entrance animations to settle, because a
140ms fade left the dialog translucent and axe measured a blended 3.35:1 in
Firefox. The published
snapshot was rebuilt from the same file and redeployed; the live `index.html`
matched the `gh-pages` blob byte for byte (244,808 bytes,
`sha256 7169e7fdaa03…`).
Scores are in `docs/UI_AUDIT.md`.

### Static snapshot export - 2026-12-03

The dashboard can now be published as a read-only snapshot on a static host
(`astra/snapshot.py`, `python -m astra.snapshot`). It captures the responses the
page requests — repo status, explorer, star chart, and both inspector answers per
chart node — and the page reads them through the same `api()` function, marked by
a banner and `stream: snapshot`. Actions that need the backend report that the
data is not captured instead of failing silently.

Covered by `tests/test_snapshot_export.py` (key normalisation, manifest,
per-node answers, stale-output replacement) and a real-browser test that serves
the export from a plain file server with the API off.

The snapshot of this repository is published at
<https://mk18dev.github.io/SL-AstraCore/> from the `gh-pages` branch, which
replaced the earlier screenshot page. `docs/HOSTING.md` has the rebuild steps.

Within the dashboard work, two audit items were closed on 2026-12-02.

### Cross-engine browser coverage - 2026-12-02

The real-browser suite now names its engine through `PLAYWRIGHT_BROWSER`, and
the CI `ui` job runs the same eight assertions on Chromium, Firefox and WebKit.
That found a real defect: WebKit does not focus a button that the pointer
presses, so a dialog recorded `<body>` as its opener and dropped focus on
close. A captured pointer trigger is now the fallback, and the add-repository
and model dialogs return focus in every engine.

The model dialog also keeps its fields disabled until the saved config lands
and ignores a late response after it closes or reopens, so a typed endpoint
can no longer be overwritten by a stale load.

### Accessibility audit - 2026-12-03

axe-core 4.10.2 is vendored under `tests/vendor/` and the browser suite now
runs a real audit on six states: the populated console in both themes, the
add-repository and model-settings dialogs, the command palette, and a 390x844
viewport. Closing it meant fixing three findings, not suppressing them:

- the page had no level-one heading, so the brand name became the `h1`;
- `#explorerBody` declared `role="tree"` even while showing "No repository
  open" or a filter with no matches, so the role is now applied only when
  treeitem rows exist;
- the delayed first focus of a dialog could land after the person had already
  reached a field, sending the next keystrokes to the wrong input. It now
  skips focus when the active element is already inside the dialog.

### Distribution name - 2026-12-03

`[project].name` is `sl-astracore` because `astra` and `astra-core` are already
owned on PyPI. The import package is still `astra`, and a test pins the
declared name so the pending trusted publisher cannot drift. Uploading still
requires the pending publisher and the `pypi` environment on the owner's
accounts; see `docs/PUBLISHING.md`.

### Custom icon set — 2026-12-02

The dashboard's icons were redrawn for its own "Observatory console" surface
instead of library-shaped paths: one inline 25-symbol sprite, 24-unit canvas,
1.7 stroke, round joins, and a 55%-opacity calibration tick as the recurring
detail. `ICONS.md` records the rules, sizes, shared parts and decisions; the two
26px empty-state symbols have their own 32-unit drawings. A frontend test
asserts every `<use>` resolves to a symbol, and the real-browser test asserts
the visible icon hosts have a non-zero box.

### Provider protocols and role tokens — 2026-12-02

Measured on this working tree: 949 non-UI tests passed (6 skipped), 7 real
browser tests passed, coverage 95.2% statements / 90.7% branches, and the strict
KPI suite passed. Ruff and mypy (107 files, Windows and `--platform linux`) are
clean.

- **Native Anthropic and Gemini.** `astra/providers.py` now speaks three
  protocols instead of assuming OpenAI: OpenAI-compatible chat completions,
  the Anthropic Messages API (`x-api-key`, `anthropic-version`, content blocks)
  and Gemini (`x-goog-api-key`, `generateContent` / `streamGenerateContent`,
  content parts with thinking parts skipped). `build_provider()` refuses an
  unknown protocol rather than silently sending the key to an OpenAI URL. The
  settings panel offers all three and fills the right endpoint/model defaults.
- **Role tokens.** New `astra/auth.py` maps `ASTRA_TOKEN` to admin,
  `ASTRA_OPERATOR_TOKEN` to operator and `ASTRA_READONLY_TOKEN` to read-only.
  Reads are viewer-level, agent/patch/replay are operator-level, and provider
  settings plus repository registration are admin-only. The middleware returns
  `401` for a missing/unknown token and `403` for an insufficient role; tokens
  are compared with `hmac.compare_digest` and the search never short-circuits.
  `tests/test_auth_roles.py` exercises both status codes over the real app.

Confirmed by [CI run 46866536352](https://github.com/mk18dev/SL-AstraCore/actions/runs/46866536352)
on `be9bc16`: all 15 jobs green, including the Linux, macOS and Windows test
matrix, the real-Chromium UI job, the strict-KPI benchmarks job and the
aggregate required gate.

### Hardening — 2026-12-01

Measured on this working tree: 923 non-UI tests passed (4 skipped), 6 real
browser tests passed, coverage 95.4% statements / 90.9% branches, and the strict
KPI suite passed. Every fix below has a regression test in
`tests/test_audit_regressions.py` unless another file is named.

Confirmed by [CI run 46755297919](https://github.com/mk18dev/SL-AstraCore/actions/runs/46755297919)
on `cda370f`: all 15 jobs green, including the Linux, macOS and Windows test
matrix, the real-Chromium UI job and the strict-KPI benchmarks job.

- **Keys at rest.** New `astra/secrets.py` seals each provider key with the OS
  keyring, then Windows DPAPI, and only falls back to a `0600` file when neither
  exists. `providers.json` is version 2 with an explicit `scheme`, version 1
  files migrate on load, and the settings API reports `key_at_rest` so a weaker
  backend is visible instead of implied.
- **Streaming.** `OpenAICompatibleProvider.stream()` reads OpenAI-style SSE with
  a 4 MiB ceiling and refuses redirects and mid-stream errors.
  `POST /api/agent/stream` emits `context`, `delta`, `review` and `error`, and
  the AI panel paints deltas as they arrive. A real-Chromium test against a fake
  streaming provider proves the partial reply is rendered before the review.
- **Exact token counts.** `TokenBudget`/`ContextEngine` use `tiktoken` when it is
  installed and the configured model is known; the pack reports the counter name
  in `token_estimator`, so the UI no longer claims an estimate is exact.
- **Relative imports.** The Python adapter kept only `node.module`, so
  `from ..utils import a` resolved to the sibling package and
  `from . import sibling` was dropped. The dotted form and `level` now reach the
  resolver.
- **Incremental analysis.** Enrichment ran only over re-parsed files, so an
  incremental index deleted repository-wide patterns and conflicts. It now sees
  every file the run can see, preserves analytic nodes when enrichment yields
  nothing, and the pattern/conflict graphs are finally populated from stored
  nodes.
- **Context packs.** `IRContextPack` now carries `patterns`, `conflicts`,
  `decisions` and `vault_context`; the selector computed them and the builder
  threw them away.
- **Ranking caches.** Vocabulary and embedding caches are invalidated after a
  successful index, so an edited file stops ranking by its old text.
- **Realtime stream.** The SSE cursor was `len(deque)`, which freezes once the
  log is full; it is now monotonic, with stale cursors recovering the retained
  window instead of stalling.
- **Input limits.** Request bodies are capped at 16 MiB and patch/reply text at
  2 M/1 M characters; a non-integer `from_sequence` is a 400, not a 500.
- **Stable ids.** `lstrip("./")` turned `.env` into `env`; only the real `./`
  prefix is stripped now.
- **TLS and protection.** `astra serve --tls-cert/--tls-key` serves HTTPS.
  Branch protection on `main` is active (force-pushes and deletion blocked,
  direct pushes still allowed) and was confirmed by reading the GitHub API back.

### Added

- **Observatory console redesign.** The single page now has a dark instrument
  theme and a light alternative. The header toggle stores the choice in
  `localStorage` under `astra.theme`, and an inline head script applies it before
  paint. Layout steps from a 4px rhythm, rendered text is never below 11px, and
  the workspace dock shows one panel at a time, reflowing to two columns below
  1180px and one below 720px.
- **Keyboard access.** Explorer items are `role="treeitem"` and respond to
  arrows (focus), `←`/`→` (collapse/expand) and `Enter`/`Space` (activate). The
  tab strip is a `role="tablist"` with a roving tabindex, wrapping `←`/`→`,
  `Home` and `End`. The chart canvas is focusable with `role="img"` and a
  written label; arrows pan, `+`/`-` zoom and `0` fits. `N`/`P` step through the
  visible stars in degree order and a polite live region reads out each star's
  name, type and link count; the stepped star is ringed and labelled. `Ctrl+K`
  opens the command palette, `1`-`7` jump to a panel, and `/` focuses the file
  filter.
- **Pointer and touch chart control.** Wheel zoom is anchored at the cursor,
  pointer drag pans, and a two-finger pinch zooms on touch screens.
- **Connected graph sample.** `/api/graph/sample` now returns a connected
  subgraph via `_connected_sample` in `dashboard_app.py`: it seeds from the
  highest-degree nodes, grows neighbourhoods from them, and keeps only edges
  whose two endpoints are in the sample. The node limit is clamped to 10–600
  (default 50) and the payload is capped at 2,000 edges.
- **Graph-sample tests.** `tests/test_graph_sample.py` checks that edges only
  reference sampled nodes, that the sample is connected from the hub, that a
  small graph is returned whole, that the result is stable between calls, and
  that an edge-less graph still returns nodes.

### Changed

- Empty and failed panels name the state and the next step: the no-repository
  explorer offers an **Add repository** action, and a load failure appends the
  underlying error message.
- `tests/test_ui_browser.py` switches every dock panel and asserts one visible,
  unclipped pane; checks that the page does not scroll sideways at 1440, 1280
  and 390px; checks that no rendered text is below 11px; checks that the theme
  survives a reload; and writes screenshots to `ui-artifacts/`.
- `tests/test_dashboard_frontend.py` anchors its tree-keyboard assertion on the
  `treeNodeMarkup` handler and the tree-item `keydown` block, so it no longer
  passes on an unrelated earlier `ArrowDown` listener.

### Fixed

- **Stale patch text could be applied to another file.** Selecting a second file
  kept the first file's diff and an enabled **Apply** button until the new
  response arrived, and the apply path did not check that the text came from the
  current analysis. The body now clears and disables on selection, responses are
  sequence-guarded, an edit after analysis forces a fresh one, and apply refuses
  an analysis of different text.
- **Modals did not trap Tab.** The add-repository dialog and model settings now
  cycle focus inside the dialog and return it to the trigger on close.
- **The file tree was not roving.** Every row was a Tab stop; now exactly one
  row is, and the arrow keys move that stop.
- **Process memory showed 0.00 GB twice a cycle.** The health poll rendered with
  no memory figure and overwrote the status reading; the last real value is kept.
- **Chart labels collided with stars and with each other.** Names get a dark
  halo, an ellipsis instead of a mid-word cut, and the label count adapts to the
  chart width.
- **Stat strip left a dead column** when the optional warnings card was hidden,
  and the last-scan value used a different type size; the strip now fills its
  row evenly.
- **Dock tabs were unreachable on narrow screens** with mouse only; the strip
  now shows a scroll affordance and keeps horizontal overscroll contained.
- **The chart encoded type by colour alone.** The legend and inspector already
  named the type, but a screen-reader user had no way to reach an individual
  star. `N`/`P` now walk the visible stars in degree order, a polite live region
  reads "name, type, N links", and the stepped star gets a ring and a label.
- **Reduced motion made shimmer and pulse run at 1000 Hz** instead of stopping
  them.
- **Light theme's muted text sat on the AA boundary**; it is one step darker.
- **Clicking a file overwrote a question being typed** in the context field; the
  automatic value only replaces an empty or page-filled field.

## [1.1.0] — 2026-11-29

A hardening release. No public API was removed; the dashboard and CLI keep
their shapes, and the changes below make the existing behaviour honest and
safe.

### Added

- **Multi-language review.** An edit is now syntax-checked in the language of
  the file it names — Python via `ast`, JavaScript/TypeScript/TSX, Go, Rust,
  Java, C, C++, C#, Ruby, PHP and Markdown via tree-sitter, with a text
  fallback when a grammar is unavailable. C headers are accepted if either the
  C or C++ grammar accepts them.
- **Durable repository registry.** `runtime.db` beside the per-repo graphs
  remembers registered repositories, so a new process no longer re-indexes
  everything. A failed or corrupt registry degrades to in-memory operation.
- **Durable edit backups.** Applying a reviewed edit writes a recovery copy
  under `<repo>/.astra/backups/<stamp>/…` and keeps the last twenty.
- **Branch coverage gate.** `coverage.py` measures branch coverage with the
  `coverage` package, writes JSON/TXT reports, and fails below 94% statements
  or 88% branches. The standard-library tracer remains a line-only fallback and
  says so.
- **Local hashing embeddings.** `astra.context.embeddings` provides a small
  n-gram embedder used as a bounded cosine tie-break in ranking, so a query
  survives a typo without shipping a model.
- **Import edges for every parsed language.** Go, Rust, Java, C#, C/C++, Ruby
  and PHP imports used to be recorded on the file node and never resolved, so
  the graph knew an import existed but not where it pointed. Each ecosystem now
  has its own rule (`astra/resolver/language_paths.py`): Go package suffixes,
  Rust `crate::`/`mod.rs`, Java and PHP namespace paths, C# namespace
  directories, and C/C++ includes relative to the including file. Every rule
  returns an answer only when exactly one file matches.
- **Markdown reaches the graph.** Headings become concept nodes and
  `[[wiki links]]` become edges: a link ending in a code extension is a
  `REFERENCES` edge to that file, anything else is a `LINKS_TO` edge to the
  matching heading. The regex for this existed but was never applied, and the
  concepts were never promoted to nodes, so the documented wiki-link behaviour
  was not in the graph at all.
- **Ground truth per language.** `tests/test_graph_ground_truth.py` indexes one
  small corpus for each of the ten supported languages and compares symbols,
  line numbers, recorded import strings, resolved edges and containment against
  a written expectation, with equality on the edge set so a fabricated edge
  fails too.
- **Retrieval-quality gate.** `tests/test_retrieval_quality.py` indexes a
  ten-file corpus with one known answer per question and fails if mean
  reciprocal rank drops below 0.80 or top-1 below 0.70. Measured on this
  corpus: MRR 0.94, top-1 0.89. Coverage proved the ranker ran; this proves it
  ranks.
- **Real-browser dashboard test.** `tests/test_ui_browser.py` starts uvicorn,
  drives Chromium through the dashboard, and asserts on painted canvas pixels,
  the parser counts read from `/api/status`, and a rendered context pack. It is
  skipped when Playwright is absent and runs in its own `ui` CI job, so the
  matrix jobs stay browser-free.
- **Python 3.13** in the CI matrix and in the package classifiers.
- **PyPI publishing path.** `release.yml` can upload the validated sdist and
  wheel through PyPI trusted publishing (OIDC, no stored token); see
  [docs/PUBLISHING.md](docs/PUBLISHING.md) for the one-time setup.
- **Public `/docs` index.** A route listing the API surface is readable without
  a token; `/openapi.json` stays protected.
- **Security headers.** CSP, `X-Frame-Options`, `X-Content-Type-Options`,
  `Referrer-Policy` and COOP/CORP are attached to responses.
- **`__version__`** on the package, read by `pyproject.toml` as the single
  source of truth.

### Changed

- **DuckDB upserts use `ON CONFLICT … DO UPDATE`.** `INSERT OR REPLACE` is
  rewritten internally into delete + insert, which measured ~1.7x slower per
  statement and churns the primary index.
- **Review refuses instead of guessing.** An empty anchor, an anchor that
  occurs more than once, an edit that changes nothing, and an edit that would
  not parse are refused before any write.
- **Patch endpoints use the safe path** with fingerprints, ambiguity checks and
  syntax validation, so `POST /api/patch/apply` cannot write a stale or
  ambiguous edit.
- **`astra serve` defaults to port 8780**, matching Docker, the README and the
  dashboard URL.
- **`astra context` and `astra propose` accept `--refresh`** and reuse the
  stored graph instead of re-indexing on every invocation.
- **Indexing keeps less in memory** — only changed file contents are retained;
  hashes are computed while reading.
- **Token accounting is honest.** `estimated_tokens` is the pack's own estimate,
  `token_budget` is the cap, and `truncated` reports when the first exceeds the
  second. The dashboard labels the number accordingly and reads parser counts
  from the live registry instead of a hard-coded list.
- **Provider traffic refuses redirects**, so a bearer key is never replayed to
  a host named in a 30x response.
- **The execution journal tolerates corruption** — invalid lines are counted
  and skipped, and `repair()` rewrites the file without them.
- **mypy is stricter** (`check_untyped_defs`, `warn_return_any`,
  `warn_redundant_casts`, no implicit optional, strict equality) and clean over
  104 files, which surfaced two real bugs: a `Path`/`str` comparison in the
  import resolver and `asdict()` on non-dataclass types in the export engine.
- **`orchestrator.py` is split.** Incremental reconstruction, the filesystem
  walk and the identifier helpers moved to `astra/runtime/reconstruction.py`,
  `astra/runtime/scanning.py` and `astra/runtime/support.py`. The class keeps
  `_scan_repo_files` and `_reconstruct_for_resolution` as thin delegations, so
  the public surface and subclass hooks are unchanged while the file drops
  roughly 200 lines.

### Fixed

- **The import resolver takes the repository root explicitly.** It used to infer
  a root from the deepest path the parsed files share, which is wrong whenever
  the corpus is a slice of the tree: two Java files under `com/shop/app` and
  `com/shop/billing` share `com/shop`, so every relative path was shifted and no
  import matched. The orchestrator now passes the real root.
- Python edits now report `added_lines` / `removed_lines` instead of only
  symbol names.
- The context engine no longer shares one budget between the graph walk and the
  output cap, so later keyword matches survive.
- A re-index deletes genuinely stale edges while keeping edges that only touch
  a file this run could not read.
- Test isolation: the suite uses a per-test `ASTRA_HOME`, so it never reads or
  writes the real `~/.astra`.

### Tests

- 869 passing, 5 skipped in the matrix `test` job (which deselects `ui`);
  the `ui` job adds the real-browser test, and the `performance` job runs the
  seven KPI benchmarks separately.
- Measured locally with Playwright present: 870 passed, 5 skipped.
- 95.7% statement coverage (6,157 / 6,350) and 90.9% branch coverage
  (1,557 / 1,712) over `astra/`.
- New suites: per-language graph ground truth, the import-resolution rules for
  seven ecosystems including their ambiguity cases, and markdown wiki-link
  semantics.
- New suites cover the graph mutator and path policy, the patch analyser's line
  mode, resolver edge cases, the context selector and builder, the scanner's
  streaming and failure paths, storage edge cases, ignore/checkpoint rules,
  registry restore, and tree-sitter syntax judgement.
- The KPI benchmark passes with `STRICT_KPI=1` on Windows as well as Linux.
  The last local run measured 0.037s for a 100-node batch, 0.80s for 100 single
  upserts, 0.10s for a 50-file context query and 0.15s for the 10-file
  pipeline. One ceiling - 100 single-row upserts, which DuckDB commits one
  statement at a time - scales by platform (2.5x on Windows, 1.5x on macOS)
  because that commit path is several times dearer there; the Ubuntu limit that
  CI enforces is unchanged.
- Verified against the published repository: CI run
  [#46267048251](https://github.com/mk18dev/SL-AstraCore/actions/runs/46267048251)
  passed all 15 jobs on the code commit `168d809` (Ubuntu, macOS and Windows
  with Python 3.11, 3.12 and 3.13, plus Docker, CodeQL, dependency audit,
  benchmarks, the real-browser UI job and the aggregate gate).

## [1.0.0]

Initial public baseline.
