// Application logic, ported from the audited single-file dashboard.
//
// The DOM contract is unchanged on purpose: ids, roles, labels and data
// attributes are what the browser tests assert on. This module owns fetching,
// sequencing, keyboard state and the chart instance; React owns rendering.

import { api, SNAPSHOT, snapshotKey, getToken, clearToken, promptForToken } from "./api.js";
import { createChart } from "./chart.js";
import { fmt, ago, fileName, typeName, PROVIDER_DEFAULTS, keyAtRestLabel } from "./format.js";
import { getState, set, patchSlice } from "./store.js";
import {
  activeElement,
  askConfirm,
  byId,
  documentBody,
  documentElement,
  isPageHidden,
  onDocument,
  setThemeAttribute,
  setThemeColor,
  treeRows,
} from "./dom.js";

export const TAB_ORDER = [
  "context",
  "monitor",
  "patch",
  "proposal",
  "runtime",
  "telemetry",
  "signals",
];
export const TAB_LABEL = {
  context: "Context",
  monitor: "Monitor",
  patch: "Patch review",
  proposal: "Proposal",
  runtime: "Runtime",
  telemetry: "Telemetry",
  signals: "Signals",
};

// ── Module state that does not drive rendering ─────────────────────────
let chart = null;
let graph = { nodes: [], edges: [] };
let degree = {};
const collapsedDirs = new Set();
let explorerTree = null;
let patchSeq = 0;
let ctxSeq = 0;
let ctxTimer = null;
let agentAbort = null;
let streamRunning = false;
let providerSeq = 0;
let lastWarningKey = "";
let addReturnFocus = null;
let providerReturnFocus = null;
let lastPointerTrigger = null;
const perfHistory = { parse: [], query: [], context: [] };

const esc = (s) =>
  String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");

export function currentTheme() {
  return getState().theme;
}

// ── Toasts ─────────────────────────────────────────────────────────────
let toastSeq = 0;
export function toast(msg, err) {
  const id = ++toastSeq;
  set((s) => ({ toasts: [...s.toasts, { id, msg, err: !!err }] }));
  setTimeout(() => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })), 4200);
}

export function dismissToast(id) {
  set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) }));
}

// ── Shell: theme, tabs, footer ─────────────────────────────────────────
export function applyTheme(theme, persist) {
  setThemeAttribute(theme);
  if (persist) {
    try {
      localStorage.setItem("astra.theme", theme);
    } catch {
      /* private mode */
    }
  }
  setThemeColor(theme);
  set({ theme });
}

export function toggleTheme() {
  applyTheme(getState().theme === "light" ? "dark" : "light", true);
}

export function showTab(name, opts) {
  if (!TAB_ORDER.includes(name)) return;
  set({ activeTab: name });
  if (!(opts && opts.silent)) {
    try {
      history.replaceState(null, "", "#" + name);
    } catch {
      /* file:// */
    }
  }
  try {
    localStorage.setItem("astra.tab", name);
  } catch {
    /* private mode */
  }
  if (name === "telemetry") loadMetricsSnapshot();
  if (name === "signals") loadEvents();
}

export function markTabNew() {
  /* the badge is derived from unread events in React */
}

export function setStreamState(state) {
  set({ stream: state });
}

function paintFooter() {
  /* footer values are derived in React from curRepo + health */
}

// ── Chart wiring ───────────────────────────────────────────────────────
export function attachChart({ canvas, tip, announce }) {
  chart = createChart({
    canvas,
    tip,
    announce,
    onStats: (stats) => set({ graphStats: stats }),
    onSelect: (node) => {
      if (node) selectNode(node);
      else clearSelection();
    },
  });
  return () => {
    chart?.destroy();
    chart = null;
  };
}

export function chartApi() {
  return chart;
}

export function fitChart() {
  chart?.fit();
}
export function centerChart() {
  chart?.center();
}
export function relayoutChart() {
  chart?.relayout();
}
export function zoomChart(factor) {
  chart?.zoom(factor);
}

export function toggleLegendType(type) {
  const hidden = new Set(getState().hiddenTypes);
  if (hidden.has(type)) hidden.delete(type);
  else hidden.add(type);
  const list = [...hidden];
  set({ hiddenTypes: list });
  chart?.setHiddenTypes(list);
}

// ── Overview ───────────────────────────────────────────────────────────
export async function loadOverview() {
  try {
    const d = await api("GET", "/api/status");
    const fresh = d.repos_detail || [];
    const previous = getState().curRepo;
    let nextRepo = previous;
    if (previous) {
      const still = fresh.find((r) => r.path === previous.path);
      if (still) nextRepo = still;
    }
    if (d.parsers) patchSlice("runtime", { parsers: d.parsers });
    set({ repos: fresh, curRepo: nextRepo });
    if (fresh.length && !nextRepo) {
      let preferred = null;
      try {
        preferred = localStorage.getItem("astra.repo");
      } catch {
        /* private mode */
      }
      selectRepo(fresh.find((r) => r.path === preferred) || fresh[0]);
    }
    const warnings = fresh.flatMap((r) => (r.warnings || []).map((w) => `${r.name}: ${w}`));
    const failed = fresh.filter((r) => r.status === "failed");
    const warningKey = warnings.concat(failed.map((r) => r.name)).join("|");
    if (warningKey && warningKey !== lastWarningKey) {
      toast(
        `${warnings.length + failed.length} indexing warning(s) — open the Runtime panel`,
        true,
      );
    }
    lastWarningKey = warningKey;
    paintFooter();
  } catch (e) {
    console.error("overview", e);
  } finally {
    // The splash waits on this flag, not on a fixed timer: a failed first
    // overview still means "stop covering the app and show it".
    if (!getState().booted) set({ booted: true });
  }
}

