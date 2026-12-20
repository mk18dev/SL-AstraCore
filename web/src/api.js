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

/**
 * A link can carry the write token as `?token=...`, so an operator can open a
 * dashboard and change things without retyping it. Reads do not need it. Adopt
 * it once, then strip it from the address bar so it does not linger in history,
 * bookmarks or referrers.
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
    "Changing data needs the write token printed by SL-AstraCore (astra serve, or ASTRA_TOKEN):",
  );
  if (!supplied || !supplied.trim()) return false;
  setToken(supplied.trim());
  return true;
}

/**
 * The token is a write token. Reading the graph is public, so the page never
 * asks for one to load; a 401 can only come from an action that changes state,
 * and only then is the operator asked for the token, once, with the request
 * retried.
 *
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
  /** @type {{ headers: Record<string, string>, method?: string, body?: string }} */
  const opts = { headers: { Accept: "application/json" } };
  if (token) opts.headers.Authorization = "Bearer " + token;
  if (body) {
    opts.method = "POST";
    opts.body = JSON.stringify(body);
    opts.headers["Content-Type"] = "application/json";
  }
  let r = await fetch(path, opts);
  if (r.status === 401) {
    clearToken();
    if (!promptForToken()) {
      throw new Error("this action needs the dashboard access token");
    }
    opts.headers.Authorization = "Bearer " + token;
    r = await fetch(path, opts);
    if (r.status === 401) {
      clearToken();
      throw new Error("dashboard access token was rejected; enter the current token");
    }
  }
  if (!r.ok) {
    // The limiter answers 429 with Retry-After. Polling callers would otherwise
    // treat a short burst as a hard error, show it to the operator, and keep
    // asking inside the same window - which is how one busy tab turned into a
    // page that stayed broken for the rest of the minute.
    if (r.status === 429) {
      const wait = Number(r.headers.get("Retry-After"));
      const ms = Number.isFinite(wait) && wait > 0 ? Math.min(wait * 1000, 30_000) : 1_000;
      await new Promise((resolve) => setTimeout(resolve, ms));
      r = await fetch(path, opts);
      if (r.status === 429) {
        throw new Error(
          `the dashboard is rate limited; it asked to retry in ${Math.round(ms / 1000)}s`,
        );
      }
    }
    if (!r.ok) throw new Error((await r.text()).slice(0, 180));
  }
  return r.json();
}
