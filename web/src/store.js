// @ts-check
// A tiny observable store. React subscribes through useSyncExternalStore; the
// controllers mutate it. One snapshot object, replaced on every write, so the
// identity React compares is stable between writes.

import { useSyncExternalStore } from "react";

/**
 * The single dashboard snapshot. Slices are plain objects that the controllers
 * replace wholesale through `patchSlice`; `any` marks the payloads that the
 * server controls and that no checked module reads field by field.
 *
 * @typedef {object} State
 * @property {boolean} reduced
 * @property {any[]} repos
 * @property {any} curRepo
 * @property {boolean} booted
 * @property {string} error
 * @property {{ repos: number, files: number, nodes: number, edges: number, active: number, last: any, warnings: any[], failed: number }} metrics
 * @property {{ health: any, parsers: any, memoryMb: number, backends: string }} runtime
 * @property {{ parse: any[], query: any[], context: any[] }} perf
 * @property {string} activeTab
 * @property {string} dockMeta
 * @property {{ shown: number, links: number, zoom: number, types: any[] }} graphStats
 * @property {any[]} graphNodes
 * @property {number} graphCount
 * @property {string} chartCount
 * @property {Record<string, string>} typeColors
 * @property {any[]} legendTypes
 * @property {any[]} hiddenTypes
 * @property {{ tree: any, count: number, busy: boolean, filter: string, collapsed: any[], focusPath: any, error: string }} explorer
 * @property {{ node: any, details: any, impact: any, pipeline: any, pathTarget: string, pathResult: any, busy: boolean }} inspector
 * @property {{ file: any, lines: any[], total: number, loading: boolean, error: string, oldText: string, newText: string, analysis: any, analyzed: any, analysisError: string, applyDisabled: boolean }} patch
 * @property {{ query: string, autofilled: boolean, stats: any, files: any[], loading: boolean, error: string, empty: boolean }} context
 * @property {{ status: string, tone: string, steps: any[], timeline: any[], journal: any[] }} monitor
 * @property {any[]} events
 * @property {any} agent
 * @property {string} agentReply
 * @property {{ open: boolean, busy: boolean, message: string, keyState: string, keyPresent: boolean, config: { provider: string, base_url: string, model: string } }} provider
 * @property {boolean} addOpen
 * @property {{ open: boolean, query: string, index: number }} palette
 * @property {any[]} toasts
 * @property {string} theme
 * @property {string} stream
 * @property {boolean} tokenExpired
 * @property {string} warningsKey
 */

const REDUCED =
  typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

/**
 * @template T
 * @param {string} key
 * @param {T} fallback
 * @returns {T | string}
 */
function stored(key, fallback) {
  try {
    return localStorage.getItem(key) ?? fallback;
  } catch {
    return fallback;
  }
}

/** @type {State} */
export const initial = {
  reduced: REDUCED,
  repos: [],
  curRepo: null,
  booted: false,
  error: "",
  metrics: {
    repos: 0,
    files: 0,
    nodes: 0,
    edges: 0,
    active: 0,
    last: null,
    warnings: [],
    failed: 0,
  },
  runtime: { health: null, parsers: null, memoryMb: 0, backends: "duckdb" },
  perf: { parse: [], query: [], context: [] },
  activeTab: "context",
  dockMeta: "",
  graphStats: { shown: 0, links: 0, zoom: 100, types: [] },
  graphNodes: [],
  graphCount: 0,
  chartCount: "",
  typeColors: {},
  legendTypes: [],
  hiddenTypes: [],
  explorer: {
    tree: null,
    count: 0,
    busy: false,
    filter: "",
    collapsed: [],
    focusPath: null,
    error: "",
  },
  inspector: {
    node: null,
    details: null,
    impact: null,
    pipeline: null,
    pathTarget: "",
    pathResult: null,
    busy: false,
  },
  patch: {
    file: null,
    lines: [],
    total: 0,
    loading: false,
    error: "",
    oldText: "",
    newText: "",
    analysis: null,
    analyzed: null,
    analysisError: "",
    applyDisabled: true,
  },
  context: {
    query: "",
    autofilled: true,
    stats: null,
    files: [],
    loading: false,
    error: "",
    empty: true,
  },
  monitor: { status: "Idle", tone: "", steps: [], timeline: [], journal: [] },
  events: [],
  agent: null,
  agentReply: "",
  provider: {
    open: false,
    busy: false,
    message: "",
    keyState: "",
    keyPresent: false,
    config: {
      provider: "openai-compatible",
      base_url: "https://api.openai.com/v1",
      model: "gpt-4o-mini",
    },
  },
  addOpen: false,
  palette: { open: false, query: "", index: 0 },
  toasts: [],
  theme: stored("astra.theme", "dark") === "light" ? "light" : "dark",
  stream: "idle",
  tokenExpired: false,
  warningsKey: "",
};

/** @type {State} */
let state = initial;

/** @type {Set<() => void>} */
const subscribers = new Set();

/** @returns {State} */
export function getState() {
  return state;
}

/**
 * @param {Partial<State> | ((state: State) => Partial<State> | null | undefined)} patch
 * @returns {State}
 */
export function set(patch) {
  const next = typeof patch === "function" ? patch(state) : patch;
  if (!next) return state;
  state = { ...state, ...next };
  for (const fn of subscribers) fn();
  return state;
}

/**
 * @param {string} key
 * @param {Record<string, any> | ((current: any) => any)} patch
 * @returns {State}
 */
export function patchSlice(key, patch) {
  const current = /** @type {Record<string, any>} */ (state)[key];
  const merged = { ...current, ...(typeof patch === "function" ? patch(current) : patch) };
  return set(/** @type {Partial<State>} */ ({ [key]: merged }));
}

/**
 * @param {() => void} fn
 * @returns {() => void}
 */
export function subscribe(fn) {
  subscribers.add(fn);
  return () => subscribers.delete(fn);
}

/** @returns {State} */
export function useStore() {
  return useSyncExternalStore(subscribe, getState, getState);
}
