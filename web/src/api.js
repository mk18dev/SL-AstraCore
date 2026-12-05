// @ts-check
// The one place the page talks to the server (or to a recorded snapshot).

/**
 * The window carries two extra properties when the page is a static snapshot.
 *
 * @typedef {Window & {
 *   ASTRA_SNAPSHOT?: string,
 *   ASTRA_SNAPSHOT_FILES?: Record<string, string>,
 * }} AstraWindow
 */

const win = /** @type {AstraWindow} */ (window);

export const SNAPSHOT = win.ASTRA_SNAPSHOT || "";

/**
 * @param {string} path
 * @returns {string}
 */
export function snapshotKey(path) {
  const u = new URL(path, location.href);
  u.searchParams.sort();
  return u.pathname + (u.search ? "?" + u.searchParams.toString() : "");
}

/** @type {string} */
let token = "";
try {
  token = sessionStorage.getItem("astra.token") || "";
} catch {
  token = "";
}

/** @type {() => void} */
let expiredHandler = () => {};

/**
 * @param {() => void} fn
 * @returns {void}
 */
export function setExpiredHandler(fn) {
  expiredHandler = fn;
}

/**
 * A shared link can carry the access token as `?token=…`, which is the only way
 * to hand someone a working link to a server that mints its token at startup.
 * Adopt it once, then strip it from the address bar so it does not linger in
 * history, bookmarks or referrers.
 *
 * @param {string} [href]
 * @returns {boolean} whether a token was adopted
 */
export function adoptTokenFromLocation(href = window.location.href) {
  /** @type {URL} */
  let url;
  try {
    url = new URL(href);
  } catch {
    return false;
  }
  const supplied = (url.searchParams.get("token") || "").trim();
  if (!supplied) return false;
  setToken(supplied);
  url.searchParams.delete("token");
  const query = url.searchParams.toString();
  try {
    window.history.replaceState(null, "", url.pathname + (query ? "?" + query : "") + url.hash);
  } catch {
    /* sandboxed frame: keep the token, leave the URL alone */
  }
  return true;
}

/** @returns {string} */
export function getToken() {
  return token;
}

/**
 * @param {string} value
 * @returns {void}
 */
export function setToken(value) {
  token = value;
  try {
    sessionStorage.setItem("astra.token", value);
  } catch {
    /* private mode */
  }
}

/** @returns {void} */
export function clearToken() {
  token = "";
  try {
    sessionStorage.removeItem("astra.token");
  } catch {
    /* private mode */
  }
}

import { askText } from "./dom.js";

/**
 * @returns {boolean} whether a token is now present
 */
export function promptForToken() {
  const supplied = askText(
    "Paste the dashboard access token printed in the SL-AstraCore terminal:",
  );
  if (!supplied || !supplied.trim()) return false;
  setToken(supplied.trim());
  return true;
}

/**
 * @param {string} method
 * @param {string} path
 * @param {any} [body]
 * @returns {Promise<any>}
 */
export async function api(method, path, body) {
  if (SNAPSHOT) {
    if (method !== "GET")
      throw new Error("This is a static snapshot: changes need the live server (astra serve).");
    const file = (win.ASTRA_SNAPSHOT_FILES || {})[snapshotKey(path)];
    if (!file) throw new Error("Not captured in this snapshot.");
    const cached = await fetch(SNAPSHOT + "/" + file, { headers: { Accept: "application/json" } });
    if (!cached.ok) throw new Error("Snapshot data is missing for this view.");
    return cached.json();
  }
  if (!token && !promptForToken()) {
    expiredHandler();
    throw new Error("dashboard access token is required");
  }
  /** @type {{ headers: Record<string, string>, method?: string, body?: string }} */
  const opts = { headers: { Accept: "application/json", Authorization: "Bearer " + token } };
  if (body) {
    opts.method = "POST";
    opts.body = JSON.stringify(body);
    opts.headers["Content-Type"] = "application/json";
  }
  const r = await fetch(path, opts);
  if (r.status === 401) {
    clearToken();
    expiredHandler();
    throw new Error("dashboard access token was rejected; enter the current token");
  }
  if (!r.ok) throw new Error((await r.text()).slice(0, 180));
  return r.json();
}
