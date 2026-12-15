# SL-AstraCore — implementation status

Last local verification: 2026-12-03
(green CI for the code: run 46974725898 on commit `72f49f1`)

This file replaces the October 1 status snapshot. Historical performance
numbers from that snapshot are not treated as current measurements.

## What the project is

SL-AstraCore is a local-first Repository Intelligence Engine. Its core job is
to scan a repository, parse supported languages, build a persistent
intermediate representation and dependency graph, then retrieve ranked,
source-grounded context for a query.

The analyzer works without an API key. A model provider is an optional adapter
for the separate AI review workflow; it is not required for indexing or
context retrieval.

## Verified baseline

The numbers below come from a measured run of the required checks on the commit
that carries this file. Where a row is older than the others it says so, because
a baseline that mixes a fresh count with a stale one is how "943 passed" stayed
in this table after the suite had doubled.

| Gate | Verified result |
|---|---|
| Tests (local, Windows, non-UI) | 1,370 passed, 6 skipped in 174s (one run, 15 Dec 2026) |
| Tests (local, real browser) | 24 passed - 8 Playwright tests on each of Chromium, Firefox and WebKit against a live uvicorn |
| Ruff | Passed - all checks passed |
| mypy | Passed - no issues in 123 source files |
| Coverage for astra/ | 97.7% statements (8,100 / 8,219), 94.7% arcs (2,091 / 2,208) when the suite is run through `coverage.py` |
| Coverage gate | 96% statements / 92% arcs |
| Front-end (vitest, `web/`) | 96.3% statements (2,682 / 2,784), 86.5% branches (1,640 / 1,895) |
| Graph on this tree | 3,649 nodes, 4,233 edges from 351 files - the counts the deployed snapshot reports |
| Graph ground truth | 10 language corpora; symbols, lines, recorded imports, resolved `IMPORTS` edges and `BELONGS_TO` compared for equality |
| Retrieval quality | MRR 0.94, top-1 0.89 on the gold-set corpus; gated at 0.80 / 0.70 |
| Browser UI | 10 tests on each of Chromium, Firefox and WebKit (30 runs): live data, panel layout, shortcuts/tree filters, streamed AI review, model-settings round trip with the reported key backend, protocol switching, a 4-width x 2-theme render matrix, and a vendored axe-core audit with zero violations in six states |
| Performance KPIs | Last local run with `STRICT_KPI=1`: batch 100 writes 0.057s, 100 single upserts 1.08s, 50-file context 0.126s cold / 0.06s warm, 10-file pipeline 0.256s. Not re-measured on this commit |
| Docker build and smoke | Passed in CI |
| CodeQL and dependency audit | Passed in CI |
| CI required gate | **Red on this commit, and the reason is not a test** - see below |

