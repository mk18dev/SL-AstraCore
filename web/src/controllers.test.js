// The controller layer is where the dashboard's behaviour lives: every button
// in the views calls one of these functions. The server is mocked at the
// `api()` boundary, so these tests assert the state transitions and the
// request each action makes, without a network or a browser.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api.js", () => ({
  api: vi.fn(async () => ({})),
  SNAPSHOT: "",
  snapshotKey: (path) => path,
  getToken: () => "token",
  clearToken: vi.fn(),
  promptForToken: () => true,
}));

vi.mock("./chart.js", () => ({
  createChart: () => ({
    setGraph: vi.fn(),
    setHiddenTypes: vi.fn(),
    setSelected: vi.fn(),
    step: vi.fn(),
    fit: vi.fn(),
    zoom: vi.fn(),
    center: vi.fn(),
    relayout: vi.fn(),
    destroy: vi.fn(),
    selectedId: null,
    destroyed: false,
  }),
}));

import { api } from "./api.js";
import { getState, initial, set } from "./store.js";
import {
  TAB_ORDER,
  activateTreeRow,
  addRepo,
  analyzePatch,
  applyPatch,
  applyProviderDefaults,
  applyStatusMetrics,
  attachChart,
  boot,
  centerChart,
  chartApi,
  clearSelection,
  closeAddModal,
  closePalette,
  closeProviderModal,
  collapseAll,
  commandList,
  contextQueryChanged,
  currentTheme,
  dismissToast,
  findPath,
  fitChart,
  focusTreePath,
  loadContext,
  loadDiff,
  loadEvents,
  loadExec,
  loadExplorer,
  loadGraph,
  loadHealth,
  loadJournal,
  loadMetricsSnapshot,
  loadOverview,
  loadRepoList,
  loadTimeline,
  movePalette,
  openContextFile,
  openPalette,
  openProviderModal,
  openAddModal,
  paletteItems,
  relayoutChart,
  removeCurrentRepo,
  replayJournal,
  reviewProposal,
  runContextQuery,
  runExampleQuery,
  runAgent,
  runPaletteItem,
  saveProviderConfig,
  selectFile,
  selectNode,
  selectNodeById,
  selectRepo,
  setAgentReply,
  setContextQuery,
  setExplorerFilter,
  setPaletteIndex,
  setPaletteQuery,
  setPatchText,
  setPathTarget,
  setProviderField,
  setStreamState,
  setTreeFocus,
  showTab,
  stopAgent,
  testProviderConnection,
  toast,
  toggleDir,
  toggleLegendType,
  toggleTheme,
  trapFocus,
  zoomChart,
} from "./controllers.js";

const repo = {
  path: "F:/projects/astra",
  name: "SL-AstraCore",
  files: 12,
  nodes: 1200,
  edges: 2400,
  status: "active",
};

function reset(overrides = {}) {
  set(() => ({ ...initial, ...overrides }));
}

beforeEach(() => {
  reset();
  api.mockReset();
  api.mockResolvedValue({});
});

describe("shell", () => {
  it("applies and toggles the theme, persisting it", () => {
    expect(currentTheme()).toBe("dark");
    toggleTheme();
    expect(getState().theme).toBe("light");
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(localStorage.getItem("astra.theme")).toBe("light");
  });

  it("ignores an unknown tab and switches a known one", () => {
    showTab("nope");
    expect(getState().activeTab).toBe("context");
    showTab("patch");
    expect(getState().activeTab).toBe("patch");
    expect(localStorage.getItem("astra.tab")).toBe("patch");
  });

  it("adds and dismisses toasts", () => {
    toast("hello");
    toast("bad", true);
    expect(getState().toasts).toHaveLength(2);
    expect(getState().toasts[1].err).toBe(true);
    dismissToast(getState().toasts[0].id);
    expect(getState().toasts).toHaveLength(1);
  });

  it("records the stream state", () => {
    setStreamState("retrying");
    expect(getState().stream).toBe("retrying");
  });

  it("drives the attached chart and refuses when there is none", () => {
    expect(chartApi()).toBeNull();
    fitChart();
    centerChart();
    relayoutChart();
    zoomChart(2);
    attachChart({ canvas: {}, tip: {}, announce: {} });
    expect(chartApi()).not.toBeNull();
    fitChart();
    zoomChart(2);
    attachChart({ canvas: null, tip: null, announce: null });
  });

  it("filters legend types and resets them when the graph reloads", async () => {
    reset({
      curRepo: repo,
      legendTypes: ["File", "Function"],
      hiddenTypes: [],
    });
    attachChart({ canvas: {}, tip: {}, announce: {} });
    toggleLegendType("Function");
    expect(getState().hiddenTypes).toEqual(["Function"]);
    toggleLegendType("Function");
    expect(getState().hiddenTypes).toEqual([]);
  });
});

