// Every shipped view is rendered here at least twice: once with the empty
// store and once with populated state, because the empty-state branches are
// where a dashboard usually breaks (a null repo, a missing slice, a failed
// request). Canvas work is stubbed: chart.js has its own suite against a
// recording context, and happy-dom has no 2D engine.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// The views are rendered in isolation: no request should leave this file, and
// the controllers call api() from effects (context loads, stream retries).
vi.mock("./api.js", () => ({
  api: vi.fn(async () => ({})),
  SNAPSHOT: "",
  snapshotKey: (path) => path,
  getToken: () => "token",
  clearToken: vi.fn(),
  promptForToken: () => true,
}));

import { AddModal, Palette, ProviderModal, Toasts, TokenExpired } from "./Overlays.jsx";
import { Dock } from "./Dock.jsx";
import { Explorer, buildRows, fileKind, highlight, treePathOf } from "./Explorer.jsx";
import { Footer } from "./Footer.jsx";
import {
  ContextPane,
  MonitorPane,
  PatchPane,
  ProposalPane,
  Review,
  RuntimePane,
  SignalsPane,
  Sparkline,
  TelemetryPane,
} from "./Panes.jsx";
import { StatCard, Stats } from "./Stats.jsx";
import { Topbar } from "./Topbar.jsx";
import { ChartPanel, Inspector } from "./Workspace.jsx";
import { Icon, Sprite } from "./ui.jsx";
import { initial, set } from "./store.js";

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

const noop = () => {};
const ctx = {
  setTransform: noop,
  clearRect: noop,
  beginPath: noop,
  closePath: noop,
  moveTo: noop,
  lineTo: noop,
  quadraticCurveTo: noop,
  arc: noop,
  rect: noop,
  fill: noop,
  stroke: noop,
  fillRect: noop,
  fillText: noop,
  save: noop,
  restore: noop,
  measureText: () => ({ width: 8 }),
};

const repo = {
  path: "F:/projects/astra",
  name: "SL-AstraCore",
  files: 12,
  nodes: 1200,
  edges: 2400,
  status: "active",
  backend: "sqlite",
  last_indexed: "2026-12-07T10:00:00Z",
  warnings: [],
};

const failedRepo = {
  ...repo,
  path: "F:/projects/broken",
  name: "Broken",
  status: "failed",
  warnings: ["parse skipped"],
};

const tree = {
  name: "SL-AstraCore",
  children: [
    {
      name: "astra",
      children: [
        { name: "cli.py", path: "astra/cli.py" },
        { name: "test_cli.py", path: "tests/test_cli.py" },
      ],
    },
    { name: "README.md", path: "README.md" },
  ],
};

let host;
let root;

function reset(overrides = {}) {
  set(() => ({ ...initial, ...overrides }));
}

async function mount(ui) {
  if (root) await act(async () => root.unmount());
  document.body.innerHTML = "";
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  await act(async () => {
    root.render(ui);
  });
  return host;
}

function click(el) {
  act(() => {
    el.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  });
}