export async function selectRepo(repo) {
  if (!repo) return;
  try {
    localStorage.setItem("astra.repo", repo.path);
  } catch {
    /* private mode */
  }
  explorerTree = null;
  collapsedDirs.clear();
  set((s) => ({
    curRepo: repo,
    explorer: {
      tree: null,
      count: 0,
      busy: true,
      filter: "",
      collapsed: [],
      focusPath: null,
      error: "",
    },
    inspector: {
      node: null,
      details: null,
      impact: null,
      pathTarget: "",
      pathResult: null,
      busy: true,
      pipeline: null,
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
      ...s.context,
      query: "",
      autofilled: true,
      stats: null,
      files: [],
      error: "",
      empty: true,
      loading: false,
    },
    activeTab: s.activeTab,
  }));
  await Promise.all([loadExplorer(), loadGraph(), loadExec(), loadTimeline(), loadJournal()]);
}

export async function removeCurrentRepo() {
  const repo = getState().curRepo;
  if (!repo) return;
  if (
    !askConfirm(
      `Remove ${repo.name} from the index?\n\nThe repository's files are not touched — only this tool's record of them.`,
    )
  )
    return;
  try {
    await api("POST", "/api/repos/remove", { path: repo.path });
    set({ curRepo: null });
    toast(`${repo.name} removed`);
    await loadOverview();
  } catch (e) {
    toast(e.message || "Could not remove the repository", true);
  }
}

export async function loadRepoList() {
  try {
    const list = await api("GET", "/api/repos");
    if (!Array.isArray(list) || !list.length) return;
    set({ repos: list });
  } catch {
    /* the status-derived list stands */
  }
}

// ── Chart loading ──────────────────────────────────────────────────────
export async function loadGraph() {
  const repo = getState().curRepo;
  if (!repo) return;
  set({ chartCount: "loading…" });
  try {
    const d = await api("GET", `/api/graph/sample?path=${encodeURIComponent(repo.path)}&limit=240`);
    graph = {
      nodes: Array.isArray(d.nodes) ? d.nodes : [],
      edges: Array.isArray(d.edges) ? d.edges : [],
    };
    degree = {};
    graph.edges.forEach((e) => {
      degree[e.source] = (degree[e.source] || 0) + 1;
      degree[e.target] = (degree[e.target] || 0) + 1;
    });
    const colors = {};
    graph.nodes.forEach((n) => {
      colors[typeName(n.type)] = colors[typeName(n.type)] || typeColorSafe(n.type);
    });
    const types = [...new Set(graph.nodes.map((n) => typeName(n.type)))].sort();
    set({
      graphNodes: graph.nodes,
      typeColors: colors,
      legendTypes: types,
      hiddenTypes: [],
      chartCount: `${fmt(graph.nodes.length)} of ${fmt(repo.nodes || 0)}`,
      inspector: {
        ...getState().inspector,
        node: null,
        details: null,
        impact: null,
        pathResult: null,
      },
    });
    chart?.setGraph(graph);
  } catch {
    // A recorded snapshot may not contain this view; that is not a stream
    // failure, and the footer must keep saying "snapshot".
    set({
      chartCount: SNAPSHOT ? "not in this snapshot" : "",
      graphStats: { shown: 0, links: 0, zoom: 100, types: [] },
    });
    if (!SNAPSHOT) setStreamState("retrying");
  }
}

export function selectNodeById(id) {
  const node = graph.nodes.find((x) => String(x.id) === String(id));
  if (node) selectNode(node);
  else toast("That node is outside the sampled chart.", true);
}

// ── Explorer ───────────────────────────────────────────────────────────
function walkTree(node, fn) {
  if (!node) return;
  fn(node);
  (node.children || []).forEach((child) => walkTree(child, fn));
}
const treePath = (n) => n.path || n.name;

function syncExplorer(patch = {}) {
  patchSlice("explorer", patch);
}

export async function loadExplorer() {
  const repo = getState().curRepo;
  if (!repo) return;
  syncExplorer({ busy: true, error: "" });
  try {
    const d = await api("GET", `/api/explorer?path=${encodeURIComponent(repo.path)}`);
    explorerTree = d.tree || null;
    let count = 0;
    walkTree(explorerTree, () => count++);
    collapsedDirs.clear();
    if (explorerTree)
      (explorerTree.children || []).forEach((c) => {
        if ((c.children || []).length) collapsedDirs.add(treePath(c));
      });
    syncExplorer({
      tree: explorerTree,
      count,
      busy: false,
      collapsed: [...collapsedDirs],
      focusPath: null,
      error: "",
    });
  } catch (e) {
    syncExplorer({ busy: false, error: e.message || "Could not list this repository." });
  }
}

export function setExplorerFilter(value) {
  syncExplorer({ filter: value });
}

export function toggleDir(path) {
  if (collapsedDirs.has(path)) collapsedDirs.delete(path);
  else collapsedDirs.add(path);
  syncExplorer({ collapsed: [...collapsedDirs], focusPath: path });
}

export function collapseAll() {
  if (!explorerTree) return;
  collapsedDirs.clear();
  walkTree(explorerTree, (n) => {
    if ((n.children || []).length) collapsedDirs.add(treePath(n));
  });
  syncExplorer({ collapsed: [...collapsedDirs] });
}