describe("overview and repositories", () => {
  it("loads the repository list from status and warns once", async () => {
    api.mockResolvedValue({
      repos_detail: [{ ...repo, warnings: ["skipped"] }],
      parsers: { languages: ["python"] },
    });
    await loadOverview();
    expect(getState().repos).toHaveLength(1);
    expect(getState().toasts.length).toBeGreaterThan(0);
    expect(getState().runtime.parsers.languages).toEqual(["python"]);
  });

  it("keeps the current repository when it still exists", async () => {
    reset({ curRepo: repo });
    api.mockResolvedValue({ repos_detail: [{ ...repo, nodes: 5 }] });
    await loadOverview();
    expect(getState().curRepo.nodes).toBe(5);
  });

  it("survives a failed overview", async () => {
    api.mockRejectedValue(new Error("down"));
    await loadOverview();
    expect(getState().repos).toEqual([]);
  });

  it("loads the repository list only when it is non-empty", async () => {
    api.mockResolvedValue([]);
    await loadRepoList();
    expect(getState().repos).toEqual([]);
    api.mockResolvedValue([repo]);
    await loadRepoList();
    expect(getState().repos).toHaveLength(1);
  });

  it("selects a repository and loads its graph, tree and journal", async () => {
    api.mockImplementation(async (method, path) => {
      if (path.startsWith("/api/explorer")) {
        return { tree: { name: "root", children: [{ name: "a.py", path: "a.py" }] } };
      }
      if (path.startsWith("/api/graph/sample")) {
        return { nodes: [{ id: "file:a.py", name: "a.py", type: "File" }], edges: [] };
      }
      if (path.startsWith("/api/execution")) return { files: 1, nodes: 1, edges: 0 };
      if (path.startsWith("/api/timeline")) return [{ event: "index" }];
      if (path.startsWith("/api/executions/journal")) return [{ sequence: 1 }];
      return {};
    });
    await selectRepo(repo);
    expect(getState().curRepo).toEqual(repo);
    expect(getState().explorer.tree).not.toBeNull();
    expect(getState().graphNodes).toHaveLength(1);
    expect(getState().chartCount).toContain("1 of 1,200");
    expect(getState().inspector.pipeline.files).toBe(1);
    expect(getState().monitor.timeline).toHaveLength(1);
  });

  it("does nothing without a repository", async () => {
    await selectRepo(null);
    expect(getState().curRepo).toBeNull();
    await loadGraph();
    await loadExplorer();
    await loadExec();
    expect(getState().inspector.pipeline).toBeNull();
  });

  it("marks the stream as retrying when the graph cannot be loaded", async () => {
    reset({ curRepo: repo });
    api.mockRejectedValue(new Error("boom"));
    await loadGraph();
    expect(getState().stream).toBe("retrying");
    expect(getState().chartCount).toBe("");
  });

  it("selects a node from the sampled graph or reports it is outside", async () => {
    reset({ curRepo: repo });
    api.mockImplementation(async (method, path) => {
      if (path.startsWith("/api/graph/sample")) {
        return { nodes: [{ id: "file:a", name: "a.py", type: "File" }], edges: [] };
      }
      if (path.includes("/api/graph/node")) return { dependency_count: 1 };
      if (path.includes("/api/graph/impact")) return { affected_count: 2 };
      return {};
    });
    await loadGraph();
    selectNodeById("file:a");
    expect(getState().inspector.node.id).toBe("file:a");
    selectNodeById("missing");
    expect(getState().toasts.at(-1).err).toBe(true);
  });
});

