# Vendored test assets

## axe-core 4.10.2

`axe.min.js` is the unmodified minified build of
[axe-core 4.10.2](https://www.npmjs.com/package/axe-core/v/4.10.2), downloaded
from `https://cdn.jsdelivr.net/npm/axe-core@4.10.2/axe.min.js`.

- License: Mozilla Public License 2.0 (the header is kept in the file).
- Why vendored: the browser job must audit the page without reaching a CDN, so
  the same bytes run on a laptop and in CI. It is only injected by
  `tests/test_ui_browser.py`.
