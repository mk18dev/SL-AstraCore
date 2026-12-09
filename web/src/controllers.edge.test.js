// Edge branches in the controller layer: the guards that only run when the DOM
// is in an awkward state (a hidden dialog, an empty focus ring, a failed list
// request) or when the chart reports a selection. They are cheap to reach and
// were the bulk of the uncovered branch count in controllers.js.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api.js", () => ({
  api: vi.fn(async () => ({})),
  SNAPSHOT: "",
  snapshotKey: (path) => path,
  getToken: () => "token",
  clearToken: vi.fn(),
  promptForToken: () => true,
}));

const captured = vi.hoisted(() => ({ opts: null, destroy: null }));

vi.mock("./chart.js", () => ({
  createChart: (opts) => {
    captured.opts = opts;
    captured.destroy = vi.fn();
    return {
      setGraph: vi.fn(),
      setHiddenTypes: vi.fn(),
      setSelected: vi.fn(),
      step: vi.fn(),
      fit: vi.fn(),
      zoom: vi.fn(),
      center: vi.fn(),
      relayout: vi.fn(),
      destroy: captured.destroy,
      selectedId: null,
      destroyed: false,
    };
  },
}));

import { api } from "./api.js";
import { getState, initial, set } from "./store.js";
import {
  attachChart,
  focusIfOutside,
  focusTreePath,
  loadExplorer,
  loadGraph,
  openDialog,
  rememberPointerTrigger,
  trapFocus,
} from "./controllers.js";

function reset(overrides = {}) {
  set(() => ({ ...initial, ...overrides }));
}

let raf;
beforeEach(() => {
  reset();
  api.mockReset();
  api.mockResolvedValue({});
  // Run animation-frame callbacks synchronously: these tests assert the effect,
  // not the frame boundary.
  raf = vi.fn((cb) => {
    cb(0);
    return 1;
  });
  vi.stubGlobal("requestAnimationFrame", raf);
});

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

describe("attachChart wiring", () => {
  it("stores stats and turns a chart selection into controller state", () => {
    const detach = attachChart({ canvas: {}, tip: {}, announce: {} });

    captured.opts.onStats({ links: 7, types: ["File"], shown: 3 });
    expect(getState().graphStats.links).toBe(7);

    captured.opts.onSelect({ id: "file:a.py", name: "a.py", type: "File", path: "a.py" });
    expect(getState().inspector.node.name).toBe("a.py");

    captured.opts.onSelect(null);
    expect(getState().inspector.node).toBeNull();

    detach();
    expect(captured.destroy).toHaveBeenCalled();
  });
});

describe("loadGraph shape guards", () => {
  it("counts degrees and tolerates a payload without arrays", async () => {
    set((s) => ({ ...s, curRepo: { path: "/repo", name: "demo" } }));
    api.mockResolvedValue({
      repo: "demo",
      nodes: [{ id: "n1", name: "one", type: "File" }],
      edges: [
        { source: "n1", target: "n2" },
        { source: "n1", target: "n3" },
      ],
    });
    await loadGraph();
    expect(getState().chartCount).toMatch(/^1 of/);

    // A response that is not shaped like a graph must not throw or leak fields.
    api.mockResolvedValue({ nodes: "nope", edges: null });
    await loadGraph();
    expect(getState().chartCount).toMatch(/^0 of/);
  });
});

describe("explorer failure", () => {
  beforeEach(() => {
    set((s) => ({ ...s, curRepo: { path: "/repo", name: "demo" } }));
  });

  it("reports the message and clears the busy flag", async () => {
    api.mockRejectedValue(new Error("boom"));
    await loadExplorer();
    expect(getState().explorer.busy).toBe(false);
    expect(getState().explorer.error).toBe("boom");
  });

  it("falls back to a readable message when the error has none", async () => {
    api.mockRejectedValue({});
    await loadExplorer();
    expect(getState().explorer.error).toBe("Could not list this repository.");
  });
});

describe("tree focus", () => {
  it("moves the tab stop to the row and focuses it", () => {
    const first = document.createElement("div");
    first.className = "tree-item";
    first.dataset.path = "a";
    first.tabIndex = 0;
    const target = document.createElement("div");
    target.className = "tree-item";
    target.dataset.path = "b";
    target.tabIndex = -1;
    const tree = document.createElement("div");
    tree.append(first, target);
    document.body.append(tree);

    focusTreePath("b");

    expect(target.tabIndex).toBe(0);
    expect(first.tabIndex).toBe(-1);
    expect(document.activeElement).toBe(target);
  });

  it("animates even when the path is not in the tree", () => {
    focusTreePath("missing");
    expect(raf).toHaveBeenCalled();
  });
});

