# Third-party notices

SL-AstraCore itself is MIT licensed (see `LICENSE`). The repository also
redistributes the following third-party code, either as a committed file or
inlined into the built `dashboard_real.html`.

## axe-core 4.10.2

`tests/vendor/axe.min.js` is a vendored copy of axe-core, used only by the
browser accessibility tests.

- Copyright (c) 2015-2025 Deque Systems, Inc.
- License: Mozilla Public License 2.0 (MPL-2.0)
- Source: https://github.com/dequelabs/axe-core

The file carries the MPL header; a copy of the license is available at
https://mozilla.org/MPL/2.0/. MPL-2.0 is file-level copyleft: it applies to
`axe.min.js` only and does not affect the MIT-licensed project code.

## Palandis display face

`web/src/fonts/paladins-mark.woff2` is the Palandis display face (Latin subset,
2,892 bytes) used for the maker's mark on the splash screen. It is copied from
the same author's article-finder project, self-hosted here, and inlined into
`dashboard_real.html` as a `data:` URI, so the page fetches no font from a third
party and the first screen adds no request.

Its licensing is deliberately outside this repository's dependency audit - the
file is a bundled asset, not a package, and nothing here asserts terms for it.

## React and React DOM 19

React and React DOM are bundled into `dashboard_real.html` by Vite.

- Copyright (c) Meta Platforms, Inc. and affiliates.
- License: MIT
- Source: https://github.com/facebook/react

MIT requires the copyright and permission notice to travel with substantial
portions of the software. The full text is reproduced below.

```
Copyright (c) Meta Platforms, Inc. and affiliates.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