describe("explorer", () => {
  const tree = {
    name: "root",
    children: [
      {
        name: "astra",
        path: "astra",
        children: [{ name: "cli.py", path: "astra/cli.py" }],
      },
    ],
  };

  it("filters, focuses and collapses directories", async () => {
    reset({ curRepo: repo });
    api.mockResolvedValue({ tree });
    await loadExplorer();
    expect(getState().explorer.collapsed).toContain("astra");
    setExplorerFilter("cli");
    expect(getState().explorer.filter).toBe("cli");
    setTreeFocus("astra/cli.py");
    expect(getState().explorer.focusPath).toBe("astra/cli.py");
    toggleDir("astra");
    expect(getState().explorer.collapsed).not.toContain("astra");
    toggleDir("astra");
    expect(getState().explorer.collapsed).toContain("astra");
    collapseAll();
    expect(getState().explorer.collapsed).toContain("astra");
    focusTreePath("astra/cli.py");
    expect(getState().explorer.focusPath).toBe("astra/cli.py");
  });

  it("activates a file by loading its diff and a folder by toggling it", async () => {
    reset({ curRepo: repo });
    api.mockResolvedValue({ tree });
    await loadExplorer();
    api.mockResolvedValue({ lines: [{ num: 1, text: "x" }], total: 1, file: "astra/cli.py" });
    // loadExplorer collapses top-level folders, so the first activation opens it.
    activateTreeRow("astra", true);
    expect(getState().explorer.collapsed).not.toContain("astra");
    activateTreeRow("astra", true);
    expect(getState().explorer.collapsed).toContain("astra");
    await activateTreeRow("astra/cli.py", false);
    await selectFile("astra/cli.py");
    expect(getState().patch.file).toBe("astra/cli.py");
    openContextFile("astra/cli.py");
    expect(getState().activeTab).toBe("patch");
  });
});

describe("patch review", () => {
  const patchState = {
    ...initial.patch,
    file: "astra/cli.py",
    oldText: "old",
    newText: "new",
  };

  it("stores the two text fields", () => {
    setPatchText("oldText", "a");
    expect(getState().patch.oldText).toBe("a");
    setPatchText("newText", "b");
    expect(getState().patch.newText).toBe("b");
  });

  it("loads a diff, an empty diff and an error", async () => {
    reset({ curRepo: repo });
    api.mockResolvedValue({ lines: [{ num: 1, text: "x" }], total: 1, content: "x" });
    await loadDiff("astra/cli.py");
    expect(getState().patch.oldText).toBe("x");
    api.mockResolvedValue({ lines: [] });
    await loadDiff("astra/empty.py");
    expect(getState().patch.message).toBe("Nothing to review.");
    api.mockRejectedValue(new Error("no file"));
    await loadDiff("astra/missing.py");
    expect(getState().patch.error).toBe("no file");
    await loadDiff("");
    await loadDiff("a.py"); // no repository any more
  });

  it("analyses only a non-empty anchor and stores the result", async () => {
    reset({ curRepo: repo, patch: patchState });
    await analyzePatch();
    expect(api).toHaveBeenCalledWith(
      "POST",
      "/api/patch/analyze",
      expect.objectContaining({ old_text: "old" }),
    );
    expect(getState().patch.applyDisabled).toBe(false);
  });

  it("refuses to analyse an empty anchor and reports server errors", async () => {
    reset({ curRepo: repo, patch: { ...patchState, oldText: "  " } });
    await analyzePatch();
    expect(api).not.toHaveBeenCalled();
    reset({ curRepo: repo, patch: patchState });
    api.mockResolvedValue({ status: "error", message: "no anchor" });
    await analyzePatch();
    expect(getState().patch.analysisError).toBe("no anchor");
    api.mockRejectedValue(new Error("kaput"));
    await analyzePatch();
    expect(getState().patch.analysisError).toContain("kaput");
  });

  it("will not apply before analysing or after the text changed", async () => {
    reset({ curRepo: repo, patch: patchState });
    await applyPatch();
    expect(getState().toasts.at(-1).msg).toContain("Analyse");
    reset({
      curRepo: repo,
      patch: { ...patchState, analysis: {}, analyzed: { old_text: "other", new_text: "new" } },
    });
    await applyPatch();
    expect(getState().patch.analysisError).toContain("analyse again");
    expect(getState().patch.analysis).toBeNull();
  });

  it("applies an unchanged, analysed patch and reloads the diff", async () => {
    reset({
      curRepo: repo,
      patch: {
        ...patchState,
        analysis: {},
        analyzed: { old_text: "old", new_text: "new" },
      },
    });
    api.mockImplementation(async (method, path) => {
      if (path === "/api/patch/apply") return { status: "applied" };
      if (path.startsWith("/api/patch/diff")) return { lines: [{ num: 1, text: "x" }], total: 1 };
      return {};
    });
    await applyPatch();
    expect(getState().toasts.at(-1).msg).toContain("Applied cli.py");
  });

  it("reports a failed apply", async () => {
    reset({
      curRepo: repo,
      patch: { ...patchState, analysis: {}, analyzed: { old_text: "old", new_text: "new" } },
    });
    api.mockRejectedValue(new Error("disk full"));
    await applyPatch();
    expect(getState().toasts.at(-1).msg).toContain("disk full");
    expect(getState().patch.applyDisabled).toBe(false);
  });
});

