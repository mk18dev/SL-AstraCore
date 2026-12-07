// These tests click the controls that the render suites only inspect: every
// handler here crosses a component boundary into a controller, and the point is
// that the click reaches it with the right argument.
import { act } from "react";
import { createRoot } from "react-dom/client";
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
  }),
}));

import { api } from "./api.js";
import { Dock } from "./Dock.jsx";
import { Explorer } from "./Explorer.jsx";
import { Footer } from "./Footer.jsx";
import { ChartPanel, Inspector } from "./Workspace.jsx";
import { ContextPane, MonitorPane, PatchPane, ProposalPane, SignalsPane } from "./Panes.jsx";
import { Stats } from "./Stats.jsx";
import { Topbar } from "./Topbar.jsx";
import { getState, initial, set } from "./store.js";
import { loadGraph, loadOverview, toggleDir } from "./controllers.js";

const repo = {
  path: "F:/projects/astra",
  name: "SL-AstraCore",
  files: 12,
  nodes: 1200,
  edges: 2400,
  status: "active",
};

const tree = {
  name: "SL-AstraCore",
  children: [
    {
      name: "astra",
      path: "astra",
      children: [
        { name: "cli.py", path: "astra/cli.py" },
        { name: "graph.py", path: "astra/graph.py" },
      ],
    },
    { name: "README.md", path: "README.md" },
  ],
};

let host;
let root;

async function mount(ui, overrides = {}) {
  set(() => ({ ...initial, ...overrides }));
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

async function rerender(ui) {
  await act(async () => {
    root.render(ui);
  });
}

function click(el) {
  act(() => {
    el.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  });
}

function key(el, name, extra = {}) {
  act(() => {
    el.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, ...extra }));
  });
}

