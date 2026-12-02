# SL-AstraCore icon set

The dashboard's icons are drawn for its own "Observatory console" surface, not
taken from an icon library. This file is the spec the next icon must follow.

## Origin

The product is a local-first repository observatory: a dark instrument panel
(the "night watch" theme) with a light "day chart" alternative. The set was
drawn from that surface rather than from a named style: geometric construction,
medium-weight strokes, rounded joins, and small measurement ticks used as the
one recurring detail. Colour always comes from `currentColor`, so the gold,
cyan and light-theme inks are the page's choice, not the icon's.

## Rules (viewBox units, 24 canvas unless noted)

- **Canvas and live area:** `viewBox="0 0 24 24"`; geometry stays inside 2.5–21.5,
  centred on the 12 grid line. The 32-canvas twins keep the same 1:1.33 scale.
- **Construction:** single-colour stroked paths. Filled detail is limited to
  dots (1–1.7 radius) that act as instrument markers.
- **Weight:** 1.7 stroke on the 24 canvas; 1.9 for the tree caret so it survives
  at 12px; 2.1 on the 32 canvas. Never override stroke width in CSS.
- **Ends and corners:** round caps and round joins everywhere. Keyshape corners
  use a 1.6–2.5 radius, matching the 8–12px radii of buttons and cards.
- **Tones and layers:** one tone. Secondary measurement ticks use
  `stroke-opacity=".55"` at 1.3–1.6 width; they are never a second hue.
- **Negative space:** details are drawn as separate open paths, not masks,
  clip paths or boolean cut-outs, so the sprite can be inlined repeatedly
  without duplicate ids.
- **Optical size:** circles are drawn to radius 6.5–8 where a square would use
  13–16 units, so the round icons do not read smaller.
- **Signature:** a short calibration tick at 55% opacity appears wherever an
  icon carries secondary detail (search, moon, center, context, runtime,
  signals, cube-large). Its length and corner are the same in every icon.
- **Modifiers:** the proposal star's companion dot sits at (18.5, 18.5) at
  r=1.2; no other icon uses that corner for a modifier.

## Sizes

| Where | Display size | Drawing |
|---|---|---|
| Dock tabs | 14px | 24 canvas |
| Panel and top-bar icon buttons | 15px | 24 canvas |
| Explorer filter / chart controls | 14px | 24 canvas |
| Palette search field | 17px | 24 canvas |
| Primary button (plus) | 14px | 24 canvas |
| Tree folder/file glyphs | CSS `1em` scale | 24 canvas |
| Empty-state symbol | 26px | 32 canvas (`i-cube-large`, `i-alert-large`) |

14–17px are within 1.5× of each other and share one drawing. 26px is more than
1.5× the 15px size, so the two empty-state icons have their own 32-canvas
drawings with heavier strokes and one extra detail; they are not scaled copies.

Minimum gap at the smallest size is 1.25 display pixels (2 units at 15px).

## Shared parts

- Lens + handle: circle (10.5, 10.5, r 6.5) and `M15.2 15.2 L21 21` are copied
  into `i-search`, `i-zoom-in` and `i-zoom-out`.
- Document: `M13 3.5H7A2.5 2.5 0 0 0 4.5 6v12A2.5 2.5 0 0 0 7 20.5h10…` plus
  the `13 3.5 → 13 9.5 → 19 9.5` fold is shared by `i-patch`.
- Corner brackets in `i-fit` are the same four-arm construction as the canvas
  bounds; do not redraw them per feature.

## Decisions

- One inline `<symbol>` sprite lives at the top of `dashboard_real.html`.
  External `<img>` files cannot inherit `currentColor`, and a separate fetch
  would flash empty icons on first paint. The cost is that a renamed symbol
  must be kept in step with its `<use>`; a frontend test enforces the pairing.
- No `<mask>`, `<clipPath>` or gradient ids: an inlined icon can appear twice,
  and duplicate ids break when the first copy is hidden.
- The tree caret is a chevron, not a triangle: the explorer rows already carry
  a file/folder glyph, and a second solid shape made the row noisy at 12px.
- The "patch review" glyph is a document with a check, not a wrench: review is
  the action in this product; applying is a separate explicit step.
- The "proposal" glyph is a four-point star because proposals come from the
  same model that annotates the star chart; a generic speech bubble lost that
  connection.
- `plus` stays a plain cross with no tick: it is the only icon inside a filled
  gold button, where a secondary tone would disappear.

## Neighbours

Render a new icon beside `i-search`, `i-patch` and `i-signals`: one round
keyshape, one document keyshape and one radiating keyshape cover the three
silhouettes the set uses. Check at 14px and 15px on both themes.
