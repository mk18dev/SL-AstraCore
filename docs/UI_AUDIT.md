# Dashboard UI/UX review

Scope: `dashboard_real.html` and the endpoints it calls. The review is based on
the rendered page at 1440×900, 1024×768, 768×1024 and 390×844, in
both themes, with a real indexed repository (269 files, 2,751 nodes / 3,155
edges at the time of this review; the same tree now indexes 355 files, 3,699
nodes / 4,292 edges, and this document was not re-shot against it), plus a
source audit of every state and handler. The automated suite runs
the same render matrix on Chromium, Firefox and WebKit.

## v2.0.0 rebuild (2026-12-04)

The page is now built from `web/src` (React 19 + Vite) and committed as a small
`dashboard_real.html` shell plus content-hashed JS/CSS under `static/assets/`
(split on 2026-12-20 from the earlier single file; the DOM, ids, roles and data
attributes are unchanged). Ids, roles and data attributes are
unchanged, so the rubric below still applies, and the browser suite that
produced it was run again on all three engines after the port
([CI run 47259552181](https://github.com/mk18dev/SL-AstraCore/actions/runs/47259552181)):
every assertion passes, including 0 axe violations in both themes, both dialogs,
the command palette and 390x844; no sideways scroll at 1440/1280/390; no
rendered text below 11px.

The port added a motion layer — staggered panel and stat entrances, count-up
statistics, pane and legend reveals, toast/palette transitions, a pulsing live
dot and a slow star-field drift. Everything animates opacity and transform
only, and `prefers-reduced-motion: reduce` switches the layer off in a single
rule. The browser suite waits for entrance animations to settle before
measuring contrast, exactly as it did for the previous dialog fade.

## Scores

| Area | Score | Evidence |
|---|---:|---|
| Visual hierarchy and layout | 9.6 | Stat strip fills its row at every width; three-column workspace, two below 1180px, one below 720px; no horizontal page scroll at 1440/1280/390 |
| Design-system consistency | 9.5 | Spacing, radius, colour and type tokens; the chart keeps its own dark-sky palette in both themes through `--chart-*` tokens |
| Accessibility | 9.6 | axe-core 4.10.2: 0 violations in both themes, both dialogs, the command palette and a 390×844 viewport; WCAG AA on every main text pair; focus trap in dialogs; roving tabindex in the tree and tab strip; chart selectable by keyboard; reduced motion stops animations |
| States and feedback | 9.5 | Loading, empty and error states with a retry; no silent spinner; honest token and truncation labels |
| Interaction and performance | 9.5 | Pan/zoom redraw without reheating the layout; arrays bounded; polls pause on a hidden tab; SSE backoff |
| Responsive behaviour | 9.6 | 168–390px card widths, scrollable dock tabs with a fade affordance, no clipped panes |
| Microcopy | 9.5 | One verb for one action; theme and repository wording aligned; counts say what they count |
| Dark/light parity | 9.5 | Both themes checked; light muted text darkened one step (`#58647f`) |

## Static snapshot (published)

The page is also published without its backend at
<https://mk18dev.github.io/SL-AstraCore/> (see `docs/HOSTING.md`). Measured on
2026-12-03 against the exported directory, whose `index.html` is byte-identical
to the deployed file (244,808 bytes, `sha256 7169e7fdaa03…`, fetched from the
live URL and compared with `git cat-file` of the then-published `gh-pages` blob,
kept today at `docs/pages-snapshot/index.html` on `main`):

| Check | Result |
|---|---|
| axe-core 4.10.2, desktop dark | 0 violations |
| axe-core 4.10.2, desktop light | 0 violations |
| axe-core 4.10.2, 390×844 | 0 violations |
| axe-core 4.10.2, Model settings dialog | 0 violations |
| Horizontal page scroll | none at 1440, 1280, 1024, 768, 390 and 320 wide |
| Console and page errors | 0 |
| DOMContentLoaded / load | 26 ms / 78 ms, 8 requests, 204 KB (warm local file server) |
| Stat cards / explorer / star chart visible | 0.27–0.63 s / 0.41–0.90 s / 0.44–0.99 s (four runs) |
| Chart from the keyboard | `N` announces "models.py, File, 42 links"; Enter fills the inspector (0/73 links) |
| Tree filter | keeps ancestors and matching files (13 rows for `models.py`) |
| Mutation (Add repository) | refused with "This is a static snapshot…", no hang |
| Context build / model settings | "Not captured in this snapshot." |
| Captured responses | 370 per-node inspector answers included |

Areas that need the server stay absent by design: context packs, AI review,
patch apply, live stream. The banner and the footer say the view is read-only
before a person tries them.

Snapshot scores: states and feedback 9.5 (every refusal names the reason),
interaction 9.5 (pan, zoom, keyboard, filter all work; no SSE by design),
accessibility 9.6, fidelity of captured views 9.6, deployment 9.5 (no auth, no
server, one forced push, verified byte-for-byte). The two open gaps are the
features the format cannot carry, not defects in what it renders.

## Visual design pass (2026-12-03)

The first version read as a plain table: flat panels, no depth, and a brand
lockup the same size as a button. The page is now built as an instrument deck -
a fixed star field behind everything (four CSS gradient layers, no images), a
serif brand lockup, a live-status pill bound to the real stream state, numbered
stat cards, panel chrome with an inset highlight, and a chart that has its own
sky.

What changed in the chart, all from data already on the page:

- star size follows degree on a square-root curve normalised against the densest
  star in the sample, instead of a linear clamp that made every leaf a hub;
- brightness follows degree too, so leaves recede and hubs carry the eye;
- hubs above 0.62 of the scale get a thin orbit ring, stars above ~4px get one
  specular highlight, and labels sit on a rounded backplate;
- the graticule gained 72 degree ticks on the outer ring;
- the CSS nebula gradient, vignette and star field are painted under the
  transparent canvas, so nothing is drawn twice.

No numbers were invented: the pill, the stat cards and the chart all read the
same `/api/status`, `/api/metrics/snapshot` and `/api/graph/sample` payloads as
before. There is no sparkline because there is no history endpoint to feed one.

Measured on the live server with Playwright (Chromium 1440x900 and 390x844):

| Check | Result |
|---|---|
| axe-core 4.10.2, dark / light / 390 wide | 0 violations each |
| axe-core 4.10.2, Add repository / Model settings / palette | 0 violations each |
| Page-level horizontal scroll | none at 1440, 1280, 1120, 1024, 768, 390 and 320 |
| Elements crossing the viewport edge | none at those seven widths |
| Console and page errors | 0 |
| Text below 11px | none (the suite fails on it; the first draft had 9.5-10.5px labels and they were raised) |
| Pill states | `live`, `retrying`, `snapshot`, `offline` driven by `setStreamState`; the published snapshot reads SNAPSHOT with `stream: snapshot` |
| Keyboard path after the redesign | `N` still announces "models.py, File, 42 links"; Enter fills the inspector (0 in / 73 out) |
| Browser suite | 9/9 on Chromium, Firefox and WebKit |

One real defect came out of the pass: at 1024px the single-column `.wrap` grid
sized its column by min-content and rendered `.main` at 1043px, so the graph and
inspector panels crossed the right edge by one pixel. `grid-template-columns:
minmax(0,1fr)` fixes it; re-measured at 1024x768 with no overflowing panel.

The disabled state was the second one. `.btn-primary:disabled` faded the whole
button with `opacity: .45`, which left "Index & open" at about 2.3:1 while the
add dialog loaded - CI caught it in Firefox once. Disabled buttons now use their
own solid colours (`--raise` background, `--mute` text: 9.67:1 dark, 5.16:1
light, measured from `getComputedStyle`), and the browser suite audits that
state on purpose. The audit also waits for finite animations to finish before
sampling: a 140ms entrance fade left the dialog translucent and axe measured a
blended colour (3.35:1) in one run. Judging the settled frame removed that
intermittent failure, and Firefox passed five consecutive runs.

Scores after the pass: visual hierarchy 9.7 (depth, rhythm and a readable chart,
with the 1024 overflow gone), design-system consistency 9.6 (the new surfaces
are tokens; the chart keeps its separate dark-sky roles), responsive behaviour
9.7. The other areas are unchanged: this pass changed how the page looks, not
what it does. The aesthetic judgement itself is the one part of this section
that is an opinion, not a measurement; the numbers above are the evidence.

## Contrast (computed, sRGB)

| Pair | Dark | Light | AA |
|---|---:|---:|---|
| `--text` / `--panel` | 16.30 | 17.08 | pass |
| `--dim` / `--panel` | 9.93 | 8.45 | pass |
| `--mute` / `--panel` | 6.12 | 5.53 | pass |
| `--mute` / `--raise` | 5.23 | 4.82 | pass |
| `--gold` / `--panel` | 9.68 | 5.64 | pass |

## Defects fixed in this pass

- Apply patch refused text that was not analysed for the file on screen, and
  refused an edit made after analysis.
- Dialogs trap Tab and return focus; the tree uses a roving tabindex.
- The chart is reachable by keyboard: focus selects the best-connected visible
  star and Enter opens it.
- Process memory no longer resets to `0.00 GB` on the health poll.
- Relevance bars are normalised to the pack instead of showing `2827%`.
- Chart labels get a halo, a real ellipsis and a width-aware count.
- Stat strip, dock tabs, modal height, disabled buttons and hover states fixed.
- Reduced motion stops infinite animations instead of speeding them up.
- The page now has an `h1` (the brand), `#explorerBody` only claims `role="tree"`
  when it actually contains treeitem rows, and a dialog's delayed first focus
  no longer steals a field the person already reached. All three came from the
  axe audit, which now runs in the browser suite and fails on any violation.
- `N`/`P` walk the chart star by star and a polite live region reads each one
  (name, type, links); the stepped star gets a ring and a label. The selection
  ring no longer relies on `strokeStyle = "var(--chart-gold)"`, which canvas
  ignores.
- On the published snapshot, axe found the banner outside every landmark and
  the journal panel scrollable without a focus stop. The banner is now a named
  `region` and `#execBody` takes focus; both audits are part of
  `test_the_exported_snapshot_needs_no_backend`, so they cannot regress.
- The icon and manifest links were root-absolute (`/static/...`), so on Pages
  they resolved to the domain root and 404ed: WebKit logged the missing
  manifest and the browser tab had no icon. The template now links them
  relatively, and two export tests fail if a head asset link leaves the
  snapshot or points at the domain root.

## Known limits (not defects)

- The chart shows a connected sample (up to 600 nodes) rather than the whole
  graph; the HUD says how many of the repository's nodes are shown.
- The chart keeps a dark sky in the light theme on purpose; its palette is
  separate from the page theme.
- Automated evidence is the browser test suite (`tests/test_ui_browser.py`,
  which includes the vendored axe audit) on Chromium, Firefox and WebKit, not a
  screen-reader session.
