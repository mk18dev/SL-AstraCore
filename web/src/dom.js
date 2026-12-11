// Every escape from React to the browser's DOM happens here.
//
// React owns rendering, but a few things are deliberately imperative: the
// theme attribute has to be set on <html>, focus has to be returned to the
// trigger that opened a dialog, the file tree needs a roving tab stop, and the
// runtime stream pauses when the tab is hidden. Naming those escapes in one
// module keeps the rest of `controllers.js` free of `document`, which is what
// makes the controller layer testable in jsdom and auditable by grep.
//
// This file is type-checked through `tsconfig.json` because `api.js` imports it.

/**
 * @param {string} id
 * @returns {HTMLElement | null}
 */
export const byId = (id) => document.getElementById(id);

/**
 * @param {string} theme
 * @returns {void}
 */
export function setThemeAttribute(theme) {
  document.documentElement.dataset.theme = theme;
}

/**
 * @param {string} theme
 * @returns {void}
 */
export function setThemeColor(theme) {
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", theme === "light" ? "#f2f4fb" : "#080b16");
}

/**
 * @returns {HTMLElement[]}
 */
export const treeRows = () =>
  /** @type {HTMLElement[]} */ ([...document.querySelectorAll(".tree-item")]);

/**
 * @returns {Element | null}
 */
export const activeElement = () => document.activeElement;

/**
 * @returns {HTMLElement}
 */
export const documentElement = () => document.documentElement;

/**
 * @returns {boolean}
 */
export const isPageHidden = () => document.hidden;

/**
 * The height a drawer or the chart has to fit into. Zero while rendering
 * without a window, which only happens in tests.
 *
 * @returns {number}
 */
export const viewportHeight = () => (typeof window === "undefined" ? 0 : window.innerHeight);

/**
 * @param {string} type
 * @param {EventListenerOrEventListenerObject} handler
 * @param {boolean | AddEventListenerOptions} [options]
 * @returns {void}
 */
export const onDocument = (type, handler, options) =>
  document.addEventListener(type, handler, options);

/**
 * @param {string} type
 * @param {EventListenerOrEventListenerObject} handler
 * @param {boolean | EventListenerOptions} [options]
 * @returns {void}
 */
export const offDocument = (type, handler, options) =>
  document.removeEventListener(type, handler, options);

/**
 * @returns {HTMLElement}
 */
export const documentBody = () => document.body;

/**
 * @returns {void}
 */
export const reloadPage = () => window.location.reload();

/**
 * The two browser prompts the dashboard still uses. They are deliberately in
 * the adapter so the controller and client modules stay free of `window`.
 *
 * @param {string} question
 * @returns {string | null}
 */
export const askText = (question) => window.prompt(question);

/**
 * @param {string} question
 * @returns {boolean}
 */
export const askConfirm = (question) => window.confirm(question);

/**
 * One element by CSS selector, for the few places that need a container rather
 * than an id (the splash inerts `.wrap`).
 *
 * @param {string} selector
 * @returns {Element | null}
 */
export const query = (selector) => document.querySelector(selector);

/**
 * Whether the URL carries a flag. `?nosplash=1` is the splash's off switch and
 * `?token=` is how a minted token is handed over, so the page reads both here.
 *
 * @param {string} name
 * @returns {boolean}
 */
export const hasQueryParam = (name) => new URLSearchParams(window.location.search).has(name);

/**
 * The engine's font-face set, or null where it exposes none (jsdom, old WebKit).
 *
 * @returns {FontFaceSet | null}
 */
export const fontFaceSet = () => document.fonts ?? null;

/**
 * @param {string} key
 * @returns {string | null}
 */
export function sessionGet(key) {
  try {
    return sessionStorage.getItem(key);
  } catch {
    return null;
  }
}

/**
 * @param {string} key
 * @param {string} value
 * @returns {void}
 */
export function sessionSet(key, value) {
  try {
    sessionStorage.setItem(key, value);
  } catch {
    /* private mode with storage blocked: the caller carries on without it */
  }
}

/**
 * @returns {boolean}
 */
export function prefersReducedMotion() {
  try {
    return Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)").matches);
  } catch {
    return false;
  }
}

/**
 * @param {string} type
 * @param {EventListenerOrEventListenerObject} handler
 * @returns {void}
 */
export const onWindow = (type, handler) => window.addEventListener(type, handler);

/**
 * @param {string} type
 * @param {EventListenerOrEventListenerObject} handler
 * @returns {void}
 */
export const offWindow = (type, handler) => window.removeEventListener(type, handler);
