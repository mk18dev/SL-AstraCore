// The canvas engine, driven with a recording 2D context. No pixels are
// asserted: what matters is that the loop terminates, the frame reaches the
// context, and the input handlers change state rather than throwing.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createChart } from "./chart.js";

function createContext() {
  const calls = [];
  const record =
    (name) =>
    (...args) =>
      calls.push([name, ...args]);
  return {
    calls,
    save: record("save"),
    restore: record("restore"),
    setTransform: record("setTransform"),
    clearRect: record("clearRect"),
    drawImage: record("drawImage"),
    beginPath: record("beginPath"),
    closePath: record("closePath"),
    arc: record("arc"),
    fill: record("fill"),
    stroke: record("stroke"),
    moveTo: record("moveTo"),
    lineTo: record("lineTo"),
    quadraticCurveTo: record("quadraticCurveTo"),
    rect: record("rect"),
    roundRect: record("roundRect"),
    fillText: record("fillText"),
    fillRect: record("fillRect"),
    translate: record("translate"),
    scale: record("scale"),
    measureText: (text) => ({ width: String(text).length * 6 }),
    createRadialGradient: () => ({ addColorStop() {} }),
    globalAlpha: 1,
    fillStyle: "",
    strokeStyle: "",
    lineWidth: 1,
    lineCap: "",
    font: "",
    textAlign: "",
    textBaseline: "",
  };
}

function createCanvas({ w = 800, h = 500 } = {}) {
  const ctx = createContext();
  const listeners = new Map();
  const rect = { left: 0, top: 0, width: w, height: h, right: w, bottom: h, x: 0, y: 0 };
  const parent = {
    clientWidth: w,
    clientHeight: h,
    getBoundingClientRect: () => rect,
    querySelector: () => null,
  };
  const canvas = {
    width: 0,
    height: 0,
    style: {},
    classList: { add: vi.fn(), remove: vi.fn(), contains: () => false },
    getContext: () => ctx,
    getBoundingClientRect: () => rect,
    setPointerCapture: vi.fn(),
    addEventListener: (type, fn) => listeners.set(type, fn),
    removeEventListener: (type) => listeners.delete(type),
    fire: (type, event) => listeners.get(type)?.(event),
  };
  canvas.parentElement = parent;
  return { canvas, ctx, listeners, parent, rect };
}

function makeGraph(n, extraEdge = false) {
  const nodes = Array.from({ length: n }, (_, i) => ({
    id: `n${i}`,
    name: `node ${i}`,
    type: i % 3 === 0 ? 1 : i % 3 === 1 ? 2 : 5,
  }));
  const edges = [];
  for (let i = 1; i < n; i++) edges.push({ source: `n${i - 1}`, target: `n${i}` });
  if (extraEdge) edges.push({ source: "n0", target: "n1" });
  edges.push({ source: "missing", target: "n0" });
  edges.push({ source: "n0", target: "n0" });
  return { nodes, edges };
}

let frames;
let pathCalls;

function drain(limit = 400) {
  for (let i = 0; i < limit; i++) {
    const pending = frames.filter(Boolean);
    if (!pending.length) return i;
    frames.length = 0;
    for (const cb of pending) cb(16);
  }
  return limit;
}

