# Dashboard source

The dashboard is a React 19 application built by Vite into a single
self-contained page, `../dashboard_real.html`. That built file is committed,
because `astra serve`, the static snapshot exporter and the wheel all load it by
path and none of them may require a Node toolchain at runtime.

```
web/
  index.html          Vite entry; keeps the pre-paint theme script
  src/
    App.jsx           shell, routing between panels, error boundary
    ui.jsx            icon sprite, shared primitives
    Topbar.jsx        brand, repository picker, stream state, theme
    Stats.jsx         the six numbered statistics (count-up on change)
    Explorer.jsx      file tree, filters, roving tabindex
    Workspace.jsx     canvas chart chrome and the node inspector
    Panes.jsx         the seven dock panels
    Dock.jsx          tab strip, panel switching, status bar
    Overlays.jsx      add-repository, provider, command palette, toasts
    controllers.js    fetching, sequencing, keyboard/focus policy, store writes
    store.js          observable store read through useSyncExternalStore
    api.js            bearer fetch wrapper (token in sessionStorage)
    chart.js          canvas engine, framework-agnostic
    format.js         pure presentation helpers
  build.mjs           runs Vite, relocates the bundle, installs the page
  vite.config.js      single-file plugin configuration
```

## Commands

```bash
npm ci             # exact toolchain from package-lock.json
npm run dev        # Vite dev server against a running `astra serve` proxy target
npm run check      # lint, format check, types, unit tests
npm run build      # writes ../dashboard_real.html
```

`npm run build` refuses to write the page when the `<!--ASTRA_SNAPSHOT-->`
marker is missing, and refuses to write a bundle above the size budget. CI runs
`npm ci`, lint, formatting, type checking, the unit tests, then a fresh build
and `git diff --exit-code dashboard_real.html`, so a source change that was not
rebuilt cannot ship a stale page.

## Boundaries

- React owns rendering. `controllers.js` owns fetching and the policy around
  it (sequence guards, focus return, keyboard order) and writes to `store.js`.
- All DOM access outside React goes through `dom.js`, so imperative escapes
  are listed in one file instead of scattered through the controllers.
- `chart.js` stays framework-agnostic on purpose: the canvas engine, its
  pointer/wheel/touch handlers and its keyboard contract are tested through the
  rendered page, not re-implemented in React.
- No `innerHTML` or `dangerouslySetInnerHTML` anywhere; tooltips are built with
  `createElement`.
