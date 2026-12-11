// Chart geometry: the maths the renderer and the solver share, with no canvas
// and no instance state. Everything here is a pure function of its arguments,
// which is what makes the chart's hardest parts cheap to test.

export const TAU = Math.PI * 2;
export const LABEL_HEIGHT = 17;
export const SETTLE_TICKS = 44;

/** Symmetric bend for an unordered node pair, so an edge looks the same from either end. */
export function bendOf(a, b) {
  const lo = a < b ? a : b;
  const hi = a < b ? b : a;
  return ((lo * 31 + hi * 17) & 1) === 1 ? 1 : -1;
}

/** Deterministic 0..1 noise; keeps the layout reproducible without storing seeds. */
export function hash01(i, salt) {
  let x = (i + 1) * 2654435761 + salt * 40503;
  x ^= x >>> 13;
  x = Math.imul(x, 1274126177);
  x ^= x >>> 16;
  return ((x >>> 0) % 1000) / 1000;
}

/**
 * Which of the four edge buckets a link belongs to. Hub links get the brighter,
 * thicker bucket; leaf-to-leaf links read as haze.
 */
export function depthBucket(degreeA, degreeB, degreeMax) {
  const span = 2 * Math.max(1, degreeMax);
  const weight = Math.sqrt((degreeA + degreeB) / span);
  return weight > 0.62 ? 3 : weight > 0.34 ? 2 : weight > 0.14 ? 1 : 0;
}

/**
 * The golden-angle (phyllotaxis) seed for rank `rank` of `total` stars: a disc
 * that is evenly filled rather than a ring, with a deterministic wobble so the
 * seeded layout never reads as a perfect circle.
 */
export function phyllotaxisPoint(rank, total, cx, cy, maxR, wobble) {
  const angle = rank * 2.399963229728653;
  const radius = Math.sqrt((rank + 0.5) / Math.max(1, total)) * maxR * (0.86 + 0.28 * wobble);
  return { x: cx + Math.cos(angle) * radius, y: cy + Math.sin(angle) * radius };
}

/**
 * The force-directed solver's knobs for one tick. Repulsion weakens as the
 * graph grows and stops at a fixed radius; the temperature cools to zero over
 * SETTLE_TICKS so the loop can park itself.
 */
export function layoutParams(w, h, total, tickN) {
  const k = Math.max(1, Math.sqrt((w * h) / Math.max(1, total)) * 1.06);
  const k2 = k * k * 0.4;
  const temp = Math.max(0.35, Math.min(w, h) * 0.055 * (1 - tickN / SETTLE_TICKS));
  const cut = k * 2.8;
  const big = total > 700;
  const passes = total > 1400 ? 2 : big ? 3 : 6;
  const springScale = big ? 0.02 : 1;
  return { k, k2, temp, cut, big, passes, springScale };
}

/** Axis-aligned overlap test for label rectangles. */
export function overlaps(a, b) {
  return !(a.x + a.w < b.x || a.x > b.x + b.w || a.y + a.h < b.y || a.y > b.y + b.h);
}

/** A label rectangle must stay inside the canvas and clear every blocked rect. */
export function fitsHard(rect, blocked, placed, w, h) {
  if (rect.x < 3 || rect.y < 3 || rect.x + rect.w > w - 3 || rect.y + rect.h > h - 3) {
    return false;
  }
  for (const b of blocked) if (overlaps(rect, b)) return false;
  for (const p of placed) if (overlaps(rect, p)) return false;
  return true;
}

/**
 * The leader line from a star's rim to the nearest edge of its label box.
 * Returns null when the label already touches the star.
 */
export function leaderSegment(nx, ny, r, rect) {
  const nearX = Math.max(rect.x, Math.min(nx, rect.x + rect.w));
  const nearY = Math.max(rect.y, Math.min(ny, rect.y + rect.h));
  const ddx = nearX - nx;
  const ddy = nearY - ny;
  const dist = Math.sqrt(ddx * ddx + ddy * ddy);
  if (dist <= r + 3.5) return null;
  const ux = ddx / dist;
  const uy = ddy / dist;
  return {
    x1: nx + ux * (r + 2),
    y1: ny + uy * (r + 2),
    x2: nearX - ux * 1.5,
    y2: nearY - uy * 1.5,
  };
}
