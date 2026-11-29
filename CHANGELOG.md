# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
  [#46260788008](https://github.com/mk18dev/SL-AstraCore/actions/runs/46260788008)
  passed all 15 jobs on the code commit `e791a52` (Ubuntu, macOS and Windows
  with Python 3.11, 3.12 and 3.13, plus Docker, CodeQL, dependency audit,
  benchmarks, the real-browser UI job and the aggregate gate).

## [1.0.0]

Initial public baseline.