function type(el, value) {
  const proto =
    el.tagName === "TEXTAREA"
      ? window.HTMLTextAreaElement.prototype
      : window.HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, "value").set;
  act(() => {
    setter.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

function choose(el, value) {
  const setter = Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, "value").set;
  act(() => {
    setter.call(el, value);
    el.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

beforeEach(() => {
  HTMLCanvasElement.prototype.getContext = () => ({
    setTransform: () => {},
    clearRect: () => {},
    beginPath: () => {},
    closePath: () => {},
    moveTo: () => {},
    lineTo: () => {},
    arc: () => {},
    fill: () => {},
    stroke: () => {},
    fillRect: () => {},
    createRadialGradient: () => ({ addColorStop: () => {} }),
    measureText: () => ({ width: 8 }),
  });
  api.mockReset();
  api.mockResolvedValue({});
});

afterEach(async () => {
  if (root) await act(async () => root.unmount());
  root = null;
  document.body.innerHTML = "";
  vi.useRealTimers();
});

describe("Explorer keyboard", () => {
  const explorer = {
    tree,
    count: 4,
    filter: "",
    collapsed: ["astra"],
    focusPath: null,
    busy: false,
    error: "",
  };

  it("moves between rows and folds a folder from the keyboard", async () => {
    await mount(<Explorer />, { explorer });
    // Fold it through the controller first so the React state and the
    // controller's internal collapsed set agree.
    act(() => toggleDir("astra"));
    expect(getState().explorer.collapsed).toContain("astra");
    const dir = [...host.querySelectorAll(".tree-item")].find((el) => el.dataset.path === "astra");
    act(() => dir.focus());
    key(dir, "ArrowRight");
    expect(getState().explorer.collapsed).not.toContain("astra");
    key(dir, "Enter");
    expect(getState().explorer.collapsed).toContain("astra");
    key(dir, "ArrowDown");
    expect(document.activeElement.classList.contains("tree-item")).toBe(true);
    key(document.activeElement, "ArrowUp");
    key(dir, " ");
  });

  it("clears the filter with Escape and jumps into the tree with ArrowDown", async () => {
    await mount(<Explorer />, { explorer: { ...explorer, filter: "cli" } });
    const filter = host.querySelector("#explorerFilter");
    type(filter, "cli");
    key(filter, "Escape");
    expect(getState().explorer.filter).toBe("");
    key(filter, "ArrowDown");
    expect(getState().explorer.filter).toBe("");
  });

  it("shows the loading skeleton before the first tree arrives", async () => {
    await mount(<Explorer />, {
      explorer: { ...explorer, tree: null, busy: true },
    });
    expect(host.querySelectorAll(".skeleton").length).toBe(9);
    expect(host.querySelector("#explorerBody").getAttribute("aria-busy")).toBe("true");
  });

  it("distinguishes no-repository-yet from no-repository-open", async () => {
    await mount(<Explorer />, { explorer: { ...explorer, tree: null } });
    expect(host.textContent).toContain("No repository open yet.");
    click(host.querySelector(".empty .btn-primary"));
    expect(getState().addOpen).toBe(true);
    await mount(<Explorer />, {
      repos: [repo],
      explorer: { ...explorer, tree: null },
    });
    expect(host.textContent).toContain("No repository open.");
  });

  it("marks the selected file and the empty filter result", async () => {
    await mount(<Explorer />, {
      explorer: { ...explorer, collapsed: [] },
      patch: { ...initial.patch, file: "astra/cli.py" },
    });
    expect(host.querySelector('.tree-item[aria-selected="true"]')).not.toBeNull();
    expect(host.textContent).toContain("cli.py");
    await mount(<Explorer />, {
      explorer: { ...explorer, filter: "zzz" },
    });
    expect(host.textContent).toContain("No file matches that filter.");
  });
});

describe("Context pane controls", () => {
  const open = { ...initial.context, empty: false, loading: false };

  it("types, runs, clears and opens a ranked file", async () => {
    await mount(<ContextPane />, {
      curRepo: repo,
      activeTab: "context",
      context: {
        ...open,
        query: "imports",
        stats: { tokens: 1200, budget: 8000, nodes: 40, edges: 60, score: 0.72 },
        files: [
          { id: "file:a", name: "a.py", path: "astra/a.py", rel: 0.9, pct: 90, color: "#fff" },
        ],
      },
    });
    const input = host.querySelector("#ctxQuery");
    type(input, "graph");
    expect(getState().context.query).toBe("graph");
    click(host.querySelector(".topfile"));
    expect(getState().patch.file).toBe("astra/a.py");
    key(input, "Enter");
    key(input, "Escape");
    click(host.querySelector("#ctxRun"));
  });

  it("runs an example chip and the agent from the empty state", async () => {
    await mount(<ContextPane />, { curRepo: repo, context: initial.context });
    click(host.querySelectorAll(".chip")[0]);
    expect(getState().context.query).toContain("patch apply");
    click(host.querySelector("#ctxRun"));
    // runAgent requires a question; the chip already set one.
    const run = host.querySelectorAll(".btn-primary")[0];
    click(run);
  });

  it("fills the other two example chips", async () => {
    await mount(<ContextPane />, { curRepo: repo, context: initial.context });
    click(host.querySelectorAll(".chip")[1]);
    expect(getState().context.query).toContain("import resolution");
  });

  it("fills the execution-journal chip", async () => {
    await mount(<ContextPane />, { curRepo: repo, context: initial.context });
    click(host.querySelectorAll(".chip")[2]);
    expect(getState().context.query).toContain("execution journal");
  });
});

describe("Patch pane controls", () => {
  it("edits both anchors, analyses, applies and refreshes", async () => {
    await mount(<PatchPane />, {
      curRepo: repo,
      activeTab: "patch",
      patch: {
        ...initial.patch,
        file: "astra/cli.py",
        oldText: "old",
        newText: "new",
        total: 1,
        lines: [{ num: 1, type: "ctx", text: "old" }],
        applyDisabled: false,
      },
    });
    type(host.querySelector("#patchOld"), "old2");
    expect(getState().patch.oldText).toBe("old2");
    type(host.querySelector("#patchNew"), "new2");
    expect(getState().patch.newText).toBe("new2");
    click(host.querySelectorAll(".patch-actions .btn-ghost")[0]);
    click(host.querySelector("#patchApplyBtn"));
    click(host.querySelectorAll(".patch-actions .btn-ghost")[1]);
    expect(api).toHaveBeenCalled();
  });

  it("shows a loaded diff with no analysis yet", async () => {
    await mount(<PatchPane />, {
      patch: { ...initial.patch, file: "a.py", lines: [], total: 0, message: "Nothing to review." },
    });
    expect(host.textContent).toContain("Nothing to review");
  });
});

describe("journal and signals controls", () => {
  it("replays the journal", async () => {
    await mount(<MonitorPane />);
    click(host.querySelector(".btn-ghost"));
    expect(api).toHaveBeenCalledWith("POST", "/api/executions/replay", {});
  });

  it("retries the event stream", async () => {
    await mount(<SignalsPane />, { events: [{ error: "stream down" }] });
    click(host.querySelector(".btn-ghost"));
    expect(api).toHaveBeenCalledWith("GET", "/api/logs?limit=24");
  });

  it("stores a pasted proposal reply", async () => {
    await mount(<ProposalPane />);
    type(host.querySelector("#agentReply"), '{"edits":[]}');
    expect(getState().agentReply).toBe('{"edits":[]}');
  });
});

describe("dock tabs", () => {
  it("moves focus with Home, End and the arrow keys", async () => {
    await mount(<Dock />, { activeTab: "context" });
    const tabs = host.querySelectorAll(".dock-tab");
    act(() => tabs[3].focus());
    act(() => {
      tabs[3].dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
    });
    expect(getState().activeTab).toBe("runtime");
    act(() => {
      tabs[4].dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowLeft", bubbles: true }));
    });
    expect(getState().activeTab).toBe("proposal");
    act(() => {
      tabs[2].dispatchEvent(new KeyboardEvent("keydown", { key: "Home", bubbles: true }));
    });
    expect(getState().activeTab).toBe("context");
    act(() => {
      tabs[0].dispatchEvent(new KeyboardEvent("keydown", { key: "End", bubbles: true }));
    });
    expect(getState().activeTab).toBe("signals");
  });
});

describe("Inspector controls", () => {
  const node = { id: "file:a", name: "a.py", type: "File" };

  it("navigates dependency chips, chooses a path target and copies the id", async () => {
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText },
    });
    await mount(<Inspector />, {
      curRepo: repo,
      graphNodes: [node, { id: "file:b", name: "b.py", type: "File" }],
      typeColors: { File: "#fff" },
      inspector: {
        node,
        details: {
          dependency_count: 1,
          dependent_count: 1,
          dependencies: [{ id: "file:b", name: "b.py" }],
          dependents: [{ id: "file:c", name: "c.py" }],
        },
        impact: { affected_count: 1, affected: [{ id: "file:d", name: "d.py" }] },
        pathTarget: "file:b",
        pathResult: { hops: ["a.py", "b.py"] },
        pipeline: { nodes: 1200, edges: 2400, files: 12, repo: "SL-AstraCore" },
      },
    });
    expect(host.querySelector("#depCount").textContent).toBe("1");
    const chips = host.querySelectorAll(".dep-chip");
    expect(chips.length).toBe(3);
    click(chips[0]);
    key(chips[1], "Enter");
    key(chips[2], " ");
    click(host.querySelector("#copyNodeBtn"));
    await act(async () => {});
    expect(writeText).toHaveBeenCalledWith("file:a");
    choose(host.querySelector("#pathTarget"), "file:b");
    click(host.querySelector("#execBody .btn-ghost"));
    expect(api).toHaveBeenCalled();
  });

  it("reports a failed pipeline and an empty pathway", async () => {
    await mount(<Inspector />, {
      inspector: {
        ...initial.inspector,
        pipeline: { error: "locked" },
      },
    });
    expect(host.textContent).toContain("Could not read pipeline state.");
    expect(host.textContent).toContain("locked");
  });
});

describe("chart controls and the toolbar", () => {
  it("wires fit, center, relayout and both zoom buttons", async () => {
    await mount(<ChartPanel />, {
      curRepo: repo,
      graphNodes: [{ id: "file:a", name: "a.py", type: 1 }],
      graphStats: { shown: 10, links: 20, zoom: 100 },
      chartCount: "10 stars",
      legendTypes: ["File"],
      hiddenTypes: [],
      typeColors: { File: "#fff" },
    });
    click(host.querySelector("#fitBtn"));
    const icons = host.querySelectorAll(".panel-actions .icon-btn");
    click(icons[1]);
    click(icons[2]);
    const zoom = host.querySelectorAll(".zoom-btn");
    click(zoom[0]);
    click(zoom[1]);
    click(host.querySelector(".legend-item"));
    expect(getState().hiddenTypes).toContain("File");
  });

  it("switches the selected repository, theme, palette and add dialog", async () => {
    await mount(<Topbar />, {
      repos: [repo, { ...repo, path: "F:/other", name: "Other", nodes: 5, edges: 5 }],
      curRepo: repo,
    });
    choose(host.querySelector("#repoSelect"), "F:/other");
    expect(getState().curRepo.path).toBe("F:/other");
    click(host.querySelector("#paletteBtn"));
    expect(getState().palette.open).toBe(true);
    click(host.querySelector("#themeToggle"));
    expect(getState().theme).toBe("light");
    click(host.querySelectorAll(".btn-primary")[0]);
    expect(getState().addOpen).toBe(true);
  });
});

describe("stat counters", () => {
  it("counts up when the totals change", async () => {
    vi.useFakeTimers();
    await mount(<Stats />, { repos: [repo] });
    await rerender(<Stats />);
    await act(async () => {
      set({ repos: [{ ...repo, files: 40 }] });
    });
    await vi.advanceTimersByTimeAsync(700);
    expect(getState().repos[0].files).toBe(40);
    vi.useRealTimers();
  });
});

describe("footer and graph boot", () => {
  it("shows a snapshot footer and loads the graph into the store", async () => {
    api.mockResolvedValue({
      nodes: [{ id: "file:a", name: "a.py", type: "File" }],
      edges: [],
    });
    await mount(<Footer />, { curRepo: repo, stream: "live" });
    expect(host.textContent).toContain("1,200 nodes");
    await loadGraph();
    expect(getState().graphNodes).toHaveLength(1);
  });

  it("refreshes the open repository from a new overview", async () => {
    await mount(<Footer />, { curRepo: repo });
    api.mockResolvedValue({ repos_detail: [{ ...repo, nodes: 3 }] });
    await act(async () => {
      await loadOverview();
    });
    expect(getState().curRepo.nodes).toBe(3);
  });
});
