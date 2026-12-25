<p align="center">
  <img src="docs/brand/banner.svg" alt="SL-AstraCore - Repository observatory · star-chart dashboard">
</p>

<div align="center">

# SL-AstraCore

*Repository observatory · star-chart dashboard*

[English](README.md) · [فارسی](README.fa.md)

![tests](https://img.shields.io/badge/tests-11-23D4D4?style=flat-square)
![version](https://img.shields.io/badge/version-2.1.4-23D4D4?style=flat-square)
![live](https://img.shields.io/badge/live-online-23D4D4?style=flat-square)
![license](https://img.shields.io/badge/license-MIT-8C9B9F?style=flat-square)

</div>

**Release 2.1.4.** SL-AstraCore indexes a repository into a persistent knowledge graph of files, functions, classes and their imports, then answers plain-language questions with ranked, token-budgeted context packs for an AI coding agent. The dashboard draws that graph as a star chart: every file a star, every import a constellation line.

## 📊 Status

| | | |
|---|---|---|
| 📦 Version | `2.1.4`, the value in [`VERSION`](VERSION) | one number |
| 🧪 Tests | 11 tests, all passing | the palette contract's count; the full 1,377-test suite is under [Tests](#-tests) |
| 🐍 Runtime | Python 3.11+ with pinned packages in [`requirements.txt`](requirements.txt); the dashboard is a committed React 19 build, so Node is only needed to change it | one runtime |
| ⚡ Entry point | `python dashboard_app.py` | one command |
| 📥 Input | a local repository path that you register; it reads source files and keeps its graph databases under `~/.astra` (override with `ASTRA_HOME`) | local paths |

📌 **What is not claimed here:** an edge for every import, exact provider token counts, or hardware-backed key storage; the table under Limits names what stays approximate or unresolved.

## 🌐 Live

[![sl-astracore-eight.vercel.app](docs/brand/live.svg)](https://sl-astracore-eight.vercel.app)

The hosted instance is the real server, not a recording: `/` is the committed static shell, `api/index.py` is one Python function behind every other path, and reads open without a token. Writes need the project's `ASTRA_TOKEN`; open `/?token=<ASTRA_TOKEN>` once and the page keeps the token for the tab and removes it from the address bar. Two things differ from a checkout: the hosted profile runs SQLite because DuckDB's Linux wheel alone is larger than the function limit, and its graph lives under `/tmp/astra`, so an instance recycle rebuilds it. A read-only static snapshot of this repository is also published at <https://mk18dev.github.io/SL-AstraCore/>; its footer reads `stream: snapshot`, and any action that needs the backend reports that it was not captured.

## 🧭 What it is

<p align="center">
  <img src="docs/brand/about.svg" alt="SL-AstraCore">
</p>

SL-AstraCore is a local repository observatory. It scans a codebase once, parses it with one adapter per language, resolves imports into edges, and stores the result as a persistent graph in DuckDB (default) or SQLite. A question in plain language then goes through intent analysis, keyword and seed ranking, BFS dependency expansion and a hard token budget, and comes back as a context pack: a ranked list of files and symbols that fits the budget you gave it.

Most of its behaviour is deliberate about what it refuses. An ambiguous import resolves to nothing rather than to a guess. A proposed edit whose `old_text` is not verbatim in the file it names is rejected rather than applied, and `astra apply` refuses a proposal whose file changed since the review. It reads the repositories you register and writes nothing outside its own storage unless you explicitly apply a reviewed patch.

- 🧩 **Pieces**: `astra/` (scanner, parser adapters over tree-sitter, import resolver, graph enrichment, storage backends, context engine, runtime orchestrator, patch analysis, agent loop), `dashboard_app.py` (FastAPI dashboard and SSE stream), `web/` (React 19 source compiled into `dashboard_real.html` plus `static/assets/`), `api/index.py` (the Vercel function) and `tests/`.
- 🔁 **Loop**: index a repository, enrich the graph with patterns and naming conflicts, answer questions with context packs, and when you ask for it run the agent loop: pack, model reply, reviewed edit, explicit apply. Indexing is incremental (unchanged files are not parsed again) and nothing runs on a timer.
- 🚫 **Refusal**: it never applies an edit that is not anchored verbatim in the real file, and it never fills an unresolved import with a guess. Unanchored or unparsable model replies are rejected with reasons.

## ⚙ How it works

Every run follows the same pipeline. `RepositoryScanner` walks the tree with hash checkpoints and ignore rules, `ParserRegistry` picks one of 11 language adapters (22 file extensions, with a text fallback), and `ImportResolver` turns import strings into `IMPORTS` edges only when the target is unambiguous. Pattern and conflict enrichment then annotates the graph, and `ContextEngine` turns a question into a ranked, token-budgeted pack. The model provider speaks OpenAI-compatible chat completions, Anthropic Messages and Gemini natively, and only when you invoke the agent loop.

```text
RepositoryScanner → ParserRegistry → ImportResolver → DuckDB / SQLite
                                                    ↓
                                        Pattern / Conflict Enrichment
                                                    ↓
                       ContextEngine ← RuntimeOrchestrator
                              ↓
                     FastAPI Dashboard (SSE)
```

| Step | File | What it decides |
|---|---|---|
| 1️⃣ | [`astra/scanner/repository_scanner.py`](astra/scanner/repository_scanner.py) | which files enter the graph: `.astraignore` rules, hash checkpoints, and which unchanged files can be skipped on a re-index |
| 2️⃣ | [`astra/parser/registry.py`](astra/parser/registry.py), [`astra/resolver/import_resolver.py`](astra/resolver/import_resolver.py) | symbols and line ranges per file, and which import strings become edges; an ambiguous module resolves to nothing |
| 3️⃣ | [`astra/storage/backend.py`](astra/storage/backend.py), [`astra/graph/enrichment.py`](astra/graph/enrichment.py) | DuckDB or SQLite persistence, pattern detection, naming conventions and cross-module naming conflicts |
| 4️⃣ | [`astra/context/context_engine.py`](astra/context/context_engine.py) | intent, ranking, BFS expansion and the hard token budget of a context pack |
| 5️⃣ | [`astra/patch/analyzer.py`](astra/patch/analyzer.py), [`astra/agent/loop.py`](astra/agent/loop.py) | risk score, the anchor check against the real file, and whether a proposal may be applied |

### What gets indexed

- **Parsers**: 11 adapters over 22 file extensions. Python is parsed with `ast`; JavaScript, TypeScript, TSX, Go, Rust, Java, C, C++, C#, Ruby and PHP go through tree-sitter. Markdown headings become concepts and `[[wiki links]]` become graph edges.
- **Imports in ten languages**: Python packages and relative imports, JS/TS relative specifiers, and Go, Rust, Java, C#, C/C++, Ruby and PHP each resolved by their own rules.
- **Config keys, not values**: `.json`, `.yaml` and `.toml` files are indexed for key paths such as `server.port`, so a question about a setting finds the file that declares it.

### Dashboard

| Panel | What it shows |
|---|---|
| **Explorer** | full filesystem tree of the registered repository |
| **Star Chart** | the graph as an interactive star map: degree-sized stars, selection reticle, zoom and pan; the sample is a connected neighbourhood grown from the highest-degree nodes |
| **Inspector** | spectral breakdown of the selected node: dependencies and dependents |
| **Context** | live context packs: tokens, nodes, confidence and top-ranked files |
| **Monitor** | pipeline progress from the SSE stream |
| **Patch Review** | per-file review with apply and reject actions |
| **Runtime / Telemetry / Signal Log** | store health, memory gauge, latency sparks and the live event feed |

The page has a dark Observatory console theme and a light alternative; the header toggle is remembered in `localStorage` (`astra.theme`) and applied before first paint. The layout reflows to two columns below 1220px and one below 900px, rendered text is never below 11px, and motion is a layer that `prefers-reduced-motion` switches off. The Explorer tree and the panel tab strip are keyboard operable (`role="treeitem"`, `role="tablist"` with a roving tabindex); `Ctrl+K` opens the command palette, `1`–`7` jump to a panel and `/` focuses the file filter. The star chart canvas takes focus with `role="img"` and a written label; arrow keys pan, `+`/`-` zoom and `0` fits the view. The chart draws only a connected subgraph: `/api/graph/sample` seeds from the highest-degree nodes, clamps the node limit to 10–600 (default 50) and caps the payload at 2,000 edges.

### Agent loop and model settings

`POST /api/agent/propose` reviews a model reply you supply, and the dashboard's **Run AI review** action uses the configured provider through `POST /api/agent/run`: it builds repository context, calls the model and returns reviewed proposals with diffs, risk and rejection reasons. Three protocols are spoken natively (OpenAI-compatible chat completions, hosted or local Ollama and llama.cpp; the Anthropic Messages API; Google Gemini), each with its own endpoint, auth header and reply shape. The API key is never returned by the settings API, is sealed at rest with the OS keyring or Windows DPAPI, and falls back to an owner-only `0600` file only when neither backend exists; `key_at_rest` says which. Remote endpoints require HTTPS; plain HTTP is allowed only for loopback providers.

### Access and storage

Reads are public: graph, status, context, explorer and the event stream open without a token, so a shared link needs no prompt. Everything that changes state requires `Authorization: Bearer <token>`. The admin token is minted at startup and printed in the terminal, or pinned with `ASTRA_TOKEN`, and is never placed in the page. `ASTRA_OPERATOR_TOKEN` may run the agent, apply patches and replay the journal but cannot change provider settings or add and remove repositories; `ASTRA_READONLY_TOKEN` has only the powers an anonymous read already has. A token that is too weak gets `403`. Repository data lives in `~/.astra` (override with `ASTRA_HOME`), and each registered repository gets its own deterministic graph database.

## ⚡ Quickstart

Requires Python 3.11+.

```bash
git clone https://github.com/mk18dev/SL-AstraCore.git
cd SL-AstraCore
pip install -e ".[dev]"
```

The `dev` extra installs the runtime and test tooling pinned in [`requirements.txt`](requirements.txt) and [`requirements-dev.txt`](requirements-dev.txt). A plain `pip install -e .` is enough to run the app, but the test suite needs the extra (`pytest`, `ruff`, `mypy`, `coverage`, `httpx2` and `playwright`). Docker users can run `docker compose up --build` and open the dashboard on `http://localhost:8780`.

```bash
python dashboard_app.py
#   dashboard: http://127.0.0.1:8780/   (opens with no token)
#   write token: printed once in the terminal
astra index /path/to/repo
astra context /path/to/repo "how does authentication work"
astra serve --port 8780
```

`python dashboard_app.py` launches the observatory on loopback. In the dashboard, **Add repository** registers a repository by path; the CLI equivalents are `astra index`, `astra context` and `astra serve`. To serve beyond loopback, reads are public and writes carry a bearer token, which over plain HTTP is not a control, so use TLS (`astra serve --port 8780 --tls-cert cert.pem --tls-key key.pem`, both flags required).

```bash
astra propose /path/to/repo "why does charge subtract one" --reply reply.json --emit proposal.json
astra apply /path/to/repo proposal.json
```

The first command reviews a model reply against the real files and writes a proposal; read it, then the second command applies it. The same review is `POST /api/agent/propose`, and the dashboard's **Run AI review** uses the configured provider through `POST /api/agent/run`.

```bash
cd web
npm ci
npm run check
npm run build
```

The dashboard source lives in `web/` (React 19 + Vite). `npm run check` runs ESLint with `jsx-a11y`, Stylelint, Prettier, `tsc --checkJs` and the Vitest suite with coverage; `npm run build` writes `dashboard_real.html` and `static/assets/*`, which are committed so a Python install never needs Node. CI reproduces the build and fails on any diff in those committed files.

## 🚫 Limits and non-claims

| Not claimed | Why it matters |
|---|---|
| ❌ Complete import resolution | Ambiguous modules, multi-file Go packages and Java, C# or PHP namespaces that do not mirror the directory or match several files stay unresolved rather than guessed. Methods are stored as functions; the declaring class is recoverable from the line range, not from the node type. |
| ❌ Exact provider token counts | Context budgets use `tiktoken` when it is installed and a conservative UTF-8 estimate otherwise; the estimator in use is reported, and matching a provider's billing is not claimed. |
| ❌ Hardware-backed key storage | Keys are sealed with the OS keyring, then Windows DPAPI, and fall back to an owner-only `0600` file only when neither backend exists; `key_at_rest` reports which backend is in use. |
| ❌ Every language or protocol | 11 adapters cover 22 extensions; three model protocols (OpenAI-compatible, Anthropic Messages, Gemini) are native and anything else needs a compatible gateway. Source nested deeper than about 900 levels, such as minified JavaScript, is skipped. |
| ❌ User accounts and per-user audit | Three token roles (admin, operator, viewer) are supplied by the environment; there are no accounts, sessions or per-user audit trail, and reads need no token at all. Docker binds `0.0.0.0` inside the container, so publish it only behind a trusted TLS-terminating proxy and firewall. |
| ❌ Config values in the graph | `.json`, `.yaml` and `.toml` files are indexed for key paths so a question about a setting finds the file that declares it; the values themselves are not stored. |
| ❌ A cheap re-index after one edit | Unchanged files are not parsed again, which makes a re-index with nothing to do about 3x faster than a full one, but the write still reads every node, so a run with one changed file costs about the same as a full index. |
| ❌ Branch protection against the maintainer | Force-push and deletion are blocked, but direct push stays open for the solo maintainer and admin enforcement is off; see [the checked settings](docs/BRANCH_PROTECTION.md). |
| ❌ A guaranteed uptime schedule | GitHub's `*/15` cron is best-effort; after each green CI run on `main` the uptime workflow probes the alias, a manual dispatch also works, and a failure is GitHub's email, not a pager. |

## 🧪 Tests

```bash
python -m pytest tests/ -q -m "not ui"
```

The project's suite is pytest, not unittest. Measured on this tree, the non-browser run reports **1,377 passed, 6 skipped** (Windows platform conditions), none failing, with the 12 `ui` tests deselected. Statement coverage over `astra/` is **97.7%** (8,099 / 8,217) and branch coverage **94.7%** (2,091 / 2,208), gated at 96% statements and 92% branches on Python 3.12 on Linux. The README pair adds two tests of its own, so 1,375 tests existed before it and the measured total is 1,377.

**What the 11 in the status table counts.** The palette contract at [`palette/contract.py`](palette/contract.py) counts only test methods on `unittest.TestCase` classes in `tests/test_*.py`: nine in [`tests/test_repository_scanner_phase1.py`](tests/test_repository_scanner_phase1.py) and two in [`tests/test_readme.py`](tests/test_readme.py), eleven in total. Most of the pytest suite is plain `test_*` functions, which that counter does not see, so the status row and the badge carry the contract's number as the palette requires, and the full pytest count is stated here. Both numbers are counted from the tree, never typed by hand.

**What holds this page.** [`tests/test_readme.py`](tests/test_readme.py) runs the contract and proves it can fail: one test requires zero problems, the other edits a copy of the page with the wrong test count and asserts the stale number is reported. The contract compares the version and test-count rows and badges with `VERSION` and the counter, checks the nine headings and their order on both pages, requires identical bash blocks and site lines across the languages, verifies every relative link, image and token asset exists, rejects banned words, matches the license badge against [`LICENSE`](LICENSE) and confirms every backticked commit hash exists in git. Run it directly with `python palette/contract.py --root .`, which prints `OK: 11 tests, version 2.1.4`; CI runs that step explicitly.

**Browser, benchmarks and retrieval quality.** [`tests/test_ui_browser.py`](tests/test_ui_browser.py) drives the real dashboard in Chromium, Firefox and WebKit (12 tests per engine, one CI matrix leg each): it indexes this repository, draws the star chart, reads the parser registry from `/api/status`, checks the splash, the keyboard walk, landmarks, focus ring, 320px reflow, 200% text, panel visibility, theme persistence and an injected axe-core 4.10.2 across both themes, dialogs, the command palette, a phone-width viewport and the splash, at zero violations today. [`tests/test_benchmarks_kpi.py`](tests/test_benchmarks_kpi.py) runs in its own CI job with `STRICT_KPI=1` because it measures wall-clock budgets rather than behaviour. [`tests/test_retrieval_quality.py`](tests/test_retrieval_quality.py) gates retrieval at MRR ≥ 0.80 and top-1 ≥ 0.70 (measured MRR 0.94, top-1 0.89), and [`tests/test_graph_ground_truth.py`](tests/test_graph_ground_truth.py) compares symbols, line numbers, import strings and resolved edges, including their absence, against a written expectation for each supported language.

**Front end and static checks.** Under `web/`, 393 Vitest tests in 24 files measure 96.34% statements, 86.61% branches, 97.55% functions and 98.45% lines. `python -m mypy astra/ dashboard_app.py` is clean over 123 source files, and `python -m ruff check astra/ tests/ dashboard_app.py` and `python -m ruff format --check` pass under the project ruleset, which fails a function above a cyclomatic complexity of 20.

**CI.** GitHub Actions runs 18 jobs: the 3 OS × 3 Python test matrix, a security and `actionlint` job, a Docker build and smoke test, CodeQL, performance KPIs, three browser-engine legs, the front-end lint, format, types, tests, build and drift check, and the required gate that needs all of them.

## ⭐ Star history

[![Star History Chart](https://api.star-history.com/svg?repos=mk18dev/SL-AstraCore&type=Date)](https://star-history.com/#mk18dev/SL-AstraCore&Date)

## 📄 License

MIT. See [`LICENSE`](LICENSE); third-party notices are in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

<p align="center">
  <img src="docs/brand/hero.jpg" alt="MK18.Dev">
</p>

<p align="center">
  📮 <a href="mailto:mk18.dev@gmail.com">mk18.dev@gmail.com</a> · 🧰 part of the MK18.Dev shelf
</p>