export function setTreeFocus(path) {
  syncExplorer({ focusPath: path });
}

export function focusTreePath(path) {
  syncExplorer({ focusPath: path });
  requestAnimationFrame(() => {
    const rows = treeRows();
    const el = rows.find((x) => x.dataset.path === path);
    if (el) {
      rows.forEach((x) => {
        x.tabIndex = -1;
      });
      el.tabIndex = 0;
      el.focus();
    }
  });
}

export function activateTreeRow(path, isDir) {
  if (isDir) {
    toggleDir(path);
    focusTreePath(path);
    return;
  }
  selectFile(path);
}

export function selectFile(path) {
  set((s) => ({ patch: { ...s.patch, file: path } }));
  loadDiff(path);
  if (setContextQuery(fileName(path))) loadContext();
  markTabNew("patch");
}

// ── Patch review ───────────────────────────────────────────────────────
export function setPatchText(field, value) {
  patchSlice("patch", (p) => ({
    [field]: value,
    analysis: p.analysis ? null : p.analysis,
    analyzed: p.analysis ? null : p.analyzed,
    applyDisabled: p.analysis ? true : p.applyDisabled,
    analysisError: p.analysis ? "Text changed after analysis — analyse again." : p.analysisError,
  }));
}

export async function loadDiff(filePath) {
  const repo = getState().curRepo;
  if (!repo || !filePath) return;
  const seq = ++patchSeq;
  patchSlice("patch", {
    file: filePath,
    loading: true,
    error: "",
    lines: [],
    total: 0,
    analysis: null,
    analyzed: null,
    analysisError: "",
    applyDisabled: true,
  });
  try {
    const d = await api(
      "GET",
      `/api/patch/diff?path=${encodeURIComponent(repo.path)}&file_path=${encodeURIComponent(filePath)}`,
    );
    if (seq !== patchSeq) return;
    if (!d.lines || !d.lines.length) {
      patchSlice("patch", {
        loading: false,
        error: "",
        lines: [],
        total: 0,
        message: d.message || "Nothing to review.",
      });
      return;
    }
    const body = d.content != null ? d.content : d.lines.map((l) => l.text).join("\n");
    patchSlice("patch", {
      loading: false,
      file: d.file || filePath,
      lines: d.lines,
      total: d.total,
      oldText: body,
      newText: "",
      message: "",
    });
  } catch (e) {
    if (seq !== patchSeq) return;
    patchSlice("patch", { loading: false, error: e.message || "Could not load this file." });
  }
}

function patchEdit() {
  const p = getState().patch;
  return { file_path: p.file, old_text: p.oldText, new_text: p.newText };
}

export async function analyzePatch() {
  const repo = getState().curRepo;
  if (!repo || !getState().patch.file) return;
  const edit = patchEdit();
  if (!edit.old_text.trim()) return;
  try {
    const d = await api("POST", "/api/patch/analyze", { path: repo.path, ...edit });
    if (d.status === "error") {
      patchSlice("patch", {
        analysis: null,
        analysisError: d.message || "Could not analyse.",
        applyDisabled: true,
      });
      return;
    }
    patchSlice("patch", {
      analysis: d,
      analyzed: { old_text: edit.old_text, new_text: edit.new_text },
      analysisError: "",
      applyDisabled: false,
    });
  } catch (e) {
    patchSlice("patch", {
      analysis: null,
      analysisError: `Analysis failed: ${e.message || ""}`,
      applyDisabled: true,
    });
  }
}

export async function applyPatch() {
  const repo = getState().curRepo;
  const p = getState().patch;
  if (!repo || !p.file) return;
  if (!p.analysis || !p.analyzed) {
    toast("Analyse the patch first.", true);
    patchSlice("patch", { applyDisabled: true });
    return;
  }
  const edit = patchEdit();
  if (edit.old_text !== p.analyzed.old_text || edit.new_text !== p.analyzed.new_text) {
    patchSlice("patch", {
      analysis: null,
      analyzed: null,
      applyDisabled: true,
      analysisError: "Text changed after analysis — analyse again.",
    });
    toast("The edit changed since it was analysed. Analyse again before applying.", true);
    return;
  }
  patchSlice("patch", { applyDisabled: true });
  try {
    const d = await api("POST", "/api/patch/apply", { path: repo.path, ...patchEdit() });
    toast(
      d.status === "applied" ? `Applied ${fileName(p.file)}` : d.message || "Not applied",
      d.status !== "applied",
    );
    await loadDiff(p.file);
    await loadContext();
  } catch (e) {
    toast(e.message || "Apply failed", true);
    patchSlice("patch", { applyDisabled: false });
  }
}

// ── Inspector ──────────────────────────────────────────────────────────
export function clearSelection() {
  set((s) => ({
    inspector: { ...s.inspector, node: null, details: null, impact: null, pathResult: null },
  }));
  chart?.setSelected?.(null);
  loadExec();
}

export function selectNode(node) {
  if (!node) return;
  set((s) => ({
    inspector: { ...s.inspector, node, details: null, impact: null, pathResult: null, busy: true },
  }));
  chart?.setSelected(node.id);
  if (setContextQuery(node.name)) loadContext();
  loadNodeDetails(node);
}