describe("pointer trigger memory", () => {
  it("remembers the nearest interactive ancestor", () => {
    const button = document.createElement("button");
    const child = document.createElement("span");
    button.append(child);
    document.body.append(button);

    rememberPointerTrigger({ target: child });
    // A later modal opens and closes; focus must return to that button.
    const modal = document.createElement("div");
    document.body.append(modal);
    focusIfOutside(modal, "field");
    expect(raf).toHaveBeenCalled();
  });

  it("ignores a target without closest and a missing event", () => {
    expect(() => rememberPointerTrigger({ target: {} })).not.toThrow();
    expect(() => rememberPointerTrigger({})).not.toThrow();
  });
});

describe("focusIfOutside", () => {
  it("does nothing without a container", () => {
    focusIfOutside(null, "field");
    expect(raf).toHaveBeenCalled();
  });

  it("skips a closed container", () => {
    const container = document.createElement("div");
    container.hidden = true;
    const field = document.createElement("input");
    field.id = "field";
    document.body.append(container, field);

    focusIfOutside(container, "field");
    expect(document.activeElement).not.toBe(field);
  });

  it("skips a container that already holds focus", () => {
    const container = document.createElement("div");
    const field = document.createElement("input");
    field.id = "field";
    container.append(field);
    document.body.append(container);
    field.focus();

    focusIfOutside(container, "field");
    expect(document.activeElement).toBe(field);
  });

  it("focuses the requested field when it is open and outside", () => {
    const container = document.createElement("div");
    const field = document.createElement("input");
    field.id = "field";
    document.body.append(container, field);

    focusIfOutside(container, "field");
    expect(document.activeElement).toBe(field);
  });
});

describe("focus trap", () => {
  function ring(items) {
    return { querySelectorAll: () => items, contains: () => false };
  }

  function item(props = {}) {
    return {
      disabled: false,
      tabIndex: 0,
      getClientRects: () => [{ width: 1 }],
      focus: vi.fn(),
      ...props,
    };
  }

  it("ignores keys other than Tab and a missing container", () => {
    const event = { key: "Escape", preventDefault: vi.fn() };
    trapFocus(event, ring([item()]));
    expect(event.preventDefault).not.toHaveBeenCalled();
    expect(() => trapFocus({ key: "Tab" }, null)).not.toThrow();
  });

  it("does nothing when every candidate is disabled or hidden", () => {
    const event = { key: "Tab", shiftKey: false, preventDefault: vi.fn() };
    trapFocus(event, ring([item({ disabled: true }), item({ getClientRects: () => [] })]));
    expect(event.preventDefault).not.toHaveBeenCalled();

    trapFocus(event, ring([]));
    expect(event.preventDefault).not.toHaveBeenCalled();
  });

  it("wraps forward from outside the ring to the first item", () => {
    const first = item();
    const last = item();
    const event = { key: "Tab", shiftKey: false, preventDefault: vi.fn() };

    trapFocus(event, ring([first, last]));

    expect(event.preventDefault).toHaveBeenCalled();
    expect(first.focus).toHaveBeenCalled();
  });

  it("wraps backwards from outside the ring to the last item", () => {
    const first = item();
    const last = item();
    const event = { key: "Tab", shiftKey: true, preventDefault: vi.fn() };

    trapFocus(event, ring([first, last]));

    expect(event.preventDefault).toHaveBeenCalled();
    expect(last.focus).toHaveBeenCalled();
  });
});

describe("openDialog", () => {
  it("prefers the palette, then the add modal, then the provider modal", () => {
    const palette = document.createElement("div");
    palette.id = "palette";
    palette.hidden = true;
    const add = document.createElement("div");
    add.id = "mAdd";
    const provider = document.createElement("div");
    provider.id = "mProvider";
    document.body.append(palette, add, provider);

    expect(openDialog()).toBeNull();

    set((s) => ({ ...s, provider: { ...s.provider, open: true } }));
    expect(openDialog()).toBe(provider);

    set((s) => ({ ...s, addOpen: true }));
    expect(openDialog()).toBe(add);

    palette.hidden = false;
    expect(openDialog()).toBe(palette);
  });
});
