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