async function loadNodeDetails(node) {
  const repo = getState().curRepo;
  if (!repo) return;
  const current = () => getState().inspector.node;
  api(
    "GET",
    `/api/graph/node?path=${encodeURIComponent(repo.path)}&node_id=${encodeURIComponent(node.id)}`,
  )
    .then((d) => {
      if (d.error || (current() && current().id !== node.id)) return;
      patchSlice("inspector", { details: d });
    })
    .catch(() => {});
  api(
    "GET",
    `/api/graph/impact?path=${encodeURIComponent(repo.path)}&node_id=${encodeURIComponent(node.id)}&depth=2`,
  )
    .then((d) => {
      if (d.error || (current() && current().id !== node.id)) return;
      patchSlice("inspector", { impact: d });
    })
    .catch(() => {});
}

export async function findPath(targetId) {
  const repo = getState().curRepo;
  const node = getState().inspector.node;
  if (!repo || !node || !targetId) {
    patchSlice("inspector", { pathResult: null });
    return;
  }
  try {
    const d = await api(
      "GET",
      `/api/graph/path?path=${encodeURIComponent(repo.path)}` +
        `&from_id=${encodeURIComponent(node.id)}&to_id=${encodeURIComponent(targetId)}`,
    );
    if (d.route === null || d.path === null || !d.path || !d.path.length) {
      patchSlice("inspector", { pathResult: { hops: [], empty: true } });
      return;
    }
    const hops = (d.route || d.path).map((h) =>
      typeof h === "string" ? fileName(h) : h.name || String(h.id),
    );
    patchSlice("inspector", { pathResult: { hops, empty: false } });
  } catch (e) {
    patchSlice("inspector", {
      pathResult: { hops: [e.message || "No import path."], empty: true },
    });
  }
}

export function setPathTarget(id) {
  patchSlice("inspector", { pathTarget: id });
}

export async function loadExec() {
  const repo = getState().curRepo;
  if (!repo) {
    patchSlice("inspector", { pipeline: null, node: null });
    return;
  }
  try {
    const d = await api("GET", `/api/execution?path=${encodeURIComponent(repo.path)}`);
    patchSlice("inspector", { pipeline: d, node: null });
  } catch (e) {
    patchSlice("inspector", { pipeline: { error: e.message || "Could not read pipeline state." } });
  }
}

// ── Timeline, journal, steps ───────────────────────────────────────────
export async function loadTimeline() {
  try {
    const rows = await api("GET", "/api/timeline?limit=12");
    patchSlice("monitor", { timeline: Array.isArray(rows) ? rows.slice().reverse() : [] });
  } catch {
    patchSlice("monitor", { timeline: [] });
  }
}

export async function loadJournal() {
  try {
    const rows = await api("GET", "/api/executions/journal?limit=10");
    patchSlice("monitor", { journal: Array.isArray(rows) ? rows.slice().reverse() : [] });
  } catch {
    patchSlice("monitor", { journal: [] });
  }
}

export async function replayJournal() {
  try {
    const d = await api("POST", "/api/executions/replay", {});
    const n = d.replayed ?? d.count ?? (d.events ? d.events.length : 0);
    toast(n ? `Replayed ${n} journal entr${n === 1 ? "y" : "ies"}` : "Nothing to replay");
    await loadJournal();
  } catch (e) {
    toast(e.message || "Replay failed", true);
  }
}

// ── Context ────────────────────────────────────────────────────────────
export function setContextQuery(value, force) {
  const ctx = getState().context;
  if (!force && ctx.query.trim() && !ctx.autofilled) return false;
  patchSlice("context", { query: value, autofilled: true });
  return true;
}

export function contextQueryChanged(value) {
  patchSlice("context", { query: value, autofilled: false });
  clearTimeout(ctxTimer);
  ctxTimer = setTimeout(loadContext, 350);
}

export function runContextQuery() {
  clearTimeout(ctxTimer);
  loadContext();
}

export async function loadContext() {
  const repo = getState().curRepo;
  if (!repo) return;
  const q = getState().context.query.trim();
  if (!q) {
    patchSlice("context", { stats: null, files: [], loading: false, error: "", empty: true });
    return;
  }
  const seq = ++ctxSeq;
  patchSlice("context", { loading: true, error: "", empty: false });
  try {
    const d = await api(
      "GET",
      `/api/context?path=${encodeURIComponent(repo.path)}&query=${encodeURIComponent(q)}&max_tokens=8000`,
    );
    if (seq !== ctxSeq) return;
    const ranked = (d.nodes || []).slice(0, 10);
    const rels = ranked.map((n) => Number(n.relevance ?? d.score ?? 0));
    const best = Math.max(...rels, 1e-9);
    const files = ranked.map((n, i) => {
      const rel = rels[i];
      const pct = Math.max(2, Math.min(100, Math.round((rel / best) * 100)));
      return {
        id: String(n.id),
        name: n.name,
        path: n.file_path || n.path || "",
        type: n.type,
        color: typeColorSafe(n.type),
        pct,
        rel,
      };
    });
    patchSlice("context", {
      loading: false,
      stats: {
        tokens: d.estimated_tokens,
        budget: d.token_budget,
        nodes: d.node_count,
        edges: d.edge_count,
        score: d.score,
        truncated: !!d.truncated,
      },
      files,
      error: "",
      empty: false,
    });
  } catch (e) {
    if (seq !== ctxSeq) return;
    patchSlice("context", {
      loading: false,
      stats: null,
      files: [],
      error: e.message || "Context request failed.",
    });
  }
}

