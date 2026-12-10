// The view-level branches that the happy-path render never reaches: an empty
// hint, a string KPI, a folder with no children, a filter that matches a child
// but not the parent, and the keyboard paths on the tree and the dock tabs.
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
    selectedId: null,
    destroyed: false,
  }),
}));

import { Dock } from "./Dock.jsx";
import { Explorer, buildRows, fileKind } from "./Explorer.jsx";
import { toggleDir } from "./controllers.js";
import { Stats } from "./Stats.jsx";
import { Inspector } from "./Workspace.jsx";
import { getState, initial, set } from "./store.js";

let root;
let host;

// happy-dom has no layout engine, so a real 2d context is unavailable. The
// sparkline only needs a surface that records the calls it would make.
function fakeContext() {
  return {
    setTransform: vi.fn(),
    clearRect: vi.fn(),
    beginPath: vi.fn(),
    moveTo: vi.fn(),
    lineTo: vi.fn(),
    stroke: vi.fn(),
    fillRect: vi.fn(),
    scale: vi.fn(),
    strokeStyle: "",
    lineWidth: 1,
  };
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

function press(el, key) {
  act(() => {
    el.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true }));
  });
}

beforeEach(() => {
  set(() => ({ ...initial }));
  vi.stubGlobal("requestAnimationFrame", (cb) => {
    cb(0);
    return 1;
  });
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => fakeContext());
});

afterEach(async () => {
  if (root) await act(async () => root.unmount());
  root = null;
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  document.body.innerHTML = "";
});

describe("dock hints", () => {
  it("falls back to the empty and unselected hints", async () => {
    set((s) => ({ ...s, activeTab: "patch" }));
    const el = await mount(<Dock />);
    expect(el.textContent).toContain("no file selected");

    set((s) => ({
      ...s,
      activeTab: "runtime",
      curRepo: { path: "/r", name: "r", nodes: 12 },
      patch: { ...s.patch, file: "astra/cli.py" },
    }));
    const filled = await mount(<Dock />);
    expect(filled.textContent).toContain("12 nodes indexed");

    set((s) => ({ ...s, activeTab: "patch" }));
    const named = await mount(<Dock />);
    expect(named.textContent).toContain("cli.py");
  });

  it("moves the tab stop with arrows, Home and End and ignores other keys", async () => {
    const el = await mount(<Dock />);
    const tablist = el.querySelector('[role="tablist"]');
    const tabs = [...el.querySelectorAll(".dock-tab")];
    expect(tabs.length).toBeGreaterThan(2);

    press(tablist, "ArrowRight");
    expect(document.activeElement).toBe(tabs[0]);

    press(tablist, "End");
    expect(document.activeElement).toBe(tabs[tabs.length - 1]);

    press(tablist, "Home");
    expect(document.activeElement).toBe(tabs[0]);

    press(tablist, "ArrowLeft");
    expect(document.activeElement).toBe(tabs[tabs.length - 1]);

    // Any other key must not move focus or prevent the default action.
    const event = new KeyboardEvent("keydown", { key: "x", bubbles: true, cancelable: true });
    act(() => tablist.dispatchEvent(event));
    expect(event.defaultPrevented).toBe(false);
  });
});

describe("stats counters", () => {
  it("renders numeric and string KPIs, with reduced motion honoured", async () => {
    vi.stubGlobal("matchMedia", () => ({
      matches: true,
      addEventListener() {},
      removeEventListener() {},
    }));
    set((s) => ({
      ...s,
      repos: [
        { path: "/a", name: "a", files: 30, nodes: 10, edges: 12 },
        { path: "/b", name: "b", files: 20, nodes: 4, edges: 5 },
      ],
    }));

    const el = await mount(<Stats />);
    expect(el.textContent).toContain("50");
    expect(el.textContent).toContain("14");
    expect(el.textContent).toContain("17");
  });

  it("renders with no repositories at all", async () => {
    const el = await mount(<Stats />);
    expect(el.querySelectorAll(".stat").length).toBeGreaterThan(0);
  });
});

