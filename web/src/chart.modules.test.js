// The modules the chart engine delegates to: the camera maths, the hover card,
// the type filter and the colour ramp. They are small and mostly pure, so they
// get their own contract instead of riding on the engine's canvas suite.
import { describe, expect, it } from "vitest";
import { createTypeLegend } from "./chart/legend.js";
import { rgbTriple, rgba } from "./chart/palette.js";
import { MAX_SCALE, MIN_SCALE, clampScale, fitTransform, zoomAbout } from "./chart/scale.js";
import { createTooltip } from "./chart/tooltip.js";

describe("tooltip card", () => {
  const box = { left: 0, top: 0, width: 400, height: 300 };

  it("builds its two parts once and rewrites them in place", () => {
    const tip = document.createElement("div");
    const card = createTooltip(tip);
    card.show({ name: "astra", meta: "core · 3 links", clientX: 10, clientY: 10, box });
    const [name, meta] = tip.children;
    expect(tip.children).toHaveLength(2);
    expect(name.tagName).toBe("B");
    expect(name.textContent).toBe("astra");
    expect(meta.tagName).toBe("SPAN");
    expect(meta.textContent).toBe("core · 3 links");
    expect(tip.style.display).toBe("block");

    card.show({ name: "hub", meta: "edge · 9 links", clientX: 500, clientY: 90, box });
    expect(tip.children[0]).toBe(name);
    expect(name.textContent).toBe("hub");
    expect(meta.textContent).toBe("edge · 9 links");
  });

  it("clamps its anchor inside the chart box", () => {
    const tip = document.createElement("div");
    const card = createTooltip(tip);
    card.show({ name: "a", meta: "b", clientX: 5, clientY: 2, box });
    expect(tip.style.left).toBe("70px");
    expect(tip.style.top).toBe("34px");
    card.show({ name: "a", meta: "b", clientX: 999, clientY: 280, box });
    expect(tip.style.left).toBe("330px");
    expect(tip.style.top).toBe("280px");
  });

  it("hides, and does nothing at all without a container", () => {
    const tip = document.createElement("div");
    createTooltip(tip).hide();
    expect(tip.style.display).toBe("none");

    const orphan = createTooltip(null);
    expect(() => orphan.show({ name: "a", meta: "b", clientX: 1, clientY: 1, box })).not.toThrow();
    expect(() => orphan.hide()).not.toThrow();
  });
});

describe("type legend", () => {
  const nodes = [{ type: "core" }, { type: "edge" }, { type: "core" }];

  it("filters by name and counts what survives", () => {
    const legend = createTypeLegend({ typeName: (t) => String(t) });
    const vis = new Uint8Array(nodes.length);
    expect(legend.visible(nodes, vis)).toBe(3);
    expect(legend.names(nodes, vis)).toEqual(["core", "edge"]);

    legend.apply(["core"]);
    expect(legend.visible(nodes, vis)).toBe(1);
    expect([...vis]).toEqual([0, 1, 0]);
    expect(legend.names(nodes, vis)).toEqual(["edge"]);

    legend.clear();
    expect(legend.hidden.size).toBe(0);
    expect(legend.visible(nodes, vis)).toBe(3);
  });
});

describe("camera maths", () => {
  const vis = new Uint8Array([1, 1, 0]);
  const px = new Float32Array([10, 210, 0]);
  const py = new Float32Array([10, 210, 0]);

  it("frames the visible stars and ignores the hidden ones", () => {
    const fit = fitTransform({ w: 400, h: 400, n: 3, vis, px, py });
    // The two visible corners are centred: their midpoint lands on w/2, h/2.
    const midX = ((px[0] + px[1]) / 2) * fit.sc + fit.vx;
    const midY = ((py[0] + py[1]) / 2) * fit.sc + fit.vy;
    expect(midX).toBeCloseTo(200, 6);
    expect(midY).toBeCloseTo(200, 6);
    expect(fit.sc).toBeGreaterThan(0.28);
    expect(fit.sc).toBeLessThan(3);
  });

  it("returns null when there is nothing to frame", () => {
    expect(fitTransform({ w: 0, h: 0, n: 0, vis, px, py })).toBeNull();
    expect(fitTransform({ w: 400, h: 400, n: 3, vis: new Uint8Array(3), px, py })).toBeNull();
  });

  it("keeps the point under the cursor fixed while zooming", () => {
    const start = { sc: 1, vx: 20, vy: -10 };
    const next = zoomAbout(start, 1.5, 120, 80);
    expect(next.sc).toBeCloseTo(1.5, 6);
    expect((120 - next.vx) / next.sc).toBeCloseTo(120 - start.vx, 6);
    expect((80 - next.vy) / next.sc).toBeCloseTo(80 - start.vy, 6);
  });

  it("refuses to zoom past either end of the range", () => {
    expect(clampScale(0)).toBe(MIN_SCALE);
    expect(clampScale(99)).toBe(MAX_SCALE);
    expect(zoomAbout({ sc: MAX_SCALE, vx: 0, vy: 0 }, 2, 10, 10)).toBeNull();
    expect(zoomAbout({ sc: MIN_SCALE, vx: 0, vy: 0 }, 0.5, 10, 10)).toBeNull();
  });
});

describe("palette", () => {
  it("round-trips a triple back into rgba()", () => {
    expect(rgba([1, 2, 3], 0.5)).toBe("rgba(1,2,3,0.5)");
  });

  it("falls back to neutral ink for a broken hex", () => {
    expect(rgbTriple("#gggggg")).toEqual([206, 214, 242]);
    expect(rgbTriple("rgb(no, 1, 2)")).toEqual([206, 214, 242]);
  });
});