const TYPE_COLORS = {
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
function typeColorSafe(type) {
  return TYPE_COLORS[typeName(type)] || "#8891b8";
}

export function openContextFile(file) {
  if (!file) return;
  selectFile(file);
  showTab("patch");
}

export function runExampleQuery(value) {
  patchSlice("context", { query: value, autofilled: false });
  runContextQuery();
}

// ── Runtime / telemetry / signals ──────────────────────────────────────
export async function loadHealth() {
  try {
    const health = await api("GET", "/api/health");
    patchSlice("runtime", (r) => ({
      health,
      memoryMb:
        typeof health.memory_mb === "number" && health.memory_mb > 0
          ? health.memory_mb
          : r.memoryMb,
    }));
  } catch {
    patchSlice("runtime", { health: { status: "unreachable" } });
  }
}

function pushHist(arr, v) {
  arr.push(v);
  if (arr.length > 24) arr.shift();
}

export async function loadMetricsSnapshot() {
  try {
    const d = await api("GET", "/api/metrics/snapshot");
    const snaps = Array.isArray(d) ? d : (d && d.snapshots) || [];
    if (snaps.length) applyMetrics(snaps);
  } catch {
    /* the last known series stay on screen */
  }
}

function applyMetrics(snaps) {
  const find = (k) => snaps.filter((s) => s.name && s.name.includes(k)).pop()?.value;
  const parse = find("parse");
  const query = find("query");
  const ctx = find("context");
  pushHist(perfHistory.parse, parse ?? perfHistory.parse.at(-1) ?? 8);
  pushHist(perfHistory.query, query ?? perfHistory.query.at(-1) ?? 3);
  pushHist(perfHistory.context, ctx ?? perfHistory.context.at(-1) ?? 40);
  set({
    perf: {
      parse: [...perfHistory.parse],
      query: [...perfHistory.query],
      context: [...perfHistory.context],
    },
  });
}

export function applyStatusMetrics(metrics) {
  if (Array.isArray(metrics)) applyMetrics(metrics);
  else if (metrics && Array.isArray(metrics.snapshots)) applyMetrics(metrics.snapshots);
}

export async function loadEvents() {
  try {
    const evts = await api("GET", "/api/logs?limit=24");
    if (!evts.length) {
      set({ events: [] });
      return;
    }
    set({
      events: evts
        .slice()
        .reverse()
        .slice(0, 14)
        .map((e) => ({
          time: e.timestamp ? new Date(e.timestamp).toLocaleTimeString() : "—",
          type: e.event || "event",
          desc: JSON.stringify(e.data || {}).slice(0, 90),
        })),
    });
  } catch (e) {
    /* a transient poll failure must not erase the last good list */
    if (getState().events.length) return;
    set({ events: [{ error: e.message || "Could not read the signal log." }] });
  }
}

// ── Add repository ─────────────────────────────────────────────────────
export function rememberPointerTrigger(event) {
  const target =
    event.target && event.target.closest
      ? event.target.closest('button,a,[role="button"],input,select,textarea,[tabindex]')
      : null;
  if (target) lastPointerTrigger = target;
}

function returnFocusTarget() {
  const active = activeElement();
  if (active && active !== documentBody() && active !== documentElement()) return active;
  if (lastPointerTrigger && lastPointerTrigger.isConnected) return lastPointerTrigger;
  return null;
}

export function focusIfOutside(container, id) {
  requestAnimationFrame(() => {
    if (!container) return;
    const visible = container.classList.contains("open") || !container.hidden;
    if (!visible) return;
    const active = activeElement();
    if (container.contains(active) && active !== documentBody()) return;
    const el = byId(id);
    if (el) el.focus();
  });
}

export function openAddModal() {
  addReturnFocus = returnFocusTarget();
  set({ addOpen: true });
  requestAnimationFrame(() => focusIfOutside(byId("mAdd"), "repoPathInput"));
}

export function closeAddModal() {
  set({ addOpen: false });
  if (addReturnFocus && addReturnFocus.focus) addReturnFocus.focus();
  addReturnFocus = null;
}

export async function addRepo(path) {
  if (!path || !path.trim()) {
    toast("Enter a local folder path first.", true);
    return;
  }
  closeAddModal();
  try {
    const d = await api("POST", "/api/repos/add", { path: path.trim() });
    toast(`Indexed ${d.name}: ${fmt(d.files)} files, ${fmt(d.nodes)} nodes.`);
    set({ curRepo: null });
    await loadOverview();
    const repos = getState().repos;
    await selectRepo(repos.find((r) => r.path === d.path) || repos[repos.length - 1]);
  } catch (e) {
    toast("Failed to index: " + e.message, true);
  }
}

// ── Focus trap ─────────────────────────────────────────────────────────
export function trapFocus(event, container) {
  if (event.key !== "Tab" || !container) return;
  const items = [
    ...container.querySelectorAll("a[href],button,input,select,textarea,[tabindex]"),
  ].filter((el) => !el.disabled && el.tabIndex >= 0 && el.getClientRects().length);
  if (!items.length) return;
  const first = items[0];
  const last = items[items.length - 1];
  const inside = container.contains(activeElement());
  if (event.shiftKey && (activeElement() === first || !inside)) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && (activeElement() === last || !inside)) {
    event.preventDefault();
    first.focus();
  }
}

export function openDialog() {
  const palette = byId("palette");
  if (palette && !palette.hidden) return palette;
  if (getState().addOpen) return byId("mAdd");
  if (getState().provider.open) return byId("mProvider");
  return null;
}