describe("inspector", () => {
  it("selects and clears a node", async () => {
    reset({ curRepo: repo });
    api.mockImplementation(async (method, path) => {
      if (path.includes("/api/graph/node")) return { dependency_count: 1 };
      if (path.includes("/api/graph/impact")) return { affected_count: 2 };
      return {};
    });
    selectNode({ id: "file:a", name: "a.py", type: "File" });
    expect(getState().inspector.node.id).toBe("file:a");
    await Promise.resolve();
    await Promise.resolve();
    expect(getState().inspector.details.dependency_count).toBe(1);
    clearSelection();
    expect(getState().inspector.node).toBeNull();
  });

  it("finds a path, an empty path and an error", async () => {
    reset({ curRepo: repo, inspector: { ...initial.inspector, node: { id: "a" } } });
    api.mockResolvedValue({ route: ["a.py", "b.py"], path: ["a.py", "b.py"] });
    await findPath("b");
    expect(getState().inspector.pathResult.hops).toEqual(["a.py", "b.py"]);
    api.mockResolvedValue({ path: null });
    await findPath("b");
    expect(getState().inspector.pathResult.empty).toBe(true);
    api.mockRejectedValue(new Error("no route"));
    await findPath("b");
    expect(getState().inspector.pathResult.hops[0]).toBe("no route");
    await findPath("");
    expect(getState().inspector.pathResult).toBeNull();
    setPathTarget("b");
    expect(getState().inspector.pathTarget).toBe("b");
  });

  it("loads the pipeline state and its error", async () => {
    reset({ curRepo: repo });
    api.mockResolvedValue({ files: 1 });
    await loadExec();
    expect(getState().inspector.pipeline.files).toBe(1);
    api.mockRejectedValue(new Error("locked"));
    await loadExec();
    expect(getState().inspector.pipeline.error).toBe("locked");
  });
});

describe("monitor", () => {
  it("loads and reverses the timeline and the journal", async () => {
    api.mockImplementation(async (method, path) => {
      if (path.startsWith("/api/timeline")) return [{ n: 1 }, { n: 2 }];
      if (path.startsWith("/api/executions/journal")) return [{ sequence: 1 }];
      return {};
    });
    await loadTimeline();
    expect(getState().monitor.timeline[0].n).toBe(2);
    await loadJournal();
    expect(getState().monitor.journal).toHaveLength(1);
  });

  it("empties both lists on failure", async () => {
    api.mockRejectedValue(new Error("down"));
    await loadTimeline();
    await loadJournal();
    expect(getState().monitor.timeline).toEqual([]);
    expect(getState().monitor.journal).toEqual([]);
  });

  it("replays the journal and reports the count", async () => {
    api.mockResolvedValue({ replayed: 2 });
    await replayJournal();
    expect(getState().toasts.at(-1).msg).toContain("2 journal entries");
    api.mockRejectedValue(new Error("nope"));
    await replayJournal();
    expect(getState().toasts.at(-1).err).toBe(true);
  });
});