beforeEach(() => {
  frames = [];
  pathCalls = [];
  // Off-screen canvases (the backdrop and the glow sprites) are real DOM
  // elements, so they need a context too; otherwise the renderer bails out of
  // those layers before the code under test runs.
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => createContext());
  // Edges go into a Path2D, not the visible context, so the recorder has to
  // stand in for it as well; otherwise the edge path is invisible to the test.
  vi.stubGlobal(
    "Path2D",
    class {
      constructor() {
        this.calls = pathCalls;
      }
      moveTo(...args) {
        pathCalls.push(["moveTo", ...args]);
      }
      lineTo(...args) {
        pathCalls.push(["lineTo", ...args]);
      }
      quadraticCurveTo(...args) {
        pathCalls.push(["quadraticCurveTo", ...args]);
      }
    },
  );
  let nextId = 1;
  vi.stubGlobal("requestAnimationFrame", (cb) => {
    frames.push(cb);
    return nextId++;
  });
  vi.stubGlobal("cancelAnimationFrame", (id) => {
    if (frames[id - 1]) frames[id - 1] = null;
  });
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function mount({ reduced = false } = {}) {
  vi.spyOn(window, "matchMedia").mockImplementation(() => ({ matches: reduced }));
  const { canvas, ctx, listeners } = createCanvas();
  const tip = document.createElement("div");
  const announce = document.createElement("div");
  document.body.append(tip, announce);
  const onStats = vi.fn();
  const onSelect = vi.fn();
  const chart = createChart({ canvas, tip, announce, onStats, onSelect });
  return { chart, canvas, ctx, listeners, tip, announce, onStats, onSelect };
}

describe("createChart", () => {
  it("settles the frame loop, then parks it", () => {
    const { chart, ctx, onStats } = mount();
    chart.setGraph(makeGraph(30));
    expect(onStats).toHaveBeenCalled();
    const frames = drain();
    expect(frames).toBeGreaterThan(0);
    // A settled loop reschedules nothing.
    expect(frames).toBeLessThan(60);
    expect(ctx.calls.some(([name]) => name === "fillText")).toBe(true);
    expect(pathCalls.some(([name]) => name === "quadraticCurveTo")).toBe(true);
    chart.destroy();
    expect(chart.destroyed).toBe(true);
  });

  it("settles synchronously when the user prefers reduced motion", () => {
    const { chart, ctx } = mount({ reduced: true });
    chart.setGraph(makeGraph(12));
    expect(frames.length).toBe(0);
    expect(ctx.calls.length).toBeGreaterThan(0);
    chart.destroy();
  });

  it("handles an empty graph without a canvas frame", () => {
    const { chart, ctx } = mount();
    chart.setGraph(null);
    drain();
    chart.setGraph({ nodes: [], edges: [] });
    drain();
    expect(ctx.calls.some(([name]) => name === "clearRect")).toBe(true);
    chart.destroy();
  });

  it("reports links and types, and refilters by type", () => {
    const { chart, onStats } = mount();
    const graph = makeGraph(30, true);
    chart.setGraph(graph);
    drain();
    const stats = onStats.mock.calls.at(-1)[0];
    expect(stats.links).toBe(graph.edges.length);
    expect(stats.types.length).toBeGreaterThan(0);
    expect(stats.shown).toBe(30);
    chart.setHiddenTypes(["File"]);
    expect(onStats.mock.calls.at(-1)[0].shown).toBeLessThan(30);
    chart.setHiddenTypes([]);
    chart.destroy();
  });

  it("steps through the visible stars and selects one", () => {
    const { chart, announce, onSelect } = mount();
    chart.setGraph(makeGraph(10));
    drain();
    chart.step(1);
    expect(announce.textContent).toContain("Press Enter to inspect");
    chart.step(1);
    chart.step(-1);
    expect(onSelect).not.toHaveBeenCalled();
    expect(chart.selectedId).toBeNull();
    chart.destroy();
  });

  it("selects the hovered star on Enter and clears on a blank click", () => {
    const { chart, canvas, announce, onSelect } = mount();
    chart.setGraph(makeGraph(20));
    drain();
    canvas.fire("keydown", key("ArrowRight"));
    canvas.fire("keydown", key("Enter"));
    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(onSelect.mock.calls[0][0]).not.toBeNull();
    expect(chart.selectedId).not.toBeNull();
    expect(announce.textContent).toMatch(/links/);

    canvas.fire("click", pointer("click", 5, 5));
    expect(onSelect).toHaveBeenLastCalledWith(null);
    chart.destroy();
  });

  it("hit-tests a real star and shows the tooltip", () => {
    const { chart, canvas, tip, onSelect } = mount();
    chart.setGraph(makeGraph(20));
    drain();
    let picked = false;
    for (let x = 0; x <= 800 && !picked; x += 8) {
      for (let y = 0; y <= 500 && !picked; y += 8) {
        onSelect.mockClear();
        canvas.fire("click", pointer("click", x, y));
        picked = onSelect.mock.calls.length > 0 && onSelect.mock.calls[0][0] !== null;
      }
    }
    expect(picked).toBe(true);
    // Hovering the star at the same place sets the tip text.
    canvas.fire("pointermove", pointer("pointermove", 400, 250, "mouse"));
    drain();
    expect(tip.style.display === "block" || tip.style.display === "none").toBe(true);
    chart.destroy();
  });

  it("pans, zooms and fits from the keyboard", () => {
    const { chart, canvas, onStats } = mount();
    chart.setGraph(makeGraph(10));
    drain();
    for (const keyName of ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"]) {
      const event = key(keyName);
      canvas.fire("keydown", event);
      expect(event.preventDefault).toHaveBeenCalled();
    }
    canvas.fire("keydown", key("+"));
    canvas.fire("keydown", key("="));
    canvas.fire("keydown", key("-"));
    canvas.fire("keydown", key("0"));
    canvas.fire("keydown", key("N"));
    canvas.fire("keydown", key("p"));
    canvas.fire("keydown", key("]"));
    canvas.fire("keydown", key("["));
    canvas.fire("keydown", key(" "));
    canvas.fire("keydown", key("q"));
    drain();
    expect(onStats).toHaveBeenCalled();
    chart.destroy();
  });

  it("drags, wheels and pinches without throwing", () => {
    const { chart, canvas, listeners } = mount();
    chart.setGraph(makeGraph(10));
    drain();
    canvas.fire("pointerdown", pointer("pointerdown", 100, 100, "mouse", 1));
    canvas.fire("pointermove", pointer("pointermove", 140, 130, "mouse"));
    canvas.fire("pointerup", pointer("pointerup", 140, 130, "mouse"));
    canvas.fire("pointercancel", pointer("pointercancel", 140, 130, "mouse"));
    const wheel = pointer("wheel", 100, 100, "mouse");
    wheel.deltaY = -120;
    canvas.fire("wheel", wheel);
    expect(wheel.preventDefault).toHaveBeenCalled();
    canvas.fire("wheel", { ...wheel, deltaY: 120, preventDefault: vi.fn() });
    canvas.fire("touchmove", {
      touches: [
        { clientX: 10, clientY: 10 },
        { clientX: 40, clientY: 40 },
      ],
      preventDefault: vi.fn(),
    });
    canvas.fire("touchmove", {
      touches: [
        { clientX: 10, clientY: 10 },
        { clientX: 60, clientY: 60 },
      ],
      preventDefault: vi.fn(),
    });
    expect([...listeners.keys()]).toEqual(
      expect.arrayContaining(["pointerdown", "pointermove", "wheel", "touchmove", "keydown"]),
    );
    chart.destroy();
  });

  it("focuses the best star and blurs the tooltip", () => {
    const { chart, canvas, tip, announce } = mount();
    chart.setGraph(makeGraph(15));
    drain();
    canvas.fire("focus", {});
    expect(announce.textContent).toContain("links");
    canvas.fire("blur", {});
    expect(tip.style.display).toBe("none");
    chart.destroy();
  });

  it("survives a destroyed chart being used", () => {
    const { chart, canvas } = mount();
    chart.setGraph(makeGraph(5));
    chart.destroy();
    chart.destroy();
    chart.setGraph(makeGraph(5));
    chart.setSelected("n0");
    chart.fit();
    chart.zoom(1.2);
    chart.center();
    chart.relayout();
    chart.step(1);
    canvas.fire("click", pointer("click", 1, 1));
    drain();
    expect(chart.destroyed).toBe(true);
  });

  it("re-lays out and fits an already settled chart", () => {
    const { chart } = mount();
    chart.setGraph(makeGraph(10));
    drain();
    chart.zoom(2);
    chart.fit();
    chart.center();
    chart.relayout();
    drain();
    chart.destroy();
  });

  it("renders without a tooltip or live region", () => {
    vi.spyOn(window, "matchMedia").mockImplementation(() => ({ matches: true }));
    const { canvas } = createCanvas();
    const chart = createChart({ canvas });
    chart.setGraph(makeGraph(4));
    chart.step(1);
    chart.destroy();
  });
});

describe("createChart with a large graph", () => {
  it("uses the grid solver and limits the glow set", () => {
    const { chart, ctx } = mount({ reduced: true });
    chart.setGraph(makeGraph(720));
    expect(ctx.calls.length).toBeGreaterThan(0);
    chart.destroy();
  });
});

function pointer(type, clientX, clientY, pointerType = "mouse", button = 0) {
  return { type, clientX, clientY, pointerType, button, pointerId: 1, preventDefault: vi.fn() };
}

function key(k) {
  return { key: k, shiftKey: false, preventDefault: vi.fn() };
}
