# SL-AstraCore — implementation status

Last local verification: 2026-11-29
(previous published CI baseline: commit `ec7d3b1c7c9835d789037787d07348209d462b0b`)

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

The numbers below come from a full run of the required checks on the commit
that carries this file, and from the CI run on that commit.

| Gate | Verified result |
|---|---|
| Tests (local, Windows, Playwright present) | 870 passed, 5 skipped |
| Tests (CI matrix job, `ui` deselected) | 869 passed, 5 skipped |
| Tests (CI matrix) | 9/9 green — Ubuntu, macOS, Windows × Python 3.11, 3.12, 3.13 |
| Ruff | Passed — all checks passed |
| mypy | Passed — no issues in 105 source files |
| Coverage for astra/ | 95.7% statements (6,157 / 6,350), 90.9% branches (1,557 / 1,712) |
| Coverage gate | 94% statements / 88% branches |
| Graph ground truth | 10 language corpora; symbols, lines, recorded imports, resolved `IMPORTS` edges and `BELONGS_TO` compared for equality |
| Retrieval quality | MRR 0.94, top-1 0.89 on the gold-set corpus; gated at 0.80 / 0.70 |
| Browser UI | 1 test, real Chromium, dedicated CI job (canvas pixels, live parser counts, context pack) |
| Performance KPIs | Passed locally with `STRICT_KPI=1`: batch 100 writes 0.04s, 100 single upserts 0.80s, 50-file context 0.10s, 10-file pipeline 0.15s |
| Docker build and smoke | Passed in CI |
| CodeQL and dependency audit | Passed in CI |
| CI required gate | Passed in CI |

The CI evidence is run
[#46267048251](https://github.com/mk18dev/SL-AstraCore/actions/runs/46267048251)
on commit `168d809`, the code commit this file accompanies: 15/15 jobs,
including the browser UI job, the 9-cell test matrix (Ubuntu, macOS, Windows ×
Python 3.11, 3.12, 3.13), the KPI benchmarks and the aggregate gate.

The dashboard is now exercised automatically: `tests/test_ui_browser.py`
starts uvicorn, drives Chromium, and fails if the star chart paints nothing, if
the runtime panel stops matching `/api/status`, or if the page logs an error.
The same session against this repository produced 1,929 nodes and 2,250 edges
from 207 files, the live parser registry (11 languages / 22 extensions) and a
5,768-token pack against an 8,000-token budget.

Coverage is measured with the `coverage` package in branch mode. The
standard-library line tracer remains as a fallback when the package is absent,
and it says so rather than reporting a line percentage as branch coverage.

## Dashboard redesign (verified in CI run 46312181223)

Committed in `c13b84b` and published to `main`. The 15-job CI run for that commit
is green, including the real-Chromium UI job, the 9-cell OS/Python matrix, the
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
- Ranked context packs with a bounded estimated-token budget.
- Authenticated local dashboard/API, explicit repository confinement, and
  bearer-authenticated runtime streaming.
- Dashboard provider settings for OpenAI-compatible chat-completions endpoints.
  The API key is never returned by the settings API.
- AI review builds context, calls the configured model, and reviews proposed
  edits against repository files. Review does not write files; apply remains a
  separate explicit operation.
- Wheel build/install checks and Docker smoke testing in CI.

## Security and deployment posture

- Direct dashboard launches bind to `127.0.0.1` by default. Network binding
  requires an explicit `ASTRA_HOST` setting.
- Docker binds inside the container to `0.0.0.0`; publish only behind a trusted
  TLS-terminating reverse proxy and firewall.
- Provider keys are stored in `$ASTRA_HOME/providers.json` (default
  `~/.astra/providers.json`). POSIX mode is set to `0600`; the secret is
  plaintext at rest. Windows operators must protect the directory with ACLs.
- The dashboard is single-user bearer-token auth, not multi-user RBAC.
- Branch protection is not confirmed active. The required settings are
  documented in [docs/BRANCH_PROTECTION.md](docs/BRANCH_PROTECTION.md), but the
  connected GitHub integration exposes read operations only for those
  administration settings.

## Known limitations — not represented as completed

1. Provider protocol support is OpenAI-compatible chat completions only.
   Native Anthropic/Gemini protocols and streaming model responses are not
   implemented.
2. The context budget uses a conservative UTF-8 heuristic, not a
   model-specific tokenizer. The bound is enforced against that estimator; it
   is not a guarantee of exact provider token counts.
3. API keys are permission-restricted but not encrypted at rest.
4. No built-in TLS termination, user accounts, or RBAC.
5. Branch protection must be enabled and verified by a repository
   administrator.
6. Performance benchmarks have not been rerun on this current code baseline.
   Numbers in older status documents are historical and must not be used as
   current performance claims.
7. Parser and graph relation coverage is language- and fixture-dependent.
   Presence of a parser does not imply complete call-graph or reference
   extraction for every language.

## Deployment boundary

No Vercel integration or deployment has been created. That remains outside the
approved scope.