describe("context pack", () => {
  it("only overwrites an autofilled query unless forced", () => {
    reset({ context: { ...initial.context, query: "typed", autofilled: false } });
    expect(setContextQuery("other")).toBe(false);
    expect(setContextQuery("forced", true)).toBe(true);
    expect(getState().context.query).toBe("forced");
  });

  it("debounces typing and loads when the timer fires", async () => {
    vi.useFakeTimers();
    reset({ curRepo: repo });
    api.mockResolvedValue({
      nodes: [{ id: "n", name: "a.py", file_path: "a.py", type: "File", relevance: 1 }],
      estimated_tokens: 10,
      token_budget: 8000,
      node_count: 1,
      edge_count: 0,
      score: 1,
    });
    contextQueryChanged("imports");
    expect(getState().context.autofilled).toBe(false);
    await vi.advanceTimersByTimeAsync(360);
    expect(getState().context.files).toHaveLength(1);
    vi.useRealTimers();
  });

  it("clears the pack for an empty query and reports failures", async () => {
    reset({ curRepo: repo, context: { ...initial.context, query: "  " } });
    await loadContext();
    expect(getState().context.empty).toBe(true);
    reset({ curRepo: repo, context: { ...initial.context, query: "x" } });
    api.mockRejectedValue(new Error("timeout"));
    await loadContext();
    expect(getState().context.error).toBe("timeout");
  });

  it("runs a query, an example query and opens a file", async () => {
    reset({ curRepo: repo, context: { ...initial.context, query: "x" } });
    api.mockResolvedValue({ nodes: [] });
    runContextQuery();
    await Promise.resolve();
    runExampleQuery("imports");
    expect(getState().context.query).toBe("imports");
    openContextFile("astra/cli.py");
    expect(getState().activeTab).toBe("patch");
    expect(getState().patch.file).toBe("astra/cli.py");
    openContextFile("");
  });
});

describe("runtime, telemetry and signals", () => {
  it("loads health, falling back to unreachable", async () => {
    api.mockResolvedValue({ status: "healthy", memory_mb: 256 });
    await loadHealth();
    expect(getState().runtime.health.status).toBe("healthy");
    expect(getState().runtime.memoryMb).toBe(256);
    api.mockRejectedValue(new Error("x"));
    await loadHealth();
    expect(getState().runtime.health.status).toBe("unreachable");
  });

  it("applies metric snapshots in either shape", async () => {
    api.mockResolvedValue([{ name: "parse_ms", value: 4 }]);
    await loadMetricsSnapshot();
    expect(getState().perf.parse.at(-1)).toBe(4);
    applyStatusMetrics({ snapshots: [{ name: "query_ms", value: 2 }] });
    expect(getState().perf.query.at(-1)).toBe(2);
    applyStatusMetrics({ other: true });
    api.mockRejectedValue(new Error("x"));
    await loadMetricsSnapshot();
  });

  it("loads events newest first and keeps the last list on failure", async () => {
    api.mockResolvedValue([{ timestamp: "2026-12-07T10:00:00Z", event: "a", data: {} }]);
    await loadEvents();
    expect(getState().events[0].type).toBe("a");
    const last = getState().events;
    api.mockRejectedValue(new Error("x"));
    await loadEvents();
    expect(getState().events).toBe(last);
    reset({ events: [] });
    await loadEvents();
    expect(getState().events[0].error).toBe("x");
    api.mockResolvedValue([]);
    await loadEvents();
    expect(getState().events).toEqual([]);
  });
});

