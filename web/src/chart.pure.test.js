// Pure geometry/colour helpers lifted out of the canvas engine. These are the
// parts of the chart that can be reasoned about without a frame: the colour
// ramp, the edge-depth bucketing, the phyllotaxis seed, the solver's knobs and
// the label collision / leader-line maths.
import { describe, expect, it } from "vitest";
import {
  bendOf,
  depthBucket,
  fitsHard,
  hash01,
  layoutParams,
  leaderSegment,
  overlaps,
  phyllotaxisPoint,
  rgbTriple,
  rgba,
} from "./chart.js";

describe("rgbTriple", () => {
  it("expands a three-digit hex colour", () => {
    expect(rgbTriple("#abc")).toEqual([0xaa, 0xbb, 0xcc]);
  });

  it("reads six-digit hex colours", () => {
    expect(rgbTriple("#e2b569")).toEqual([0xe2, 0xb5, 0x69]);
  });

  it("reads rgb() and rgba() functional colours", () => {
    expect(rgbTriple("rgb(1, 2, 3)")).toEqual([1, 2, 3]);
    expect(rgbTriple("rgba(4 5 6 / 0.5)")).toEqual([4, 5, 6]);
  });

  it("falls back to neutral ink for anything it cannot parse", () => {
    expect(rgbTriple("")).toEqual([206, 214, 242]);
    expect(rgbTriple("var(--nope)")).toEqual([206, 214, 242]);
    expect(rgbTriple(undefined)).toEqual([206, 214, 242]);
  });
});

describe("rgba", () => {
  it("formats a triple and an alpha", () => {
    expect(rgba([1, 2, 3], 0.5)).toBe("rgba(1,2,3,0.5)");
  });
});

describe("bendOf", () => {
  it("is symmetric for an unordered pair", () => {
    expect(bendOf(3, 9)).toBe(bendOf(9, 3));
    expect(Math.abs(bendOf(3, 9))).toBe(1);
  });

  it("changes sign with the pair", () => {
    // Consecutive pairs always share a parity in the hash, so spread them out.
    const signs = new Set([bendOf(0, 2), bendOf(1, 3), bendOf(0, 5)]);
    expect(signs.size).toBe(2);
  });
});

describe("hash01", () => {
  it("is deterministic and inside [0, 1)", () => {
    expect(hash01(7, 3)).toBe(hash01(7, 3));
    for (let i = 0; i < 200; i++) {
      const v = hash01(i, 11);
      expect(v).toBeGreaterThanOrEqual(0);
      expect(v).toBeLessThan(1);
    }
  });

  it("separates the salt from the index", () => {
    expect(hash01(4, 1)).not.toBe(hash01(4, 2));
  });
});

describe("depthBucket", () => {
  it("puts hub links in the brightest bucket", () => {
    expect(depthBucket(20, 20, 20)).toBe(3);
  });

  it("puts a leaf-to-leaf link in the faintest bucket", () => {
    expect(depthBucket(0, 0, 20)).toBe(0);
  });

  it("walks down through the middle buckets", () => {
    const buckets = new Set([0, 2, 5, 10, 20].map((d) => depthBucket(d, 1, 40)));
    expect(buckets.size).toBeGreaterThan(2);
  });

  it("never divides by a zero degree max", () => {
    expect(Number.isFinite(depthBucket(0, 0, 0))).toBe(true);
  });
});

describe("phyllotaxisPoint", () => {
  it("seeds the first star near the centre", () => {
    const p = phyllotaxisPoint(0, 100, 400, 250, 150, 0.5);
    const d = Math.hypot(p.x - 400, p.y - 250);
    expect(d).toBeLessThan(40);
  });

  it("pushes later ranks further out", () => {
    const near = phyllotaxisPoint(0, 100, 400, 250, 150, 0.5);
    const far = phyllotaxisPoint(99, 100, 400, 250, 150, 0.5);
    expect(Math.hypot(far.x - 400, far.y - 250)).toBeGreaterThan(
      Math.hypot(near.x - 400, near.y - 250),
    );
  });

  it("stays deterministic", () => {
    expect(phyllotaxisPoint(9, 50, 10, 10, 30, 0.2)).toEqual(
      phyllotaxisPoint(9, 50, 10, 10, 30, 0.2),
    );
  });

  it("handles an empty graph without dividing by zero", () => {
    const p = phyllotaxisPoint(0, 0, 0, 0, 0, 0.5);
    expect(Number.isFinite(p.x)).toBe(true);
    expect(Number.isFinite(p.y)).toBe(true);
  });
});