The latest CI run on `main` ([#49299179377](https://github.com/mk18dev/SL-AstraCore/actions/runs/49299179377),
commit `ff23917`) reported 20 jobs: 17 succeeded (eight of the nine test matrix
cells, the browser UI matrix, the front-end job, CodeQL, the dependency audit,
the Docker smoke, the KPI benchmarks and the deployed-alias probe), one was
skipped, and one matrix cell - `test (macos-latest, Python 3.11)` - was
**cancelled after 15 minutes queued with no runner assigned**, so it never ran a
step. The aggregate gate then failed on that cell, which is the correct answer
for a leg that did not execute; the fix is to re-run the job, not to exempt it.

The dashboard is exercised automatically: `tests/test_ui_browser.py` starts
uvicorn, drives a real browser engine (the same eight tests run on Chromium,
Firefox and WebKit), and fails if the star chart paints nothing, if the runtime
panel stops matching `/api/status`, or if the page logs an error.

Coverage is measured with the `coverage` package in branch mode. The
standard-library line tracer remains as a fallback when the package is absent,
and it says so rather than reporting a line percentage as branch coverage.

## Dashboard redesign (verified in CI run 46312181223)

Committed in `c13b84b` and published to `main`. The CI run for that commit
is green, including the browser UI matrix, the 9-cell OS/Python matrix, the
KPI benchmarks and the required gate. The rubric and contrast measurements are
in `docs/UI_AUDIT.md`.

| Item | Implementation | Evidence | Status |
|---|---|---|---|
| Dark/light theme with persisted toggle | `dashboard_real.html`: `:root` dark palette, `[data-theme="light"]` overrides, inline head script and `applyTheme()` using `localStorage` key `astra.theme`, toggle `#themeToggle` | Browser test clicks the toggle, reloads and asserts `data-theme="light"` persists | CI-verified |
| 4px spacing rhythm, 11px minimum text, responsive dock | CSS sizes step from 4px; `@media` breakpoints at 1360, 1180, 900 and 720px; one dock pane visible at a time | Browser test measures one visible pane, no clipping, no sideways scroll at 1440/1280/390px, and no text below 11px | CI-verified |
| Keyboard-navigable explorer | Tree items are `role="treeitem"` with a roving tabindex (one `0`, rest `-1`); arrows move focus and the tab stop, Left/Right collapse/expand, Enter/Space activate | Browser test asserts exactly one row in the Tab order; frontend test pins the roving code path | CI-verified |
| Accessible tab strip | `role="tablist"` with roving tabindex, `aria-selected`, `aria-controls`, Left/Right wrapping, Home/End | Browser test asserts exactly one `aria-selected` tab and one visible pane per tab | CI-verified |
| Keyboard, pointer and touch chart | Canvas `#gCanvas` with `tabindex="0"`, `role="img"`, `aria-label`; focus selects the best-connected star and Enter opens it; `N`/`P` step through visible stars and a polite live region reads name, type and link count; the stepped star is ringed and labelled; arrow pan, `+`/`-`/`0`; pointer drag; wheel zoom anchored at cursor; two-finger pinch | Browser test presses `N`/`P`, asserts the live region names a star with its link count, then presses Enter and asserts a node was chosen; wheel/touch remain source-level | Keyboard CI-verified; wheel/touch source-level |
| Connected graph sample | `dashboard_app._connected_sample`: highest-degree seeds, BFS neighbourhood, edges filtered to sampled endpoints; `/api/graph/sample` clamps nodes to 10–600 (default 50) and caps edges at 2,000 | `tests/test_graph_sample.py` checks connectivity, stability, endpoint consistency, caps and an edge-less graph | CI-verified |
| Patch review safety | `loadDiff` clears the body and disables Apply before awaiting, sequence-guards responses, and `applyPatch` refuses text that was not the analysed text for the file on screen | `tests/test_dashboard_frontend.py` pins the guard and the ordering | CI-verified |
| Honest numbers | Process memory keeps the last real reading across the health poll; context relevance is normalised to the pack instead of rendering values above 100% | Browser test asserts every relevance row is 0–100%; frontend test pins the memory cache | CI-verified |
| Honest empty/error states | Explorer shows "No repository open yet" with an **Add repository** action; load failures render "Could not list <repo>" plus the error message; the signal log offers Retry | Source-level; the browser test exercises the populated path only | Source-level |

Screenshots produced by the browser test are written to `ui-artifacts/`, which is
ignored; they are local artefacts, not published documentation.

## Hardening pass (v2.0.0, 2026-12-04)

The 2.0.0 page was correct but unverified at the source level: no linter, no
formatter, no type check, no JS unit tests, and no CI step that rebuilt the
committed page. The hardening closes that gap without changing the DOM contract.

CI run [47416600500](https://github.com/mk18dev/SL-AstraCore/actions/runs/47416600500)
is green in all 18 jobs, including the new `front-end lint, tests, build` job and
the three-engine browser matrix.

| Item | Change | Evidence |
|---|---|---|
| Front-end checks | ESLint flat config, Prettier, `tsc --checkJs` over `format.js`/`store.js`/`api.js`/`dom.js`, Vitest with v8 thresholds | `npm run check` exits 0: 54 tests, 96.7% statements / 95.7% branches over the checked modules |
| Build cannot drift | New `web` CI job runs `npm ci`, lint, format, types, tests, `npm run build`, then `git diff --exit-code dashboard_real.html` | The committed page is byte-identical to a fresh build (`DE8CB3A1…` when rebuilt twice) |
| Component split | `App.jsx` 1,659 → 100 lines over `ui`, `Stats`, `Topbar`, `Explorer`, `Workspace`, `Panes`, `Dock`, `Footer`, `Overlays` | `tests/test_dashboard_frontend.py` reads the whole JSX tree |
| One DOM adapter | `web/src/dom.js`; `controllers.js` contains no `document` or `window` reference | `test_imperative_dom_access_lives_in_one_adapter` fails if one returns |
| Error boundary | `ErrorBoundary.jsx` renders a readable fallback and logs the fault | 3 unit tests render a throwing child and assert the fallback |
| Reduced motion, measured | Browser test reads computed `animation-name`/`transition-duration` with and without `reduced_motion="reduce"` | `test_ui_browser.py` on Chromium, Firefox and WebKit |
| Bundle budget | `tests/test_bundle_budget.py`: 420 KB raw / 130 KB gzip ceiling, single-file audit | 355,808 bytes raw / 104.75 KB gzip |
| Version single source | `web/package.json` must equal `astra.__version__` | `test_hardening.py` |
| Supply chain | job runs `npm audit --audit-level=high`; Dependabot covers npm | 0 vulnerabilities on the locked tree |

The browser suite grew to ten tests per engine, run on Chromium, Firefox and
WebKit: the nine existing checks plus the measured reduced-motion case.

## React rewrite (v2.0.0, 2026-12-04)

The dashboard source moved from a 3,283-line single file to `web/src` (React 19
+ Vite). `web/build.mjs` compiles it back into the same self-contained
`dashboard_real.html` that `astra serve`, the static exporter and the wheel
ship, so no install needs Node.

| Item | Implementation | Evidence | Status |
|---|---|---|---|
| DOM contract preserved | Every id, role, class and data attribute the browser suite asserts on is unchanged; React owns rendering, `web/src/controllers.js` owns fetching, sequencing and keyboard state | `tests/test_ui_browser.py` passes unmodified on Chromium locally; CI runs the three-engine matrix | CI-verified in run 47259552181 |
| No raw HTML injection | Every panel is JSX; `dangerouslySetInnerHTML` and `innerHTML` are absent, including the chart tooltip, which builds nodes once | `test_no_raw_html_injection` and the axe pass | Source-level and browser |
| Static contract retargeted | `tests/test_dashboard_frontend.py` reads `web/src` and keeps the same invariants (rAF termination, polling, sequence guards, focus management, error states, sprite pairing) | 40 static tests alongside the reachability and snapshot suites | CI-verified in run 47259552181 |
| Motion layer | Staggered panel/stat entrances, count-up statistics, pane and legend reveals, toast/palette transitions, two ambient loops; opacity and transform only | `prefers-reduced-motion` disables the layer in one rule; the browser suite still measures 0 axe violations and no sideways scroll | CI-verified in run 47259552181 |

Screenshots produced by the browser test are written to `ui-artifacts/`, which is
ignored; they are local artefacts, not published documentation.

## Hardening pass (2026-12-01)

A read-only audit produced eight defects that were invisible from the API's point
of view: every request returned 200, the index reported success, and the broken
behaviour was in the data. All are fixed and each has a regression test in
`tests/test_audit_regressions.py` plus the files named below.

| Defect | Fix | Test |
|---|---|---|
| Relative imports lost their package level, so `from ..utils import a` resolved to the sibling package and `from . import sibling` was dropped | `astra/parser/python_adapter.py` emits the dotted module form and its `level` | `test_relative_imports_resolve_to_the_module_they_name` |
| Incremental indexing ran enrichment only over the files that changed, deleting repository-wide patterns and conflicts | `astra/runtime/orchestrator.py` enriches from every file the run can see and preserves analytic nodes when enrichment yields nothing | `test_incremental_reindex_keeps_patterns_from_unchanged_files` |
| `_kg.patterns`/`_kg.conflicts` were never populated, and `IRContextPack` dropped the analysis the selector computed | `astra/runtime/context_builder.py` joins stored analytic nodes into those graphs and fills `patterns`/`conflicts`/`decisions`/`vault_context`; `astra/graph/enrichment.py` persists their details in metadata | `test_context_pack_returns_the_patterns_and_conflicts_it_detected` |
| Ranking vocabulary/embedding caches were never invalidated, so an edited file ranked by its old text until restart | `astra/context/ranking.py:invalidate_file_caches`, called after a successful index | `test_a_reindex_invalidates_the_ranking_cache` |
| The SSE cursor was `len(deque)`, which stops growing at `max_log`, silently freezing the realtime panel | `astra/runtime/event_bus.py` keeps a monotonic cursor and recovers a stale one | `test_the_cursor_keeps_advancing_after_the_window_is_full` |
| `from_sequence: "abc"` produced a 500 instead of a 400 | `dashboard_app.py` validates the sequence | `test_replay_rejects_a_non_integer_sequence` |
| No bound on request bodies or patch text, so one request could exhaust the process | `dashboard_app.py` enforces a 16 MiB body ceiling and caps patch/reply text | `test_a_declared_oversized_body_is_refused` |
| `lstrip("./")` turned `.env` into `env`, colliding with a plain file | `astra/scanner/metadata_extractor.py` strips the `./` prefix only | `test_a_dotfile_and_a_dotless_name_get_different_ids` |

The browser suite also grew from one test to five: the streamed AI reply is now
verified to paint while the request is in flight (a fake OpenAI-compatible server
delivers it in many deltas), and a 4-width × 2-theme matrix measures every cell
for sideways scroll, a collapsed dock, or a hidden repository selector.

## Implemented capabilities

- Unified repository ingestion and filesystem scanning, including ignore rules,
  deterministic file identities, incremental metadata, and persistent
  checkpoint/manifest state.
- Parser registry and language adapters feeding the repository IR.
- Import/dependency resolution that preserves ambiguity rather than inventing
  a unique target when multiple candidates remain. Python, JS/TS, Go, Rust,
  Java, C#, C/C++, Ruby and PHP each resolve by their own rule, and markdown
  headings and `[[wiki links]]` become nodes and edges instead of being parsed
  and discarded.
- Persistent graph/storage backends and source-grounded context retrieval.
- Ranked context packs with a bounded token budget. An optional `tiktoken`
  counter gives exact counts for the configured model when installed; otherwise
  the pack reports the name of the conservative estimator it used, so a caller
  cannot mistake an estimate for an exact count.
- Authenticated local dashboard/API, explicit repository confinement, and
  bearer-authenticated runtime streaming. Three token roles are enforced by the
  request middleware: admin (`ASTRA_TOKEN`), operator
  (`ASTRA_OPERATOR_TOKEN`, may run the agent/patch/replay but not administer)
  and read-only (`ASTRA_READONLY_TOKEN`).
- Dashboard provider settings for three native protocols — OpenAI-compatible,
  Anthropic Messages and Gemini. The API key is never returned by the settings
  API, and it is sealed at rest through the OS keyring or Windows DPAPI (see the
  security section).
- AI review builds context, calls the configured model, and reviews proposed
  edits against repository files. `POST /api/agent/stream` streams the reply as
  server-sent events (`context`, `delta`, `review`, `error`), and the AI panel
  paints the deltas while the request is still in flight. Review does not write
  files; apply remains a separate explicit operation.
- Optional TLS for the dashboard (`astra serve --tls-cert --tls-key`), because a
  bearer token over plain HTTP on a network link is not a meaningful control.
- Wheel build/install checks and Docker smoke testing in CI.
- A custom inline SVG icon set (25 symbols) drawn for the console surface rather
  than copied from an icon library. `ICONS.md` is the spec a new icon must
  follow, and the frontend test keeps every `<use>` paired with its `<symbol>`.

## Security and deployment posture

- Direct dashboard launches bind to `127.0.0.1` by default. Network binding
  requires an explicit `ASTRA_HOST` setting.
- Docker binds inside the container to `0.0.0.0`; publish only behind a trusted
  TLS-terminating reverse proxy and firewall.
- Provider keys are stored in `$ASTRA_HOME/providers.json` (default
  `~/.astra/providers.json`). Each key is sealed with the OS keyring when one is
  available, then Windows DPAPI; if neither backend exists the file is written
  `0600` and the settings API reports `key_at_rest: "plain"` so the weaker state
  is visible rather than implied. Version 1 files are migrated on load.
- The dashboard uses role-scoped bearer tokens, not per-user accounts or
  sessions: admin, operator and read-only are environment-supplied. TLS is
  opt-in (`--tls-cert`/`--tls-key`) for the case where loopback is not the whole
  story.
- Branch protection on `main` is active and was confirmed by reading the GitHub
  API: force-pushes and branch deletion are blocked, while direct pushes still
  work (this is a single-maintainer flow). `enforce_admins` is off so the owner
  is not locked out. See [docs/BRANCH_PROTECTION.md](docs/BRANCH_PROTECTION.md).

## Known limitations — not represented as completed

1. Three provider protocols are implemented natively (OpenAI-compatible,
   Anthropic Messages, Gemini) with blocking and streaming replies. Other
   protocols need an OpenAI-compatible gateway.
2. Exact token counts require `tiktoken` plus a known model id. Without it the
   conservative estimator is used and named in pack metadata (`token_estimator`);
   the budget bounds that number, not a provider-side token count.
3. Keys are sealed with keyring/DPAPI when available; on a machine with neither
   backend the fallback is a `0600` file, not encryption. The settings API
   reports which state is in effect.
4. TLS is opt-in only. Roles are token-based (admin/operator/read-only); there
   are no user accounts, sessions or per-user audit trail, so the dashboard
   remains a loopback-first tool.
5. Parser and graph relation coverage is language- and fixture-dependent.
   Presence of a parser does not imply complete call-graph or reference
   extraction for every language.

## Deployment boundary

No Vercel integration or deployment has been created. That remains outside the
approved scope.