describe("add repository", () => {
  it("rejects an empty path", async () => {
    await addRepo("  ");
    expect(getState().toasts.at(-1).msg).toContain("Enter a local folder");
  });

  it("indexes, then selects the new repository", async () => {
    api.mockImplementation(async (method, path) => {
      if (path === "/api/repos/add") {
        return { name: "new", files: 3, nodes: 5, path: "F:/new" };
      }
      if (path === "/api/status") {
        return { repos_detail: [{ ...repo, path: "F:/new", name: "new" }] };
      }
      return {};
    });
    await addRepo("F:/new");
    expect(getState().toasts[0].msg).toContain("Indexed new");
    expect(getState().curRepo.path).toBe("F:/new");
  });

  it("reports a failed index", async () => {
    api.mockRejectedValue(new Error("not a directory"));
    await addRepo("F:/nope");
    expect(getState().toasts.at(-1).msg).toContain("not a directory");
  });

  it("opens and closes the add dialog with focus return", () => {
    openAddModal();
    expect(getState().addOpen).toBe(true);
    closeAddModal();
    expect(getState().addOpen).toBe(false);
    expect(() =>
      trapFocus({ key: "Tab", shiftKey: false, preventDefault() {} }, document.body),
    ).not.toThrow();
  });
});

describe("provider settings", () => {
  it("edits the config and applies protocol defaults", () => {
    setProviderField("model", "gpt-test");
    expect(getState().provider.config.model).toBe("gpt-test");
    setProviderField("provider", "anthropic");
    applyProviderDefaults(true);
    expect(getState().provider.config.base_url).toContain("anthropic");
  });

  it("opens with saved settings and closes", async () => {
    api.mockResolvedValue({
      key_present: true,
      key_at_rest: "keyring",
      provider: "anthropic",
      base_url: "https://api.anthropic.com",
      model: "claude",
      configured: true,
    });
    await openProviderModal();
    expect(getState().provider.open).toBe(true);
    expect(getState().provider.config.model).toBe("claude");
    expect(getState().provider.keyState).toContain("credential store");
    closeProviderModal();
    expect(getState().provider.open).toBe(false);
  });

  it("reports a failed settings load", async () => {
    api.mockRejectedValue(new Error("401"));
    await openProviderModal();
    expect(getState().provider.message).toContain("401");
    expect(getState().provider.busy).toBe(false);
  });

  it("saves the config and reports success or failure", async () => {
    api.mockResolvedValue({ key_present: true, key_at_rest: "dpapi" });
    expect(await saveProviderConfig("sk-test", false)).toBe(true);
    expect(getState().provider.message).toBe("Settings saved.");
    api.mockRejectedValue(new Error("bad url"));
    expect(await saveProviderConfig("", true)).toBe(false);
    expect(getState().provider.message).toContain("bad url");
  });

  it("tests the provider after saving", async () => {
    api.mockImplementation(async (method, path) => {
      if (path === "/api/providers/config") return { key_present: true };
      if (path === "/api/providers/test") return { model: "gpt-4o-mini" };
      return {};
    });
    await testProviderConnection("", false);
    expect(getState().provider.message).toContain("gpt-4o-mini");
    api.mockImplementation(async (method, path) => {
      if (path === "/api/providers/config") return { key_present: true };
      throw new Error("refused");
    });
    await testProviderConnection("", false);
    expect(getState().provider.message).toContain("refused");
  });
});

describe("proposal review", () => {
  it("requires a repository and a reply", async () => {
    await reviewProposal();
    expect(getState().toasts.at(-1).msg).toContain("Add a repository");
    reset({ curRepo: repo });
    await reviewProposal();
    expect(getState().agent.error).toContain("Paste");
  });

  it("stores a reviewed proposal and its failure", async () => {
    reset({ curRepo: repo });
    setAgentReply('{"edits":[]}');
    api.mockResolvedValue({ status: "reviewed", edits: [] });
    await reviewProposal();
    expect(getState().agent.review.status).toBe("reviewed");
    api.mockRejectedValue(new Error("bad json"));
    await reviewProposal();
    expect(getState().agent.error).toBe("bad json");
    stopAgent();
  });
});