describe("layoutParams", () => {
  it("cools the temperature as ticks accumulate", () => {
    const early = layoutParams(800, 500, 50, 0);
    const late = layoutParams(800, 500, 50, 43);
    expect(late.temp).toBeLessThan(early.temp);
    expect(late.temp).toBeGreaterThanOrEqual(0.35);
  });

  it("shrinks the repulsion radius for a big graph", () => {
    const small = layoutParams(800, 500, 50, 0);
    const big = layoutParams(800, 500, 900, 0);
    expect(big.big).toBe(true);
    expect(big.springScale).toBe(0.02);
    expect(big.passes).toBe(3);
    expect(small.big).toBe(false);
    expect(small.springScale).toBe(1);
    expect(small.passes).toBe(6);
  });

  it("uses two passes for the largest graphs", () => {
    expect(layoutParams(800, 500, 1500, 0).passes).toBe(2);
  });

  it("never produces a zero grid step", () => {
    expect(layoutParams(1, 1, 1, 0).k).toBeGreaterThanOrEqual(1);
  });
});

describe("overlaps", () => {
  it("detects overlapping and separate rectangles", () => {
    const a = { x: 0, y: 0, w: 10, h: 10 };
    expect(overlaps(a, { x: 5, y: 5, w: 10, h: 10 })).toBe(true);
    expect(overlaps(a, { x: 12, y: 12, w: 5, h: 5 })).toBe(false);
    expect(overlaps(a, { x: 11, y: 0, w: 5, h: 5 })).toBe(false);
  });
});

describe("fitsHard", () => {
  const w = 800;
  const h = 500;

  it("accepts a free label inside the canvas", () => {
    expect(fitsHard({ x: 100, y: 100, w: 80, h: 17 }, [], [], w, h)).toBe(true);
  });

  it("rejects a label that leaves the canvas", () => {
    expect(fitsHard({ x: 0, y: 100, w: 80, h: 17 }, [], [], w, h)).toBe(false);
    expect(fitsHard({ x: 790, y: 100, w: 80, h: 17 }, [], [], w, h)).toBe(false);
    expect(fitsHard({ x: 100, y: 495, w: 80, h: 17 }, [], [], w, h)).toBe(false);
  });

  it("rejects a label over a reserved HUD rect", () => {
    const blocked = [{ x: 90, y: 90, w: 120, h: 40 }];
    expect(fitsHard({ x: 100, y: 100, w: 80, h: 17 }, blocked, [], w, h)).toBe(false);
  });

  it("rejects a label over an already placed label", () => {
    const placed = [{ x: 100, y: 100, w: 90, h: 17 }];
    expect(fitsHard({ x: 120, y: 102, w: 90, h: 17 }, [], placed, w, h)).toBe(false);
  });
});

describe("leaderSegment", () => {
  it("returns null when the label already touches the star", () => {
    expect(leaderSegment(100, 100, 8, { x: 90, y: 92, w: 60, h: 17 })).toBeNull();
  });

  it("draws from the star's rim to the nearest label edge", () => {
    const segment = leaderSegment(100, 100, 3, { x: 200, y: 100, w: 60, h: 17 });
    expect(segment).not.toBeNull();
    expect(segment.x1).toBeGreaterThan(100);
    expect(segment.x1).toBeLessThan(segment.x2);
    expect(segment.y1).toBeCloseTo(100, 5);
  });

  it("works on every side of the star", () => {
    const box = { x: 0, y: 0, w: 50, h: 17 };
    for (const [nx, ny] of [
      [200, 8],
      [-100, 8],
      [25, 200],
      [25, -100],
    ]) {
      expect(leaderSegment(nx, ny, 2, box)).not.toBeNull();
    }
  });
});
