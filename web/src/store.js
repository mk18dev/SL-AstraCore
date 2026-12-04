// A tiny observable store. React subscribes through useSyncExternalStore; the
// controllers mutate it. One snapshot object, replaced on every write, so the
// identity React compares is stable between writes.

import { useSyncExternalStore } from "react";

const REDUCED =
  typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

function stored(key, fallback) {
  try {
    return localStorage.getItem(key) ?? fallback;
  } catch {
    return fallback;
  }
}

export const initial = {
  reduced: REDUCED,
  repos: [],
  curRepo: null,
  booted: false,
  error: "",
  metrics: { repos: 0, files: 0, nodes: 0, edges: 0, active: 0, last: null, warnings: [], failed: 0 },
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
    config: { provider: "openai-compatible", base_url: "https://api.openai.com/v1", model: "gpt-4o-mini" },
  },
  addOpen: false,
  palette: { open: false, query: "", index: 0 },
  toasts: [],
  theme: stored("astra.theme", "dark") === "light" ? "light" : "dark",
  stream: "idle",
  tokenExpired: false,
  warningsKey: "",
};

let state = initial;
const subscribers = new Set();

export function getState() {
  return state;
}

export function set(patch) {
  const next = typeof patch === "function" ? patch(state) : patch;
  if (!next) return state;
  state = { ...state, ...next };
  for (const fn of subscribers) fn();
  return state;
}

export function patchSlice(key, patch) {
  const current = state[key];
  return set({ [key]: { ...current, ...(typeof patch === "function" ? patch(current) : patch) } });
}

export function subscribe(fn) {
  subscribers.add(fn);
  return () => subscribers.delete(fn);
}

export function useStore() {
  return useSyncExternalStore(subscribe, getState, getState);
}
