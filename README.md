<div align="center">

<img src="docs/logo.png" width="128" alt="SL-AstraCore logo"/>

# SL-AstraCore

**Repository Observatory — turn any codebase into a navigable knowledge graph**

Scan → Parse → Graph → Enrich → Context Packs, behind a live star-chart dashboard.

[![CI](https://github.com/mk18dev/SL-AstraCore/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/mk18dev/SL-AstraCore/actions/workflows/ci.yml)
[![mypy](https://img.shields.io/badge/mypy-clean-blue)](#quality)
[![ruff](https://img.shields.io/badge/ruff-clean-blue)](#quality)
[![Python](https://img.shields.io/badge/python-3.11+-informational)](https://www.python.org)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-windows%20%7C%20linux%20%7C%20macOS-lightgrey)](#install)

</div>

---

**SL-AstraCore** indexes a repository into a persistent knowledge graph — files,
functions, classes and their import relationships — then answers natural-language
queries with ranked, token-budgeted context packs ready to hand to any AI coding
agent.

The dashboard renders your repository as a **star chart**: every file is a star,
every import a constellation line, patterns and conflicts are marked in the log.

## Features

- **11 parser adapters over 22 file extensions** — Python via `ast`; JavaScript, TypeScript, TSX, Go, Rust, Java, C, C++, C#, Ruby and PHP via tree-sitter; Markdown headings become concepts and `[[wiki links]]` become graph edges
- **Import edges across ten languages** — Python packages and relative imports, JS/TS relative specifiers, and Go, Rust, Java, C#, C/C++, Ruby and PHP each resolved by their own rules. An ambiguous module resolves to nothing rather than to a guess
- **Persistent knowledge graph** — DuckDB (default) or SQLite, incremental indexing with atomic batch upserts
- **Graph enrichment** — design-pattern detection (`repository`, `factory`, …), naming-convention analysis and cross-module naming-conflict detection, all wired into the index pipeline
- **Context engine** — intent analysis, keyword/seed ranking, BFS dependency expansion, hard token budgets
- **Model provider** — configure an OpenAI-compatible, Anthropic or Gemini endpoint from the dashboard (hosted APIs or a local Ollama/llama.cpp); replies stream token by token, the key is never returned by the settings API, and it is sealed at rest with the OS keyring or Windows DPAPI (a `0600` file only when neither backend exists)
- **Role-scoped dashboard access** — reads are public, so the page opens with no
  prompt; an admin token for writes, plus optional operator and read-only tokens;
  non-admin tokens get `403` on the actions they must not take
- **Agent loop** — builds repository context, calls the configured model, reviews proposed edits against real files, and refuses unanchored or unparsable changes; applying is a separate, explicit step
- **Live dashboard** - a React 19 app built into a small HTML shell plus content-hashed JavaScript and CSS under `static/assets/`: SSE event stream, interactive canvas star chart, file explorer, patch review, an AI review panel that paints the model reply as it streams, a custom inline icon set drawn for the console surface, execution monitor, telemetry sparklines, dark and light themes, keyboard navigation for the explorer, tab strip and chart, and an animation layer that honours `prefers-reduced-motion`

## Install

Requires Python 3.11+.

```bash
git clone https://github.com/mk18dev/SL-AstraCore.git
cd SL-AstraCore
pip install -e ".[dev]"
```

`requirements.txt` pins the runtime and `requirements-dev.txt` pins the test
and check tooling at the versions CI uses; the `dev` extra installs both. A
plain `pip install -e .` is enough to run the app, but the test suite needs the
extra (`httpx2`, `pytest`, `ruff`, `mypy`, `coverage`).

The distribution name reserved on PyPI is `sl-astracore` (the import package
stays `astra`); no upload has happened yet — see `docs/PUBLISHING.md`.

Or run everything in Docker:

```bash
docker compose up --build     # dashboard on http://localhost:8780
```

### Front-end

The dashboard source lives in `web/` (React 19 + Vite, split by feature:
`App` is a shell over `Topbar`, `Stats`, `Explorer`, `Workspace`, `Panes`,
`Dock`, `Footer`, `Overlays`; `controllers.js` owns fetching and policy, and
`dom.js` is the only module that names `document`). The build writes a small
HTML shell (`dashboard_real.html`, about 1 KB) and content-hashed JS/CSS under
`static/assets/`; all of it is committed so a Python install never needs Node:

```bash
cd web
npm ci
npm run check      # lint, format check, types, unit tests + coverage
npm run build      # writes ../dashboard_real.html and ../static/assets/*
```

`web/build.mjs` moves the module script to the end of `<body>`, refreshes
`static/assets/` (stale hashes are removed), and fails the build if the
`<!--ASTRA_SNAPSHOT-->` marker or a referenced asset is missing - that marker is
where snapshot export injects its data. Serving, snapshot export and the wheel
all consume the built shell and its assets, not the source tree. CI reproduces
the build and fails on any diff in `dashboard_real.html` or `static/assets/`, so
a source change cannot ship a stale page. The shell revalidates with an ETag
while the hashed assets are cached for a year (`immutable` on the edge).

The first screen is a splash (`BootScreen`), mounted from `main.jsx` rather than
`App` so the console stays mountable on its own: a ringed emblem, `MK18.DEV` in
the bundled Palandis face, the wordmark, a CSS-only wave, and one line naming
the wait that is actually in progress. It leaves when the first status payload
has arrived, at 2.6 s at the latest, in 200 ms under `prefers-reduced-motion`,
and on any deliberate gesture; the skip control is a 44 px button named
`رد کردن`. `?nosplash=1` opens the console without it.

## Quick start

```bash
# 1. launch the observatory - the page opens with no token
python dashboard_app.py
#   Open  http://127.0.0.1:8780/
#   Write token: <printed separately in the terminal>

# 2. add a repository from the UI, or use the CLI:
astra index F:\path\to\repo
astra context F:\path\to\repo "how does authentication work"
astra serve --port 8780
```

Serving beyond loopback? Reads are public and writes carry a bearer token, which
over plain HTTP is not a control, so TLS is one flag pair away (both halves are
required):

```bash
astra serve --port 8780 --tls-cert cert.pem --tls-key key.pem
```

### Ask a question and get a reviewed edit

The agent loop takes the answer from whatever model you use, reviews it against
the real files, and writes nothing until you say so:

```bash
# run your model however you like, then review its reply
astra propose F:\path\to\repo "why does charge subtract one" \
    --reply reply.json --emit proposal.json

# read it, then apply it
astra apply F:\path\to\repo proposal.json
```

The same review is `POST /api/agent/propose`, which takes a supplied model
reply. The dashboard's **Run AI review** action uses the configured provider
through `POST /api/agent/run`, builds repository context, and returns reviewed
proposals. Both return diffs, risk, and rejection reasons. An edit whose
`old_text` is not verbatim in the file it names is refused rather than applied,
and `astra apply` refuses a proposal whose file changed since the review.

Open **Model settings** in the dashboard to configure a provider. Three
protocols are spoken natively: OpenAI-compatible chat completions (hosted APIs
or local Ollama/llama.cpp), the Anthropic Messages API, and Google Gemini. Each
uses its own endpoint, auth header and reply shape; selecting one fills in its
default endpoint. Leave the API key field blank to preserve a saved key.
The key is sealed at rest with the OS keyring, or Windows DPAPI where the
keyring is absent, and falls back to an owner-only `0600` file only when neither
backend exists; `key_at_rest` in the settings response says which. It is never
returned by the settings API. Remote endpoints require HTTPS; HTTP is allowed
only for loopback providers such as Ollama.

Reads are public; writes need a token. The graph, status, context, explorer and
event stream are served to anyone who can reach the dashboard, so a shared link
opens with no prompt. Everything that changes state - registering a repository,
applying a patch, running the agent, saving provider settings - requires
`Authorization: Bearer <token>`. The token is minted at startup and printed in
the terminal, or pinned with `ASTRA_TOKEN`; it is never placed in the page.
Two optional tokens narrow what a client may write: `ASTRA_OPERATOR_TOKEN` may
run the agent, apply patches and replay the journal but cannot change provider
settings or add/remove repositories, and `ASTRA_READONLY_TOKEN` is a viewer
token - the same powers an anonymous read already has. A token that is too weak
gets `403`, not a silent success.

Repository data lives in `~/.astra` (override with the `ASTRA_HOME` environment
variable). Each repo gets its own deterministic graph database.

## Dashboard

| Panel | What it shows |
|---|---|
| **Explorer** | full filesystem tree of the registered repo |
| **Star Chart** | knowledge graph as an interactive star map — degree-sized stars, selection reticle, zoom/pan; the sample is a connected neighbourhood grown from the highest-degree nodes |
| **Inspector** | spectral breakdown of the selected node: dependencies, dependents |
| **Context** | live context packs: tokens, nodes, confidence + top-ranked files |
| **Monitor** | pipeline progress from the SSE stream |
| **Patch Review** | per-file review with apply/reject actions |
| **Runtime / Telemetry / Signal Log** | store health, memory gauge, latency sparks, live event feed |

The page has a dark **Observatory console** theme and a light alternative. The
header toggle is remembered across reloads in `localStorage` (`astra.theme`), and
an inline head script applies the saved choice before the page paints. Sizes
step from a 4px rhythm and rendered text is never below 11px; the workspace
dock shows one panel at a time, folds to its tab strip on a short screen, and
the layout reflows to two columns below 1220px and one below 900px.

Motion is a layer, not decoration scattered through the components: panels and
stat cards enter staggered, numeric statistics count up when a poll changes
them, panes cross-fade, legend and file rows reveal, and the live dot breathes.
Every animation is opacity or transform and all of it is off while idle; the
`prefers-reduced-motion` media query disables the rest in one rule at the end
of `web/src/styles.css`. The page-wide drift and spark loops were removed after
they measured 33.6 ms per frame against 16.4 ms without them.

The Explorer tree and the panel tab strip are keyboard operable. Tree items are
`role="treeitem"`: arrows move focus, `←`/`→` collapse and expand a folder, and
`Enter`/`Space` activate. The tab strip is a `role="tablist"` with a roving
tabindex — the active tab is the only one in the tab order — and `←`/`→`,
`Home` and `End` move between tabs. `Ctrl+K` opens the command palette, `1`–`7`
jump straight to a panel, and `/` focuses the file filter.

The star chart canvas takes focus and carries `role="img"` with a written label:
arrow keys pan, `+`/`-` zoom and `0` fits the view. Pointer drag pans, the wheel
zooms around the cursor, and two fingers pinch on touch screens.

The chart no longer draws two unrelated slices of storage. `/api/graph/sample`
returns a connected subgraph: it seeds from the highest-degree nodes, grows
neighbourhoods from them, and keeps only edges whose two endpoints are in the
sample. The node limit is clamped to 10–600 (default 50) and the payload is
capped at 2,000 edges. Empty and failed panels name the state and the next step
— "No repository open yet" with an **Add repository** action, or
"Could not list <repo>" with the underlying message.

### Live on Vercel

The dashboard is also deployed as the real server: `/` is the committed
`dashboard_real.html` served as a static asset, and `api/index.py` is the one
Python function behind every other path. Vercel checks the filesystem before
`rewrites`, so the shell never enters the runtime; the function registers the
deployed tree at import and pays the index on the first data request.

- Live: <https://sl-astracore-eight.vercel.app/> - opens directly, because
  reads need no token
- Writes on that instance need the project's `ASTRA_TOKEN`. Open
  `/?token=<ASTRA_TOKEN>` once: the page keeps it for the tab and removes it
  from the address bar.

```bash
python scripts/prepare_vercel.py --out ../vercel-stage   # source only, hosted deps
vercel deploy --prod ../vercel-stage
```

Two things differ from a checkout, and only two: the hosted profile installs
`requirements.txt` without DuckDB (its Linux wheel alone is larger than the
225 MB function limit, so the instance runs the same schema on SQLite), and its
graph database lives under `/tmp/astra`, so an instance recycle rebuilds it.
`stream:` in the footer reads `live` while the SSE connection is up and
`retrying` while the client reconnects after a function timeout.

### Static snapshot

A static host cannot run the indexer, so the dashboard can be exported as a
read-only snapshot that keeps the same chart, explorer and inspector:

```bash
astra serve --port 8765          # one terminal; copy the printed token
python -m astra.snapshot --token <token> --out dist-snapshot
```

The published snapshot of this repository is
<https://mk18dev.github.io/SL-AstraCore/> — the real page with captured data,
not screenshots. `docs/HOSTING.md` records how it is rebuilt and what a
process-based host such as Railway would need.

The exporter captures every response the page requests — per repository and per
star-chart node — into `data/`, and writes an `index.html` whose `api()` reads
those files instead of a server. A banner and `stream: snapshot` in the footer
say so, and any action that needs the backend (model settings, patch apply,
context packs) reports that it is not captured rather than failing silently.
The output is a plain directory: serve it with any static host.

## Architecture

```text
RepositoryScanner → ParserRegistry → ImportResolver → DuckDB/SQLite
                                                    ↓
                                        Pattern/Conflict Enrichment
                                                    ↓
                       ContextEngine ← RuntimeOrchestrator
                              ↓
                     FastAPI Dashboard (SSE)
```

| Module | Responsibility |
|---|---|
| `astra/scanner` | streaming walk, hash checkpoint resume, ignore rules |
| `astra/parser` | per-language adapters behind one registry; graceful text fallback |
| `astra/resolver` | imports → intra-repo graph edges |
| `astra/graph` | mutator diffing, pattern/conflict enrichment |
| `astra/storage` | DuckDB/SQLite backends, set-based upserts |
| `astra/context` | task analysis, ranking, token budgeting |
| `astra/runtime` | orchestrator, event bus, replayable execution journal |
| `astra/patch` | semantic diff and risk scoring for a proposed edit |
| `astra/agent` | the loop: pack → model → reviewed edit → explicit apply |
| `web/src` | React 19 dashboard source; `web/build.mjs` compiles it into `dashboard_real.html` plus `static/assets/` |

## Quality

```bash
python -m pytest tests/ -q
python -m mypy astra/ dashboard_app.py          # Success: no issues found in 123 source files
python -m ruff check astra/ tests/ dashboard_app.py   # All checks passed
python coverage.py                              # branch coverage + gate
```

The codebase is type-clean under mypy (123 source files) and lint-clean under
the project Ruff ruleset, which also fails a pull request when a function
climbs above a cyclomatic complexity of 20 (the worst is 17 today). The
dashboard has its own checks under `web/`: ESLint including `jsx-a11y`,
Stylelint, Prettier, `tsc --checkJs` over the pure modules, 393 Vitest tests in
24 files at **96.34% statements / 86.61% branches / 97.55% functions / 98.45%
lines**, and an axe-core accessibility suite over the shipped surfaces with a
negative control, so a clean run means something. The required workflow gate
includes a job that re-runs all of it, rebuilds the page and fails on any diff
against the committed `dashboard_real.html` or `static/assets/`.

The 2.0.0 hardening run
[47416600500](https://github.com/mk18dev/SL-AstraCore/actions/runs/47416600500)
is green in all 18 jobs, including the new front-end job (lint, format, types,
unit tests, a fresh build and the `git diff` drift check) and the three-engine
browser suite. It also caught a dependency break that no local run
could: `opentelemetry-api` 1.46.0 deprecates the module FastAPI 0.165.0 calls,
so a fresh install answered 500 on every route until the version was pinned in
`requirements.txt`.

Measured on the current tree: **1,375 passing tests** in the non-browser suite
(6 skipped on Windows) at **97.7% statement coverage** (8,099 / 8,217) and
**94.7% branch coverage** (2,091 / 2,208) over the `astra/` package; 12 browser
tests on each of the three engines run in their own job.

The required workflow gate includes tests on Python 3.11, 3.12 and 3.13 across
Linux, macOS and Windows, lint, type checking, wheel build/install smoke tests,
real-browser dashboard tests on Chromium, Firefox and WebKit, the front-end
checks above, Docker smoke tests, CodeQL, and dependency audit. Coverage is
measured with `branch=True` on Python 3.12 (Linux) and gated at **96%
statements / 92% branches**, a little below the measured numbers so an unrelated
refactor does not fail CI for noise.

The benchmark suite (`tests/test_benchmarks_kpi.py`) runs in its own CI job
with `STRICT_KPI=1`; it is excluded from the test and coverage jobs because it
measures wall-clock budgets rather than behaviour. The last local run with
`STRICT_KPI=1` measured 0.057s for a 100-node batch, 1.08s for 100 single
upserts, 0.126s cold and 0.06s warm for a 50-file context query, and 0.256s for
the 10-file pipeline. The single-upsert ceiling is
scaled on Windows, where DuckDB's per-statement commit is several times more
expensive; the Linux gate that CI enforces is unchanged.

Retrieval quality is measured, not assumed: `tests/test_retrieval_quality.py`
indexes a small corpus where each question has exactly one right file and gates
on **MRR ≥ 0.80** and **top-1 ≥ 0.70**. The measured numbers are MRR 0.94 and
top-1 0.89.

Graph shape is fixed per language. `tests/test_graph_ground_truth.py` indexes a
small corpus for each supported language and compares, against a written
expectation: the symbols and their line numbers, the import strings the adapter
recorded, which of them resolved to a file, and that every symbol belongs to the
file that declares it. The resolved edge set is compared for equality, so a
fabricated edge fails as loudly as a missing one, and a test asserts that no
`IMPORTS` edge points at a file the corpus does not contain.

The dashboard is exercised in a real browser, not only through `TestClient`:
`tests/test_ui_browser.py` runs 12 tests and drives a real engine - Chromium,
Firefox and WebKit, one CI `ui` matrix leg each.
Against this repository it indexes the tree into its graph and draws the star
chart, reads the parser registry from `/api/status` (11 languages, 22
extensions) and returns a context pack against an 8,000-token budget with no
console errors. Its assertions also cover the splash screen, the keyboard walk,
landmarks, focus ring, 320px reflow and 200% text. They also cover every dock
panel: exactly one is visible and unclipped, the page does not scroll sideways
at several widths, no rendered text is below 11px, and the theme choice
survives a reload; screenshots are written to `ui-artifacts/`. The suite also
injects a vendored axe-core 4.10.2 and fails on any violation across both
themes, both dialogs, the command palette, a phone-width viewport and the
splash - currently zero violations. The exported static snapshot and the
keyboard/focus/reflow path are covered by the last two tests.
`tests/test_graph_sample.py` pins the chart sample itself: every edge references
two sampled nodes, the neighbourhood grows from the hub, a graph smaller than
the limit is returned whole, the result is stable between calls, and a graph
with no edges still returns nodes.

### Known limitations

Deliberate, not accidental:

- **Role tokens, not accounts.** The dashboard has three token roles (admin,
  operator, viewer) but no user accounts, sessions or per-user audit trail; the
  tokens are supplied by the environment, and reads need no token at all, so an
  anonymous reader is a viewer. Direct launches bind to
  `127.0.0.1` by default; setting `ASTRA_HOST` explicitly opts into a
  different bind address. Docker binds to `0.0.0.0` inside the container, so
  publish it only behind a trusted TLS-terminating proxy and firewall.
- **Provider scope.** Three protocols are implemented natively —
  OpenAI-compatible chat completions, Anthropic Messages and Gemini — with
  blocking and streaming replies. Other protocols need a compatible gateway.
- **API key storage.** Keys are sealed with the OS keyring, then Windows DPAPI,
  and only fall back to an owner-only `0600` file when neither exists. The
  settings API reports the backend as `key_at_rest`; it is not a claim of
  hardware-backed secrecy.
- **Token counts.** Context budgets use `tiktoken` when it is installed and a
  conservative UTF-8 estimate otherwise; the estimator in use is reported, and
  exact provider billing counts are not guaranteed.
- **Branch protection.** Minimal on `main`: force-push and deletion are
  blocked through the API, direct push stays open for the solo maintainer and
  admin enforcement is off. See
  [the checked settings](docs/BRANCH_PROTECTION.md).
- **A re-index reads the whole node table.** Unchanged files are not parsed
  again, which makes a re-index with nothing to do about 3x faster than a full
  one, but the write still reads every node, so a run with one changed file
  costs about the same as a full index.
- **Config keys are indexed, values are not.** `.json` / `.yaml` / `.toml` are
  parsed for their key paths (`server.port`), so a question about a setting
  finds the file that declares it. The values themselves are not in the graph.
- **BLIND_MAX depth.** Source nested deeper than ~900 levels (minified
  JavaScript) is skipped by the tree-sitter traversal.
- **Methods are functions.** The IR has a `METHOD` kind, but the adapters emit
  `FUNCTION` for a method as well, so a class method and a free function look
  alike in the graph. The declaring class is recoverable from the line range,
  not from the node type.
- **A multi-file Go package stays unresolved.** There is no package node, and
  linking an import to one arbitrary file of the package would be a guess, so
  the import is recorded but produces no edge until the package has one file.
- **Namespaces must be unique to resolve.** Java, C# and PHP resolve an import
  only when exactly one file matches the namespace path; a namespace that does
  not mirror the directory layout, or matches several files, stays unresolved.

## Project and security documents

- [Implementation status](IMPLEMENTATION_STATUS.md)
- [Changelog](CHANGELOG.md)
- [Open issues and verified gaps](ISSUES.md)
- [Contributing and quality policy](CONTRIBUTING.md)
- [Releasing and PyPI publishing](docs/PUBLISHING.md)
- [Security policy](SECURITY.md)
- [Required main branch protection](docs/BRANCH_PROTECTION.md)

## License

MIT — see [LICENSE](LICENSE).