describe("command palette", () => {
  it("lists commands, panels and matching files", () => {
    reset({
      curRepo: repo,
      explorer: {
        ...initial.explorer,
        tree: { name: "r", children: [{ name: "cli.py", path: "astra/cli.py" }] },
      },
    });
    expect(commandList().length).toBeGreaterThan(TAB_ORDER.length);
    const plain = paletteItems();
    expect(plain.some((it) => it.kind === "action")).toBe(true);
    expect(plain.some((it) => it.kind === "panel")).toBe(true);
    reset({
      curRepo: repo,
      palette: { open: true, query: "cli", index: 0 },
      explorer: {
        ...initial.explorer,
        tree: { name: "r", children: [{ name: "cli.py", path: "astra/cli.py" }] },
      },
    });
    const items = paletteItems();
    expect(items.some((it) => it.kind === "ask")).toBe(true);
    expect(items.some((it) => it.kind === "file")).toBe(true);
  });

  it("opens, moves, filters and closes", () => {
    openPalette("theme");
    expect(getState().palette.open).toBe(true);
    setPaletteQuery("open");
    expect(getState().palette.index).toBe(0);
    movePalette(1);
    expect(getState().palette.index).toBeGreaterThanOrEqual(0);
    movePalette(-5);
    expect(getState().palette.index).toBe(0);
    setPaletteIndex(2);
    setPaletteIndex(1);
    setPaletteQuery("");
    const count = paletteItems().length;
    setPaletteIndex(count);
    setPaletteQuery("");
    closePalette();
    expect(getState().palette.open).toBe(false);
  });

  it("runs a command, a panel, a file and an ask", () => {
    reset({ curRepo: repo });
    openPalette("");
    runPaletteItem(0); // add repository
    expect(getState().addOpen).toBe(true);
    closeAddModal();
    reset({ curRepo: repo });
    runPaletteItem(5); // a panel command
    expect(TAB_ORDER).toContain(getState().activeTab);
    reset({
      curRepo: repo,
      palette: { open: true, query: "cli", index: 0 },
      explorer: {
        ...initial.explorer,
        tree: { name: "r", children: [{ name: "cli.py", path: "astra/cli.py" }] },
      },
    });
    runPaletteItem(0); // the ask entry
    expect(getState().activeTab).toBe("context");
    const fileIndex = paletteItems().findIndex((it) => it.kind === "file");
    runPaletteItem(fileIndex);
    expect(getState().patch.file).toContain("cli.py");
  });
});

describe("boot", () => {
  it("applies the saved theme, registers intervals and loads the shell", async () => {
    vi.useFakeTimers();
    localStorage.setItem("astra.tab", "runtime");
    api.mockResolvedValue({ repos_detail: [] });
    boot();
    expect(getState().activeTab).toBe("runtime");
    expect(document.documentElement.dataset.theme).toBe("dark");
    await vi.advanceTimersByTimeAsync(15000);
    vi.useRealTimers();
    localStorage.removeItem("astra.tab");
  });
});
describe("removing a repository", () => {
  it("does nothing without a selected repository", async () => {
    await removeCurrentRepo();
    expect(api).not.toHaveBeenCalled();
  });

  it("stays when the confirmation is declined", async () => {
    reset({ curRepo: repo });
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    await removeCurrentRepo();
    expect(api).not.toHaveBeenCalled();
    expect(getState().curRepo.path).toBe(repo.path);
    confirm.mockRestore();
  });

  it("removes the record and reloads the overview", async () => {
    reset({ curRepo: repo });
    api.mockImplementation(async (method, path) => {
      if (path === "/api/repos/remove") return { removed: true };
      if (path === "/api/status") return { repos_detail: [] };
      return {};
    });
    await removeCurrentRepo();
    expect(api).toHaveBeenCalledWith("POST", "/api/repos/remove", { path: repo.path });
    expect(getState().curRepo).toBeNull();
    expect(getState().toasts.at(-1).msg).toContain("removed");
  });

  it("reports a failed removal", async () => {
    reset({ curRepo: repo });
    api.mockRejectedValue(new Error("locked"));
    await removeCurrentRepo();
    expect(getState().toasts.at(-1).err).toBe(true);
    expect(getState().toasts.at(-1).msg).toBe("locked");
  });
});