// ── Provider settings ──────────────────────────────────────────────────
export function setProviderField(field, value) {
  patchSlice("provider", (p) => ({ config: { ...p.config, [field]: value }, message: p.message }));
}

export function applyProviderDefaults(force) {
  const cfg = getState().provider.config;
  const defaults = PROVIDER_DEFAULTS[cfg.provider];
  if (!defaults) return;
  const base = cfg.base_url || "";
  const model = cfg.model || "";
  const isDefaultBase = Object.values(PROVIDER_DEFAULTS).some((d) => d.base_url === base.trim());
  const isDefaultModel = Object.values(PROVIDER_DEFAULTS).some((d) => d.model === model.trim());
  patchSlice("provider", (p) => ({
    config: {
      ...p.config,
      base_url: force || !base.trim() || isDefaultBase ? defaults.base_url : p.config.base_url,
      model: force || !model.trim() || isDefaultModel ? defaults.model : p.config.model,
    },
  }));
}

export async function openProviderModal() {
  providerSeq += 1;
  const seq = providerSeq;
  providerReturnFocus = returnFocusTarget();
  patchSlice("provider", {
    open: true,
    busy: true,
    message: "Loading saved settings…",
    keyState: "Loading saved settings…",
  });
  try {
    const config = await api("GET", "/api/providers/config");
    if (seq !== providerSeq) return;
    patchSlice("provider", {
      busy: false,
      keyPresent: !!config.key_present,
      config: {
        provider: config.provider || "openai-compatible",
        base_url: config.base_url || "https://api.openai.com/v1",
        model: config.model || "gpt-4o-mini",
      },
      keyState: config.key_present
        ? "An API key is " + keyAtRestLabel(config.key_at_rest) + ". Leave blank to preserve it."
        : "No API key saved. Some local providers do not require one.",
      message: config.configured
        ? "Settings loaded."
        : "Configure a model endpoint to enable AI review.",
    });
    requestAnimationFrame(() => focusIfOutside(byId("mProvider"), "providerModel"));
  } catch (e) {
    if (seq !== providerSeq) return;
    patchSlice("provider", {
      busy: false,
      message: "Could not load settings: " + (e.message || ""),
    });
  }
}

export function closeProviderModal() {
  providerSeq += 1;
  patchSlice("provider", { open: false });
  if (providerReturnFocus && providerReturnFocus.focus) providerReturnFocus.focus();
  providerReturnFocus = null;
}

export async function saveProviderConfig(apiKey, clearKey) {
  const cfg = getState().provider.config;
  try {
    const saved = await api("POST", "/api/providers/config", {
      provider: cfg.provider,
      base_url: (cfg.base_url || "").trim(),
      model: (cfg.model || "").trim(),
      api_key: apiKey ?? "",
      clear_api_key: !!clearKey,
    });
    patchSlice("provider", {
      keyPresent: !!saved.key_present,
      keyState: saved.key_present
        ? "API key is " + keyAtRestLabel(saved.key_at_rest) + ". It is never returned by the API."
        : "No API key saved.",
      message: "Settings saved.",
    });
    toast("Model settings saved.");
    return true;
  } catch (e) {
    patchSlice("provider", { message: "Save failed: " + (e.message || "") });
    toast("Could not save model settings.", true);
    return false;
  }
}

export async function testProviderConnection(apiKey, clearKey) {
  if (!(await saveProviderConfig(apiKey, clearKey))) return;
  patchSlice("provider", { message: "Testing provider connection…" });
  try {
    const result = await api("POST", "/api/providers/test", {});
    patchSlice("provider", { message: "Connected · " + result.model });
    toast("Provider connection successful.");
  } catch (e) {
    patchSlice("provider", { message: "Connection failed: " + (e.message || "") });
    toast("Provider test failed.", true);
  }
}

// ── Proposal review (pasted JSON) ──────────────────────────────────────
export function setAgentReply(text) {
  set({ agentReply: text });
}

export async function reviewProposal() {
  const repo = getState().curRepo;
  if (!repo) {
    toast("Add a repository first", true);
    return;
  }
  const reply = getState().agentReply.trim();
  if (!reply) {
    set({
      agent: {
        phase: "",
        live: "",
        running: false,
        review: null,
        error: "Paste the model's reply.",
      },
    });
    return;
  }
  set({ agent: { phase: "Reviewing…", live: "", running: true, review: null, error: "" } });
  try {
    const d = await api("POST", "/api/agent/propose", { path: repo.path, reply });
    set({ agent: { phase: "", live: "", running: false, review: d, error: "" } });
  } catch (e) {
    set({
      agent: {
        phase: "",
        live: "",
        running: false,
        review: null,
        error: e.message || "Could not review.",
      },
    });
  }
}

// ── AI review, streamed ────────────────────────────────────────────────
export function stopAgent() {
  if (agentAbort) {
    agentAbort.abort();
    agentAbort = null;
  }
}