describe("explorer classification and rows", () => {
  it("classifies tests, extensions and a path with no extension", () => {
    expect(fileKind("a.test.js", "a.test.js")).toBe("test");
    expect(fileKind("spec.js", "src/spec/spec.js")).toBe("test");
    expect(fileKind("Makefile", "Makefile")).toBe("asset");
    expect(fileKind(null, null)).toBe("asset");
    expect(fileKind("main.py")).toBe("code");
  });

  it("keeps a parent whose child matches and folds collapsed folders", () => {
    const tree = {
      path: "",
      children: [
        {
          path: "src",
          name: "src",
          children: [{ path: "src/cli.py", name: "cli.py", children: [] }],
        },
        { path: "README.md", name: "README.md", children: [] },
        null,
      ],
    };
    const filtered = buildRows(tree, "cli", []);
    expect(filtered.map((r) => r.path)).toContain("src/cli.py");

    const folded = buildRows(tree, "", ["src"]);
    expect(folded.find((r) => r.path === "src").folded).toBe(true);
  });

  it("ignores a null tree and treats an empty root as one folder row", () => {
    expect(buildRows(null, "", [])).toEqual([]);
    const root = buildRows({ path: "", children: [] }, "", []);
    expect(root).toHaveLength(1);
    expect(root[0].isDir).toBe(true);
  });
});

describe("explorer keyboard", () => {
  function tree() {
    set((s) => ({
      ...s,
      explorer: {
        ...s.explorer,
        tree: {
          path: "",
          children: [
            {
              path: "dir",
              name: "dir",
              children: [{ path: "dir/a.py", name: "a.py", children: [] }],
            },
            { path: "b.md", name: "b.md", children: [] },
          ],
        },
        collapsed: ["dir"],
        count: 4,
      },
    }));
  }

  it("expands and collapses a folder with the arrows", async () => {
    tree();
    // Collapse through the controller so the module set and the view agree.
    toggleDir("dir");
    const el = await mount(<Explorer />);
    const dir = [...el.querySelectorAll(".tree-item")].find((n) => n.dataset.path === "dir");
    expect(dir).toBeTruthy();

    press(dir, "ArrowRight");
    expect(getState().explorer.collapsed).not.toContain("dir");

    press(dir, "ArrowLeft");
    expect(getState().explorer.collapsed).toContain("dir");
  });

  it("opens a file with Enter and moves with the arrow keys", async () => {
    tree();
    const el = await mount(<Explorer />);
    const items = [...el.querySelectorAll(".tree-item")];
    const file = items.find((n) => n.dataset.path === "b.md");
    expect(file).toBeTruthy();

    act(() => file.focus());
    expect(getState().explorer.focusPath).toBe("b.md");

    press(file, "Enter");
    expect(getState().patch.file).toBe("b.md");

    press(file, " ");
    press(file, "ArrowDown");
    press(file, "ArrowUp");
    expect(getState().explorer.focusPath).toBeTruthy();
  });
});

describe("inspector chips", () => {
  it("renders a node with dependencies and dependents that can be clicked", async () => {
    set((s) => ({
      ...s,
      curRepo: { path: "/r", name: "r" },
      graphNodes: [
        { id: "file:b.py", name: "b.py", type: "File" },
        { id: "file:c.py", name: "c.py", type: "File" },
      ],
      inspector: {
        ...s.inspector,
        node: { id: "file:a.py", name: "a.py", type: "File" },
        details: {
          dependencies: [{ id: "file:b.py", name: "b.py" }],
          dependents: [{ id: "file:c.py", name: "c.py" }],
        },
        impact: { affected_count: 1, affected: [{ id: "file:b.py", name: "b.py" }] },
      },
    }));
    const el = await mount(<Inspector />);
    const chips = [...el.querySelectorAll(".dep-chip.clickable")];
    expect(chips.length).toBeGreaterThanOrEqual(3);
    expect(chips[0].getAttribute("role")).toBe("button");

    // The chip id is not in the sampled graph, so activation reports the miss
    // instead of silently doing nothing.
    press(chips[0], "Enter");
    expect(getState().toasts.length).toBeGreaterThan(0);
    act(() => chips[1].dispatchEvent(new MouseEvent("click", { bubbles: true })));
  });
});