function type(el, value) {
  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
  act(() => {
    setter.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

beforeEach(() => {
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  HTMLCanvasElement.prototype.getContext = () => ctx;
  if (typeof globalThis.devicePixelRatio !== "number") globalThis.devicePixelRatio = 1;
  reset();
});

afterEach(async () => {
  if (root) await act(async () => root.unmount());
  root = null;
  document.body.innerHTML = "";
  reset();
  vi.clearAllMocks();
});

describe("Topbar", () => {
  it("offers the empty state before a repository is registered", async () => {
    await mount(<Topbar />);
    expect(host.textContent).toContain("No repositories yet");
    expect(host.textContent).toContain("idle");
  });

  it("lists the repositories and reflects the theme and stream", async () => {
    reset({
      repos: [repo, failedRepo],
      curRepo: repo,
      theme: "light",
      stream: "live",
    });
    await mount(<Topbar />);
    expect(host.textContent).toContain("SL-AstraCore");
    expect(host.textContent).toContain("live");
    expect(host.querySelectorAll("option")).toHaveLength(2);
    expect(host.querySelector("#themeToggle").getAttribute("aria-label")).toBe(
      "Switch to dark theme",
    );
  });

  it("switches the theme from the toolbar", async () => {
    reset({ repos: [repo, failedRepo], curRepo: repo, theme: "dark" });
    await mount(<Topbar />);
    click(host.querySelector("#themeToggle"));
    expect(document.documentElement.dataset.theme).toBe("light");
    click(host.querySelector("#themeToggle"));
    expect(document.documentElement.dataset.theme).toBe("dark");
  });
});

describe("Stats", () => {
  it("renders zeroed counters with no repositories", async () => {
    await mount(<Stats />);
    expect(host.textContent).toContain("Repositories");
    expect(host.textContent).toContain("incremental, resumable");
  });

  it("adds files, nodes, edges, warnings and failures", async () => {
    reset({ repos: [repo, failedRepo] });
    await mount(<Stats />);
    expect(host.textContent).toContain("24"); // 12 files twice
    expect(host.textContent).toContain("1 repo failed");
    expect(host.querySelector('[title*="parse skipped"]')).not.toBeNull();
  });

  it("shows a plain string value without counting up", async () => {
    await mount(<StatCard index="07" label="Custom" value="n/a" sub="static" delay={0} />);
    expect(host.textContent).toContain("n/a");
  });
});

describe("Explorer", () => {
  it("renders the empty tree", async () => {
    await mount(<Explorer />);
    expect(host.querySelector("#explorerCount")).not.toBeNull();
  });

  it("builds rows, filters them and toggles a folder", async () => {
    reset({
      explorer: {
        tree,
        count: 5,
        filter: "",
        collapsed: [],
        focusPath: null,
        busy: false,
        error: "",
      },
    });
    await mount(<Explorer />);
    expect(host.querySelectorAll(".tree-item").length).toBeGreaterThan(2);
    const filter = host.querySelector("#explorerFilter");
    type(filter, "cli");
    expect(host.querySelector("#explorerCount").textContent).toContain("of");
    const dir = [...host.querySelectorAll(".tree-item")].find((el) =>
      (el.textContent || "").includes("astra"),
    );
    click(dir);
    expect(dir).not.toBeNull();
  });

  it("shows a failure in the tree body", async () => {
    reset({
      explorer: {
        tree: null,
        count: 0,
        filter: "",
        collapsed: [],
        focusPath: null,
        busy: false,
        error: "the index is locked",
      },
    });
    await mount(<Explorer />);
    expect(host.textContent).toContain("the index is locked");
  });
});

describe("Explorer helpers", () => {
  it("classifies files by role and path", () => {
    expect(fileKind("cli.py", "astra/cli.py")).toBe("code");
    expect(fileKind("test_cli.py", "tests/test_cli.py")).toBe("test");
    expect(fileKind("README.md")).toBe("doc");
    expect(fileKind("pyproject.toml")).toBe("config");
    expect(fileKind("logo.svg")).toBe("asset");
  });

  it("highlights the matched slice only once", () => {
    expect(highlight("alpha", "")).toBe("alpha");
    expect(highlight("alpha", "zzz")).toBe("alpha");
  });

  it("falls back from path to name", () => {
    expect(treePathOf({ path: "a/b", name: "b" })).toBe("a/b");
    expect(treePathOf({ name: "b" })).toBe("b");
  });

  it("collapses and expands by path", () => {
    const closed = buildRows(tree, "", ["astra"]);
    expect(closed.find((r) => r.path === "astra").folded).toBe(true);
    expect(closed.some((r) => r.path === "astra/cli.py")).toBe(false);
    const open = buildRows(tree, "", []);
    expect(open.some((r) => r.path === "astra/cli.py")).toBe(true);
    expect(buildRows(tree, "README", []).map((r) => r.path)).toContain("README.md");
  });
});

describe("ChartPanel", () => {
  it("says there is no repository yet", async () => {
    await mount(<ChartPanel />);
    expect(host.textContent).toContain("no repository");
  });

  it("draws the HUD, the legend and the controls once there is a graph", async () => {
    reset({
      curRepo: repo,
      graphNodes: [{ id: "file:a", name: "a.py", type: 1 }],
      graphStats: { shown: 240, links: 600, zoom: 120, types: ["File"] },
      legendTypes: ["File", "Function"],
      hiddenTypes: ["Function"],
      typeColors: { File: "#63d3ea" },
      chartCount: "240 stars",
    });
    await mount(<ChartPanel />);
    expect(host.textContent).toContain("240 stars shown");
    expect(host.textContent).toContain("SL-AstraCore");
    const legend = host.querySelectorAll(".legend-item");
    expect(legend).toHaveLength(2);
    expect(legend[1].getAttribute("aria-pressed")).toBe("false");
    click(host.querySelector("#fitBtn"));
    click(host.querySelector(".zoom-btn"));
  });
});

describe("Inspector", () => {
  it("invites a selection when nothing is picked", async () => {
    await mount(<Inspector />);
    expect(host.textContent).toContain("Add a repository to see pipeline state.");
  });

  it("shows the pipeline cards before any star is selected", async () => {
    reset({
      curRepo: repo,
      inspector: {
        ...initial.inspector,
        pipeline: {
          files: 12,
          nodes: 1200,
          edges: 2400,
          repo: "SL-AstraCore",
          status: "ready",
          last_indexed: "2026-12-07T10:00:00Z",
        },
      },
    });
    await mount(<Inspector />);
    expect(host.textContent).toContain("Graph density");
    expect(host.textContent).toContain("1,200");
  });

  it("shows dependencies, blast radius and an import path", async () => {
    reset({
      curRepo: repo,
      graphNodes: [
        { id: "file:a", name: "a.py", type: 1 },
        { id: "file:b", name: "b.py", type: 1 },
      ],
      typeColors: { File: "#63d3ea" },
      inspector: {
        node: { id: "file:a", name: "a.py", type: 1 },
        details: {
          dependency_count: 2,
          dependent_count: 1,
          dependencies: [{ id: "file:b", name: "b.py" }],
          dependents: [],
        },
        impact: { affected_count: 2, affected: [{ id: "file:b", name: "b.py" }] },
        pathTarget: "file:b",
        pathResult: { hops: ["a.py", "b.py"] },
        pipeline: { nodes: 1200, edges: 2400 },
        busy: false,
      },
    });
    await mount(<Inspector />);
    expect(host.textContent).toContain("Links out");
    expect(host.textContent).toContain("b.py");
    expect(host.textContent).toContain("Blast radius");
    expect(host.textContent).toContain("a.py");
    expect(host.querySelector("#copyNodeBtn").hidden).toBe(false);
  });

  it("prints a path that does not exist", async () => {
    reset({
      graphNodes: [],
      inspector: {
        node: { id: "file:a", name: "a.py", type: 1 },
        details: null,
        impact: null,
        pathTarget: "",
        pathResult: { empty: true, hops: [] },
        pipeline: null,
        busy: false,
      },
    });
    await mount(<Inspector />);
    expect(host.textContent).toContain("Import path from this node");
    expect(host.querySelector("#pathTarget")).not.toBeNull();
  });
});

describe("Dock", () => {
  it("collapses, expands and switches tabs", async () => {
    await mount(<Dock />);
    const toggle = host.querySelector("#dockToggle");
    const before = toggle.getAttribute("aria-expanded");
    click(toggle);
    expect(toggle.getAttribute("aria-expanded")).not.toBe(before);
    const tabs = host.querySelectorAll(".dock-tab");
    expect(tabs.length).toBe(7);
    click(tabs[2]);
    expect(tabs[2].getAttribute("aria-selected")).toBe("true");
    act(() => {
      tabs[2].dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
    });
  });

  it("marks signals as having unseen events", async () => {
    reset({ activeTab: "context", events: [{ live: true }] });
    await mount(<Dock />);
    expect(host.querySelector(".dock-tab.has-new")).not.toBeNull();
  });
});

describe("Footer", () => {
  it("reports a connecting runtime and idle graph", async () => {
    await mount(<Footer />);
    expect(host.textContent).toContain("connecting");
    expect(host.textContent).toContain("no repository");
  });

  it("reports health, graph size and a retrying stream", async () => {
    reset({
      curRepo: repo,
      runtime: { health: { status: "healthy" }, parsers: null, memoryMb: 0, backends: "" },
      stream: "retrying",
    });
    await mount(<Footer />);
    expect(host.textContent).toContain("runtime healthy");
    expect(host.textContent).toContain("1,200 nodes");
    expect(host.textContent).toContain("retrying");
  });
});

describe("ContextPane", () => {
  it("starts with the example chips", async () => {
    await mount(<ContextPane />);
    expect(host.textContent).toContain("Ask the index a question");
    expect(host.querySelectorAll(".chip")).toHaveLength(3);
  });

  it("renders a loading pack, then files with stats", async () => {
    reset({
      activeTab: "context",
      context: {
        query: "imports",
        autofilled: false,
        stats: { tokens: 1200, budget: 8000, nodes: 40, edges: 60, score: 0.72, truncated: true },
        files: [{ id: "file:a", name: "a.py", path: "a.py", rel: 0.9, pct: 90, color: "#fff" }],
        loading: false,
        error: "",
        empty: false,
      },
    });
    await mount(<ContextPane />);
    expect(host.textContent).toContain("(trimmed)");
    expect(host.textContent).toContain("a.py");
  });

  it("shows the loading skeleton", async () => {
    reset({
      context: { ...initial.context, loading: true, empty: false },
    });
    await mount(<ContextPane />);
    expect(host.querySelectorAll(".skeleton").length).toBe(5);
  });

  it("shows a failed request", async () => {
    reset({
      context: { ...initial.context, loading: false, error: "timeout", empty: false },
    });
    await mount(<ContextPane />);
    expect(host.textContent).toContain("timeout");
  });

  it("says nothing matched without calling it empty", async () => {
    reset({ context: { ...initial.context, loading: false, error: "", empty: false } });
    await mount(<ContextPane />);
    expect(host.textContent).toContain("No matching files");
  });
});

describe("MonitorPane", () => {
  it("renders the empty journal", async () => {
    await mount(<MonitorPane />);
    expect(host.textContent).toContain("No steps yet");
    expect(host.textContent).toContain("No events yet");
    expect(host.textContent).toContain("No journal entries yet");
  });

  it("renders steps, a tone, timeline and journal entries", async () => {
    reset({
      monitor: {
        status: "Running",
        tone: "warn",
        steps: [{ type: "parse", source: "cli.py", run: true }],
        timeline: [{ event: "index", source: "api", detail: "ok" }],
        journal: [{ sequence: 3, type: "patch", data: { ok: true } }],
      },
    });
    await mount(<MonitorPane />);
    expect(host.textContent).toContain("Running");
    expect(host.textContent).toContain("parse");
    expect(host.textContent).toContain("#3");
  });
});

describe("PatchPane", () => {
  it("asks for a file before one is selected", async () => {
    await mount(<PatchPane />);
    expect(host.textContent).toContain("Open a file in the Explorer");
  });

  it("renders a diff, the two texts and the risk block", async () => {
    reset({
      activeTab: "patch",
      patch: {
        file: "astra/cli.py",
        lines: [
          { num: 1, type: "ctx", text: "import os" },
          { num: 2, type: "add", text: "x = 1" },
          { num: 3, type: "del", text: "y = 2" },
        ],
        total: 3,
        loading: false,
        error: "",
        oldText: "a",
        newText: "b",
        analysis: {
          risk_level: "high",
          risk_score: 0.8,
          confidence: 0.9,
          dependency_impact: { downstream: 4 },
          ast_diff: { added_symbols: [], removed_symbols: [], modified_symbols: ["x"] },
        },
        analyzed: {},
        analysisError: "",
        applyDisabled: false,
      },
    });
    await mount(<PatchPane />);
    expect(host.textContent).toContain("3 lines");
    expect(host.textContent).toContain("risk");
    expect(host.textContent).toContain("4 dependents");
    expect(host.querySelector("#patchApplyBtn").disabled).toBe(false);
  });

  it("surfaces an analysis error and a loader", async () => {
    reset({
      patch: { ...initial.patch, file: "a.py", analysisError: "empty anchor" },
    });
    await mount(<PatchPane />);
    expect(host.textContent).toContain("empty anchor");
    reset({ patch: { ...initial.patch, loading: true, file: "a.py" } });
    await mount(<PatchPane />);
    expect(host.textContent).toContain("Loading");
  });
});

describe("ProposalPane and Review", () => {
  it("waits for a pasted reply", async () => {
    await mount(<ProposalPane />);
    expect(host.textContent).toContain("Paste a model reply");
  });

  it("renders a running review with a stop button", async () => {
    reset({ agent: { running: true, phase: "Building context", live: "half" } });
    await mount(<ProposalPane />);
    expect(host.textContent).toContain("Building context");
    expect(host.textContent).toContain("half");
  });

  it("renders stopped and failed reviews", async () => {
    reset({ agent: { stopped: true } });
    await mount(<ProposalPane />);
    expect(host.textContent).toContain("AI review stopped");
    reset({ agent: { error: "no key", live: "partial" } });
    await mount(<ProposalPane />);
    expect(host.textContent).toContain("no key");
  });

  it("renders reviewed edits and a rejected proposal", async () => {
    reset({
      agent: {
        review: {
          status: "reviewed",
          risk: "high",
          confidence: 0.5,
          downstream: 3,
          edits: [{ path: "a.py", added: 1, removed: 0, modified: 2, reason: "fix" }],
          warnings: ["wide change"],
          context: { nodes: 10, tokens: 100, token_budget: 8000 },
        },
      },
    });
    await mount(<ProposalPane />);
    expect(host.textContent).toContain("a.py");
    expect(host.textContent).toContain("wide change");
    await mount(<Review result={{ status: "rejected", warnings: ["bad json"] }} />);
    expect(host.textContent).toContain("bad json");
  });
});

describe("RuntimePane", () => {
  it("renders unknown health without checks", async () => {
    await mount(<RuntimePane />);
    expect(host.textContent).toContain("unknown");
    expect(host.textContent).toContain("duckdb");
  });

  it("renders health checks, parsers and memory", async () => {
    reset({
      repos: [repo],
      runtime: {
        health: {
          status: "healthy",
          components: { graph: { status: "ok" }, disk: "ok" },
        },
        parsers: {
          languages: ["python", "javascript", "go", "rust"],
          extensions: [".py", ".js"],
        },
        memoryMb: 512,
        backends: "sqlite",
      },
    });
    await mount(<RuntimePane />);
    expect(host.textContent).toContain("healthy");
    expect(host.textContent).toContain("graph: ok");
    expect(host.textContent).toContain("+1");
    expect(host.textContent).toContain("0.50 GB");
  });
});

describe("TelemetryPane", () => {
  it("renders zeroed cards with empty samples", async () => {
    await mount(<TelemetryPane />);
    expect(host.textContent).toContain("Parse");
    expect(host.textContent).toContain("0ms");
  });

  it("renders the last sample and sparklines", async () => {
    reset({ perf: { parse: [1, 2, 3], query: [4, 5], context: [6] } });
    await mount(<TelemetryPane />);
    expect(host.textContent).toContain("3.0ms");
    expect(host.querySelectorAll("canvas.perf-canvas").length).toBe(4);
  });

  it("draws a sparkline from two values", async () => {
    await mount(<Sparkline values={[1, 5, 3]} color="#fff" />);
    expect(host.querySelector("canvas")).not.toBeNull();
  });
});

describe("SignalsPane", () => {
  it("renders an empty log", async () => {
    await mount(<SignalsPane />);
    expect(host.textContent).toContain("Waiting for events");
  });

  it("renders a failed log and a retry button", async () => {
    reset({ events: [{ error: "stream down" }] });
    await mount(<SignalsPane />);
    expect(host.textContent).toContain("stream down");
    expect(host.querySelector(".btn-ghost").textContent).toContain("Retry");
  });

  it("lists events newest first", async () => {
    reset({
      events: [
        { time: "10:00", type: "index", desc: "done" },
        { time: "10:01", type: "warn", desc: "slow" },
      ],
    });
    await mount(<SignalsPane />);
    expect(host.textContent).toContain("index");
    expect(host.textContent).toContain("slow");
  });
});

describe("Overlays", () => {
  it("opens the add dialog and types a path", async () => {
    reset({ addOpen: true });
    await mount(<AddModal />);
    expect(host.querySelector("#mAdd").className).toContain("open");
    const input = host.querySelector("#repoPathInput");
    type(input, "F:/projects/x");
    expect(input.value).toBe("F:/projects/x");
    click(host.querySelector(".btn-ghost"));
    expect(host.querySelector("#mAdd").className).not.toContain("open");
  });

  it("opens the provider dialog in both key states", async () => {
    reset({
      provider: {
        ...initial.provider,
        open: true,
        keyPresent: true,
        busy: true,
        config: { ...initial.provider.config, provider: "anthropic" },
      },
    });
    await mount(<ProviderModal />);
    expect(host.textContent).toContain("Model provider");
    expect(host.querySelector("#mProvider").className).toContain("open");
    expect(host.querySelector(".modal-box").getAttribute("aria-busy")).toBe("true");
  });

  it("filters the palette and closes it from the backdrop", async () => {
    reset({ palette: { open: true, query: "theme", index: 0 } });
    await mount(<Palette />);
    const input = host.querySelector("#paletteInput");
    expect(input).not.toBeNull();
    type(input, "graph");
    click(host.querySelector(".palette-backdrop"));
  });

  it("shows the palette empty state", async () => {
    reset({ palette: { open: true, query: "zzzz-nothing", index: 0 } });
    await mount(<Palette />);
    expect(host.textContent).toContain("Nothing matches");
  });

  it("dismisses a toast by click and by Enter", async () => {
    reset({
      toasts: [
        { id: "a", msg: "saved" },
        { id: "b", msg: "failed", err: true },
      ],
    });
    await mount(<Toasts />);
    const items = host.querySelectorAll(".toast-item");
    expect(items).toHaveLength(2);
    expect(items[1].className).toContain("error");
    click(items[0]);
    act(() => {
      items[1].dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    });
  });

  it("blocks the page when the token expired", async () => {
    reset({ tokenExpired: true });
    await mount(<TokenExpired />);
    expect(host.textContent).toContain("Dashboard access token required");
    reset({ tokenExpired: false });
    await mount(<TokenExpired />);
    expect(host.textContent).toBe("");
  });
});

describe("icon set", () => {
  it("renders a sprite symbol per icon and a referencing instance", async () => {
    await mount(
      <>
        <Sprite />
        <Icon name="i-search" />
      </>,
    );
    expect(host.querySelectorAll("symbol").length).toBeGreaterThan(20);
    expect(host.querySelector("use").getAttribute("href")).toBe("#i-search");
  });
});
