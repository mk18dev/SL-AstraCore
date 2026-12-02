# Dashboard UI/UX review

Scope: `dashboard_real.html` and the endpoints it calls. The review is based on
the rendered page at 1440×900, 1024×768, 768×1024 and 390×844, in
both themes, with a real indexed repository (2,146 nodes / 2,313 edges), plus a
source audit of every state and handler. The automated suite runs the same
render matrix on Chromium, Firefox and WebKit.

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

## Known limits (not defects)

- The chart shows a connected sample (up to 600 nodes) rather than the whole
  graph; the HUD says how many of the repository's nodes are shown.
- The chart keeps a dark sky in the light theme on purpose; its palette is
  separate from the page theme.
- Automated evidence is the browser test suite (`tests/test_ui_browser.py`,
  which includes the vendored axe audit) on Chromium, Firefox and WebKit, not a
  screen-reader session.
