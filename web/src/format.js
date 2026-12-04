// @ts-check
// Presentation helpers shared by the chart and the React tree.

// ir.models.NodeType is an auto() int enum; the graph API serialises .value.
/** @type {Record<number, string>} */
export const TYPE_BY_ID = {
  1: "File",
  2: "Function",
  3: "Class",
  4: "Method",
  5: "Module",
  6: "Variable",
  7: "Constant",
  8: "Vault Concept",
  9: "Decision",
  10: "Pattern",
  11: "Conflict",
  12: "Config",
};

/** @type {Record<string, string>} */
export const TYPE_COLOR = {
  File: "#d9a84e",
  Function: "#63d3ea",
  Class: "#9d7bff",
  Method: "#8ab8ff",
  Module: "#5bd692",
  Variable: "#7ee8a2",
  Constant: "#b8e07e",
  "Vault Concept": "#f08fd0",
  Decision: "#ffb454",
  Pattern: "#ff9de2",
  Conflict: "#ff6b6b",
  Config: "#c9a227",
};

/**
 * @param {number | string | undefined} t
 * @returns {string}
 */
export const typeName = (t) =>
  typeof t === "number"
    ? TYPE_BY_ID[t] || "Node"
    : TYPE_BY_ID[Number(t)] || String(t).charAt(0).toUpperCase() + String(t).slice(1);

/**
 * @param {number | string | undefined} t
 * @returns {string}
 */
export const typeColor = (t) => TYPE_COLOR[typeName(t)] || "#8891b8";

/**
 * @param {number | null | undefined} n
 * @returns {string}
 */
export const fmt = (n) => (n ?? 0).toLocaleString();

/**
 * @param {string | number | null | undefined} s
 * @returns {string}
 */
export function ago(s) {
  if (!s) return "\u2014";
  const d = Math.round((Date.now() - new Date(s).getTime()) / 1000);
  return d < 60
    ? d + "s ago"
    : d < 3600
      ? Math.round(d / 60) + "m ago"
      : d < 86400
        ? Math.round(d / 3600) + "h ago"
        : Math.round(d / 86400) + "d ago";
}

/**
 * @param {string | null | undefined} p
 * @returns {string}
 */
export const fileName = (p) =>
  String(p || "")
    .split("/")
    .pop()
    ?.split("\\")
    .pop() ?? "";

// "Saved" is not a security property: say where the key actually lives.
/**
 * @param {string | undefined} scheme
 * @returns {string}
 */
export function keyAtRestLabel(scheme) {
  switch (scheme) {
    case "keyring":
      return "stored in this operating system's credential store";
    case "dpapi":
      return "encrypted for this Windows account (DPAPI)";
    case "environment":
      return "read from ASTRA_API_KEY in the server environment";
    case "plain":
      return "written to an owner-only file \u2014 no keyring or DPAPI on this machine";
    default:
      return "saved";
  }
}

export const PROVIDER_DEFAULTS = {
  "openai-compatible": { base_url: "https://api.openai.com/v1", model: "gpt-4o-mini" },
  anthropic: { base_url: "https://api.anthropic.com/v1", model: "claude-sonnet-4-20250514" },
  google: {
    base_url: "https://generativelanguage.googleapis.com/v1beta",
    model: "gemini-2.5-flash",
  },
};