export async function runAgent() {
  const repo = getState().curRepo;
  if (!repo) {
    toast("Add or select a repository first.", true);
    return;
  }
  const query = getState().context.query.trim();
  if (!query) {
    toast("Enter a repository question first.", true);
    const field = byId("ctxQuery");
    if (field) field.focus();
    return;
  }
  // Running the agent is a write, so this is the one place that asks up front
  // rather than waiting for a 401 in the middle of a stream.
  if (!getToken() && !promptForToken()) {
    set({
      agent: {
        phase: "",
        live: "",
        running: false,
        review: null,
        error: "Running the agent needs the write token.",
      },
    });
    return;
  }
  showTab("proposal");
  set({ agent: { phase: "Building context…", live: "", running: true, review: null, error: "" } });
  if (agentAbort) agentAbort.abort();
  agentAbort = typeof AbortController !== "undefined" ? new AbortController() : null;
  let replyText = "";
  const bump = (patch) => patchSlice("agent", patch);
  try {
    const response = await fetch("/api/agent/stream", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        Authorization: "Bearer " + getToken(),
      },
      body: JSON.stringify({ path: repo.path, query, max_tokens: 8000 }),
      signal: agentAbort ? agentAbort.signal : undefined,
    });
    if (!response.ok || !response.body) {
      const detail = await response.text().catch(() => "");
      if (response.ok && !response.body) {
        const result = await api("POST", "/api/agent/run", {
          path: repo.path,
          query,
          max_tokens: 8000,
        });
        agentAbort = null;
        set({ agent: { phase: "", live: "", running: false, review: result, error: "" } });
        return;
      }
      throw new Error(detail || "HTTP " + response.status);
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let reviewResult = null;
    let streamError = "";
    const handle = (frame) => {
      let eventName = "message";
      let data = "";
      frame.split("\n").forEach((line) => {
        if (line.startsWith("event:")) eventName = line.slice(6).trim();
        else if (line.startsWith("data:")) data += line.slice(5).trim();
      });
      if (!data) return;
      let parsed;
      try {
        parsed = JSON.parse(data);
      } catch {
        return;
      }
      if (eventName === "context") {
        bump({
          phase:
            "Model " +
            (parsed.model || "unknown") +
            " · " +
            fmt(parsed.nodes) +
            " nodes · " +
            fmt(parsed.tokens) +
            "/" +
            fmt(parsed.token_budget) +
            " tokens",
        });
      } else if (eventName === "delta") {
        replyText += parsed.text || "";
        bump({ live: replyText });
      } else if (eventName === "error") {
        streamError = parsed.detail || "the model request failed";
      } else if (eventName === "review") {
        reviewResult = parsed;
      }
    };
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
      let cut;
      while ((cut = buffer.indexOf("\n\n")) >= 0) {
        handle(buffer.slice(0, cut));
        buffer = buffer.slice(cut + 2);
      }
    }
    if (buffer.trim()) handle(buffer);
    agentAbort = null;
    if (streamError) throw new Error(streamError);
    if (reviewResult)
      set({ agent: { phase: "", live: "", running: false, review: reviewResult, error: "" } });
    else if (!replyText)
      set({
        agent: {
          phase: "",
          live: "",
          running: false,
          review: null,
          error: "The model returned nothing.",
        },
      });
    else set({ agent: { phase: "", live: replyText, running: false, review: null, error: "" } });
  } catch (e) {
    agentAbort = null;
    if (e && e.name === "AbortError") {
      set({
        agent: {
          phase: "",
          live: replyText,
          running: false,
          review: null,
          error: "",
          stopped: true,
        },
      });
      return;
    }
    set({
      agent: { phase: "", live: replyText, running: false, review: null, error: e.message || "" },
    });
    toast("AI review failed.", true);
  }
}

// ── Live runtime stream ────────────────────────────────────────────────
function prependStreamEvent(evt) {
  const row = {
    time: new Date().toLocaleTimeString(),
    type: evt.type || "event",
    desc: JSON.stringify(evt.detail || {}).slice(0, 90),
    live: true,
  };
  set((s) => ({ events: [row, ...s.events].slice(0, 14) }));
}

const PHASES = [
  [/repo_registered|registered/i, "Registered"],
  [/scan_started|scan/i, "Scanning"],
  [/graph_updated|indexed|index/i, "Indexing"],
  [/context_built|context/i, "Building context"],
  [/patch_applied|patch/i, "Applying patch"],
];

function updateMonitor(evt) {
  const t = evt.type || "";
  const phase = PHASES.find(([re]) => re.test(t));
  let status = null;
  let tone = null;
  if (t.includes("started") || t.includes("scan")) {
    status = "Running";
    tone = "warn";
  } else if (t.includes("completed") || t.includes("updated") || t.includes("failed")) {
    status = phase ? phase[1] : "Complete";
    tone = t.includes("failed") ? "bad" : "ok";
  }
  const step = { type: t || "event", source: evt.source || "runtime", run: t.includes("started") };
  patchSlice("monitor", (m) => ({
    status: status ?? m.status,
    tone: tone ?? m.tone,
    steps: [step, ...m.steps.filter((s) => s.type !== "step-empty")].slice(0, 8),
  }));
}

