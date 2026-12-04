// Every escape from React to the browser's DOM happens here.
//
// React owns rendering, but a few things are deliberately imperative: the
// theme attribute has to be set on <html>, focus has to be returned to the
// trigger that opened a dialog, the file tree needs a roving tab stop, and the
// runtime stream pauses when the tab is hidden. Naming those escapes in one
// module keeps the rest of `controllers.js` free of `document`, which is what
// makes the controller layer testable in jsdom and auditable by grep.

export const byId = (id) => document.getElementById(id);

export function setThemeAttribute(theme) {
  document.documentElement.dataset.theme = theme;
}

export function setThemeColor(theme) {
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", theme === "light" ? "#f2f4fb" : "#080b16");
}

export const treeRows = () => [...document.querySelectorAll(".tree-item")];

export const activeElement = () => document.activeElement;

export const isPageHidden = () => document.hidden;

export const onDocument = (type, handler, options) =>
  document.addEventListener(type, handler, options);

export const documentBody = () => document.body;
