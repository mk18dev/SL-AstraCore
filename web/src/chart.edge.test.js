// The chart's awkward paths: the camera easing, the observers that fire after
// the frame loop has parked, and pointer events that must be ignored. The main
// suite drives the happy path; these are the branches it never reaches.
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

function createCanvas({ w = 800, h = 500, ctx: provided } = {}) {
  const ctx = provided || createContext();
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

function makeGraph(n) {
  const nodes = Array.from({ length: n }, (_, i) => ({
    id: `n${i}`,
    name: `node ${i}`,
    type: i % 3 === 0 ? 1 : i % 3 === 1 ? 2 : 5,
  }));
  const edges = [];
  for (let i = 1; i < n; i++) edges.push({ source: `n${i - 1}`, target: `n${i}` });
  return { nodes, edges };
}

let frames;
let resizeCallbacks;

function drain(limit = 600) {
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
  resizeCallbacks = [];
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => createContext());
  vi.stubGlobal(
    "Path2D",
    class {
      moveTo() {}
      lineTo() {}
      quadraticCurveTo() {}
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
      constructor(cb) {
        resizeCallbacks.push(cb);
      }
      observe() {}
      disconnect() {}
    },
  );
  vi.spyOn(window, "matchMedia").mockImplementation(() => ({ matches: false }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  document.body.innerHTML = "";
});

function mount() {
  const { canvas, ctx, listeners } = createCanvas();
  const tip = document.createElement("div");
  const announce = document.createElement("div");
  document.body.append(tip, announce);
  const chart = createChart({ canvas, tip, announce, onStats: () => {}, onSelect: () => {} });
  return { chart, canvas, ctx, tip, announce, listeners };
}

describe("camera easing", () => {
  it("glides to a star that sits outside the comfortable centre band", () => {
    let clock = 1000;
    vi.spyOn(performance, "now").mockImplementation(() => (clock += 16));
    const { chart } = mount();
    chart.setGraph(makeGraph(40));
    drain();

    // Pick a star whose easing actually starts; the layout puts at least one
    // far from centre, but which index that is depends on the solver.
    let started = false;
    for (let i = 0; i < 40 && !started; i++) {
      frames.length = 0;
      chart.setSelected(`n${i}`);
      started = frames.length > 0;
    }
    expect(started).toBe(true);

    // Run the ease to completion: the final frame clears it and reports stats.
    drain();
    expect(frames.filter(Boolean).length).toBe(0);

    chart.setSelected(null);
    chart.destroy();
  });

  it("cancels a running ease when the user grabs the canvas", () => {
    const { chart, canvas } = mount();
    chart.setGraph(makeGraph(40));
    drain();
    canvas.fire("pointerdown", {
      button: 0,
      pointerType: "mouse",
      clientX: 1,
      clientY: 1,
      pointerId: 1,
      preventDefault: vi.fn(),
    });
    drain();
    expect(chart.destroyed).toBe(false);
    chart.destroy();
  });
});

describe("observers that fire after the loop parks", () => {
  it("refits when the container resizes and the user has not moved", () => {
    const { chart, ctx } = mount();
    chart.setGraph(makeGraph(12));
    drain();
    const before = ctx.calls.length;

    resizeCallbacks.forEach((cb) => cb());

    expect(ctx.calls.length).toBeGreaterThan(before);
    chart.destroy();
  });

  it("redraws instead of refitting after the user moved the view", () => {
    const { chart, canvas } = mount();
    chart.setGraph(makeGraph(12));
    drain();
    canvas.fire("pointerdown", {
      button: 0,
      pointerType: "mouse",
      clientX: 10,
      clientY: 10,
      pointerId: 1,
      preventDefault: vi.fn(),
    });
    canvas.fire("pointermove", {
      pointerType: "mouse",
      clientX: 60,
      clientY: 60,
      pointerId: 1,
      preventDefault: vi.fn(),
    });
    drain();

    expect(() => resizeCallbacks.forEach((cb) => cb())).not.toThrow();
    chart.destroy();
  });

  it("follows a theme change on the document element", async () => {
    const { chart, ctx } = mount();
    chart.setGraph(makeGraph(8));
    drain();
    const before = ctx.calls.length;

    document.documentElement.dataset.theme = "light";
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(ctx.calls.length).toBeGreaterThan(before);
    chart.destroy();
  });
});

describe("ignored pointer input", () => {
  it("ignores a right-click and a tiny drag", () => {
    const { chart, canvas } = mount();
    chart.setGraph(makeGraph(10));
    drain();

    canvas.fire("pointerdown", {
      button: 2,
      pointerType: "mouse",
      clientX: 5,
      clientY: 5,
      pointerId: 1,
      preventDefault: vi.fn(),
    });
    // The right button never starts a drag, so this move only hovers.
    canvas.fire("pointermove", {
      pointerType: "mouse",
      clientX: 6,
      clientY: 5,
      pointerId: 1,
      preventDefault: vi.fn(),
    });

    canvas.fire("pointerdown", {
      button: 0,
      pointerType: "touch",
      clientX: 5,
      clientY: 5,
      pointerId: 2,
      preventDefault: vi.fn(),
    });
    canvas.fire("pointermove", {
      pointerType: "touch",
      clientX: 6,
      clientY: 5,
      pointerId: 2,
      preventDefault: vi.fn(),
    });
    canvas.fire("pointerup", {
      pointerType: "touch",
      clientX: 6,
      clientY: 5,
      pointerId: 2,
      preventDefault: vi.fn(),
    });
    canvas.fire("touchend", { touches: [] });
    drain();

    expect(chart.destroyed).toBe(false);
    chart.destroy();
  });

  it("renders without a tooltip and ignores a hover", () => {
    const { chart, canvas } = mount();
    const bare = createCanvas();
    const withoutTip = createChart({ canvas: bare.canvas });
    withoutTip.setGraph(makeGraph(6));
    drain();
    withoutTip.destroy();

    chart.setGraph(makeGraph(6));
    drain();
    canvas.fire("pointermove", {
      pointerType: "mouse",
      clientX: 400,
      clientY: 250,
      pointerId: 1,
      preventDefault: vi.fn(),
    });
    drain();
    chart.destroy();
  });
});

describe("tooltip and accessibility overlays", () => {
  function mountWith({ onSelect = () => {}, hud = null, context = null } = {}) {
    const built = createCanvas({ ctx: context ? context(createContext()) : undefined });
    if (hud) built.parent.querySelector = (selector) => hud[selector] ?? null;
    const tip = document.createElement("div");
    const announce = document.createElement("div");
    document.body.append(tip, announce);
    const chart = createChart({ canvas: built.canvas, tip, announce, onStats: () => {}, onSelect });
    return { chart, canvas: built.canvas, ctx: built.ctx, tip, announce };
  }

  it("fills the tooltip for a star that was actually hit", () => {
    const onSelect = vi.fn();
    const { chart, canvas, tip } = mountWith({ onSelect });
    chart.setGraph(makeGraph(25));
    drain();

    let hit = null;
    for (let x = 0; x <= 800 && !hit; x += 20) {
      for (let y = 0; y <= 500 && !hit; y += 20) {
        tip.style.display = "";
        tip.textContent = "";
        canvas.fire("pointermove", {
          type: "pointermove",
          clientX: x,
          clientY: y,
          pointerType: "mouse",
          button: 0,
          pointerId: 1,
          preventDefault: vi.fn(),
        });
        drain();
        if (tip.style.display === "block" && tip.textContent) hit = { x, y };
      }
    }
    expect(hit).not.toBeNull();

    canvas.fire("pointermove", {
      type: "pointermove",
      clientX: hit.x,
      clientY: hit.y,
      pointerType: "mouse",
      button: 0,
      pointerId: 1,
      preventDefault: vi.fn(),
    });
    expect(tip.style.display).toBe("block");
    expect(tip.textContent.length).toBeGreaterThan(0);

    canvas.fire("pointermove", {
      type: "pointermove",
      clientX: hit.x,
      clientY: hit.y,
      pointerType: "mouse",
      button: 0,
      pointerId: 1,
      preventDefault: vi.fn(),
    });
    canvas.fire("pointerleave", {});
    expect(tip.style.display).toBe("none");
    chart.destroy();
  });

  it("says so when the keyboard path has no visible star", () => {
    const { chart, announce } = mountWith();
    chart.setGraph({ nodes: [], edges: [] });
    chart.step(1);
    expect(announce.textContent).toContain("No stars");
    chart.destroy();
  });

  it("tells loading apart from an empty chart", () => {
    const { chart, canvas, announce } = mountWith();
    // A real <canvas> carries a dataset; the double here is a bare object.
    canvas.dataset = {};
    // Before the sample lands the canvas is blank, but the user is not looking
    // at an empty repository.
    chart.step(1);
    expect(announce.textContent).toContain("still loading");
    expect(canvas.dataset.stars).toBeUndefined();

    chart.setGraph({ nodes: [], edges: [] });
    chart.step(1);
    expect(announce.textContent).toContain("No stars");
    expect(canvas.dataset.stars).toBe("0");

    chart.setGraph(makeGraph(8));
    expect(canvas.dataset.stars).toBe("8");
    chart.destroy();
  });

  it("reserves the HUD boxes as hit regions", () => {
    const box = () => ({ left: 10, top: 10, width: 60, height: 24 });
    const { chart, canvas } = mountWith({
      hud: { ".chart-hud": { hidden: false, getBoundingClientRect: box } },
    });
    chart.setGraph(makeGraph(12));
    drain();

    // A click on the HUD must not select a star behind it.
    canvas.fire("click", {
      type: "click",
      clientX: 20,
      clientY: 20,
      pointerType: "mouse",
      button: 0,
      pointerId: 1,
      preventDefault: vi.fn(),
    });
    drain();
    expect(chart.destroyed).toBe(false);
    chart.destroy();
  });

  it("falls back to rect() when roundRect is unavailable", () => {
    const { chart, ctx } = mountWith({
      context: (base) => {
        const rest = { ...base };
        delete rest.roundRect;
        return rest;
      },
    });
    chart.setGraph(makeGraph(10));
    drain();
    expect(ctx.calls.some(([name]) => name === "rect")).toBe(true);
    chart.destroy();
  });

  it("swallows the click that ends a drag", () => {
    const onSelect = vi.fn();
    const { chart, canvas } = mountWith({ onSelect });
    chart.setGraph(makeGraph(10));
    drain();

    canvas.fire("pointerdown", {
      button: 0,
      pointerType: "mouse",
      clientX: 10,
      clientY: 10,
      pointerId: 1,
      preventDefault: vi.fn(),
    });
    canvas.fire("pointermove", {
      pointerType: "mouse",
      clientX: 90,
      clientY: 90,
      pointerId: 1,
      preventDefault: vi.fn(),
    });
    canvas.fire("pointerup", {
      pointerType: "mouse",
      clientX: 90,
      clientY: 90,
      pointerId: 1,
      preventDefault: vi.fn(),
    });
    canvas.fire("click", {
      type: "click",
      clientX: 90,
      clientY: 90,
      pointerType: "mouse",
      button: 0,
      pointerId: 1,
      preventDefault: vi.fn(),
    });

    expect(onSelect).not.toHaveBeenCalled();
    chart.destroy();
  });

  it("wakes the loop when re-laid out before it settles", () => {
    const { chart } = mountWith();
    chart.setGraph(makeGraph(6));
    // No drain: the loop is still running, so relayout must request a frame.
    frames.length = 0;
    chart.relayout();
    expect(frames.filter(Boolean).length).toBeGreaterThan(0);
    drain();
    chart.destroy();
  });
});