export async function setupRuntimeStream() {
  if (streamRunning) return;
  streamRunning = true;
  if (SNAPSHOT) {
    setStreamState("snapshot");
    return;
  }
  let retryDelay = 1000;
  try {
    while (!isPageHidden()) {
      try {
        // The stream is a read, so it is public: an anonymous tab connects
        // instead of being asked for a token. The header is only attached when
        // a token is already held, for a deployment that gates reads.
        const held = getToken();
        /** @type {Record<string, string>} */
        const headers = { Accept: "text/event-stream" };
        if (held) headers.Authorization = "Bearer " + held;
        const response = await fetch("/api/stream", { headers });
        if (response.status === 401) {
          // A read should never need a token; if it does, this deployment
          // gates reads, so say so once and stop retrying instead of looping.
          clearToken();
          toast("The server requires a token to read the live stream.", true);
          break;
        }
        if (!response.ok || !response.body) throw new Error("runtime stream unavailable");
        retryDelay = 1000;
        setStreamState("live");
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        while (!isPageHidden()) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const blocks = buffer.split(/\r?\n\r?\n/);
          buffer = blocks.pop() || "";
          for (const block of blocks) {
            const data = block
              .split(/\r?\n/)
              .filter((line) => line.startsWith("data:"))
              .map((line) => line.slice(5).trim())
              .join("\n");
            if (!data) continue;
            try {
              const evt = JSON.parse(data);
              prependStreamEvent(evt);
              updateMonitor(evt);
            } catch {
              /* ignore malformed frame */
            }
          }
        }
        reader.releaseLock();
      } catch {
        setStreamState(isPageHidden() ? "paused" : "retrying");
        if (!isPageHidden()) await new Promise((resolve) => setTimeout(resolve, retryDelay));
        retryDelay = Math.min(retryDelay * 2, 30000);
      }
    }
  } finally {
    streamRunning = false;
    setStreamState(SNAPSHOT ? "snapshot" : "idle");
  }
}

// ── Command palette ────────────────────────────────────────────────────
export function commandList() {
  const cmds = [
    { kind: "action", label: "Add repository…", hint: "Ctrl N", run: openAddModal },
    { kind: "action", label: "Model settings", hint: "", run: openProviderModal },
    { kind: "action", label: "Switch light / dark theme", hint: "", run: toggleTheme },
    { kind: "action", label: "Fit star chart", hint: "0", run: fitChart },
    { kind: "action", label: "Re-run star chart layout", hint: "", run: relayoutChart },
  ];
  TAB_ORDER.forEach((t) =>
    cmds.push({
      kind: "panel",
      label: "Open " + TAB_LABEL[t] + " panel",
      hint: "",
      run: () => showTab(t),
    }),
  );
  return cmds;
}

function collectFiles() {
  const out = [];
  const tree = getState().explorer.tree;
  walkTree(tree, (n) => {
    if (n && n.path && !(n.children || []).length) out.push(n.path);
  });
  return out;
}

export function paletteItems() {
  const s = getState();
  const query = s.palette.query.trim().toLowerCase();
  const items = [];
  if (query && s.curRepo)
    items.push({
      kind: "ask",
      label: `Build context for “${s.palette.query.trim()}”`,
      hint: "enter",
      value: s.palette.query.trim(),
    });
  for (const c of commandList()) {
    if (query && !c.label.toLowerCase().includes(query)) continue;
    items.push(c);
  }
  if (query) {
    for (const f of collectFiles()) {
      const low = f.toLowerCase();
      const base = low.split("/").pop();
      const rank = base.startsWith(query)
        ? 0
        : base.includes(query)
          ? 1
          : low.includes(query)
            ? 2
            : -1;
      if (rank < 0) continue;
      items.push({ kind: "file", label: f, hint: fileName(f), rank });
    }
  }
  return items.slice(0, 60);
}

export function openPalette(seed) {
  addReturnFocus = null;
  const palette = byId("palette");
  set({ palette: { open: true, query: seed || "", index: 0 } });
  requestAnimationFrame(() => {
    const box = byId("palette");
    if (box) focusIfOutside(box, "paletteInput");
  });
  void palette;
}

export function closePalette() {
  const open = getState().palette.open;
  if (!open) return;
  set((s) => ({ palette: { ...s.palette, open: false } }));
  const target = lastPointerTrigger;
  if (target && target.isConnected && target !== documentBody()) target.focus();
}

export function setPaletteQuery(value) {
  patchSlice("palette", () => ({ query: value, index: 0 }));
}

export function setPaletteIndex(index) {
  patchSlice("palette", { index });
}

export function movePalette(delta) {
  const count = paletteItems().length;
  patchSlice("palette", (p) => ({ index: Math.max(0, Math.min(count - 1, p.index + delta)) }));
}

export function runPaletteItem(index) {
  const it = paletteItems()[index];
  if (!it) return;
  const wasOpen = getState().palette.open;
  if (wasOpen) {
    set((s) => ({ palette: { ...s.palette, open: false } }));
  }
  if (it.kind === "file") {
    selectFile(it.label);
    showTab("patch");
    return;
  }
  if (it.kind === "ask") {
    setContextQuery(it.value, true);
    showTab("context");
    loadContext();
    return;
  }
  it.run?.();
}

// ── Boot ───────────────────────────────────────────────────────────────
export function boot() {
  applyTheme(getState().theme, false);
  let savedTab = "context";
  try {
    savedTab = localStorage.getItem("astra.tab") || "context";
  } catch {
    /* private mode */
  }
  showTab(TAB_ORDER.includes(savedTab) ? savedTab : "context", { silent: true });

  onDocument("pointerdown", rememberPointerTrigger, true);
  onDocument("visibilitychange", () => {
    if (!isPageHidden()) setupRuntimeStream();
  });

  setupRuntimeStream();
  loadOverview();
  loadEvents();
  loadHealth();
  setInterval(() => {
    if (!isPageHidden()) loadEvents();
  }, 20000);
  setInterval(() => {
    if (!isPageHidden()) loadOverview();
  }, 15000);
  setInterval(() => {
    if (!isPageHidden()) loadHealth();
  }, 15000);
  setInterval(() => {
    if (!isPageHidden()) loadMetricsSnapshot();
  }, 15000);
  setInterval(() => {
    if (!isPageHidden()) loadRepoList();
  }, 30000);
}

export { esc, fmt, ago, fileName, typeName, snapshotKey };