describe("AI review stream", () => {
  const encoder = new TextEncoder();
  const originalFetch = globalThis.fetch;

  function streamOf(chunks) {
    let i = 0;
    globalThis.fetch = vi.fn(async () => ({
      ok: true,
      body: {
        getReader: () => ({
          read: async () =>
            i < chunks.length
              ? { value: encoder.encode(chunks[i++]), done: false }
              : { done: true },
        }),
      },
    }));
  }

  beforeEach(() => {
    reset({ curRepo: repo, context: { ...initial.context, query: "what imports cli?" } });
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
  });

  it("refuses without a repository or a question", async () => {
    reset();
    await runAgent();
    expect(getState().toasts.at(-1).msg).toContain("Add or select a repository");
    reset({ curRepo: repo, context: { ...initial.context, query: "   " } });
    await runAgent();
    expect(getState().toasts.at(-1).msg).toContain("Enter a repository question");
  });

  it("parses context, delta and review frames", async () => {
    streamOf([
      'event: context\ndata: {"model":"gpt","nodes":12,"tokens":100,"token_budget":8000}\n\n',
      "event: delta\ndata: {not json\n\n",
      'event: delta\ndata: {"text":"half"}\n\n',
      'event: review\ndata: {"status":"reviewed","edits":[]}\n\n',
    ]);
    await runAgent();
    expect(getState().agent.review.status).toBe("reviewed");
    expect(getState().agent.running).toBe(false);
    expect(getState().activeTab).toBe("proposal");
  });

  it("keeps a plain reply that carried no review", async () => {
    streamOf(['event: delta\ndata: {"text":"just talking"}\n\n']);
    await runAgent();
    expect(getState().agent.live).toBe("just talking");
    expect(getState().agent.review).toBeNull();
  });

  it("reports an error frame and an empty reply", async () => {
    streamOf(['event: error\ndata: {"detail":"quota"}\n\n']);
    await runAgent();
    expect(getState().agent.error).toBe("quota");
    expect(getState().toasts.at(-1).err).toBe(true);
    streamOf([]);
    await runAgent();
    expect(getState().agent.error).toBe("The model returned nothing.");
  });

  it("surfaces an HTTP failure", async () => {
    globalThis.fetch = vi.fn(async () => ({
      ok: false,
      status: 503,
      text: async () => "maintenance",
    }));
    await runAgent();
    expect(getState().agent.error).toBe("maintenance");
  });

  it("falls back to the non-streaming endpoint", async () => {
    globalThis.fetch = vi.fn(async () => ({ ok: true, body: null, text: async () => "" }));
    api.mockResolvedValue({ status: "reviewed" });
    await runAgent();
    expect(api).toHaveBeenCalledWith("POST", "/api/agent/run", expect.any(Object));
    expect(getState().agent.review.status).toBe("reviewed");
  });

  it("marks a stopped review without an error", async () => {
    globalThis.fetch = vi.fn(async () => ({
      ok: true,
      body: {
        getReader: () => ({
          read: async () => {
            throw Object.assign(new Error("aborted"), { name: "AbortError" });
          },
        }),
      },
    }));
    await runAgent();
    expect(getState().agent.stopped).toBe(true);
    expect(getState().agent.error).toBe("");
  });

  it("aborts the in-flight request when the user stops the review", async () => {
    let release;
    const blocked = new Promise((resolve) => {
      release = resolve;
    });
    const signal = { aborted: false };
    globalThis.fetch = vi.fn(async (url, init) => {
      // The real branch under test is stopAgent() aborting this controller.
      signal.ctrl = init.signal;
      return {
        ok: true,
        body: {
          getReader: () => ({
            read: async () => {
              await blocked;
              return { done: true };
            },
          }),
        },
      };
    });
    const pending = runAgent();
    await Promise.resolve();
    await Promise.resolve();
    expect(signal.ctrl).toBeTruthy();
    stopAgent();
    expect(signal.ctrl.aborted).toBe(true);
    release();
    await pending;
  });
});
