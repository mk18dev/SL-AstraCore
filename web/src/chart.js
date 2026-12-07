// The star chart: a canvas renderer with its own physics, camera and keyboard
// path. React owns the surrounding panel; this module owns the pixels.
//
// Everything expensive is precomputed once per graph: adjacency in CSR form,
// degree, radii, edge paths and the backdrop. The frame loop only touches
// typed arrays and cached sprites, so a 2-3k node chart stays interactive.

import { typeColor, typeName, fmt } from "./format.js";

const TAU = Math.PI * 2;
const LABEL_FONT = '500 11px ui-monospace, "Cascadia Mono", Consolas, monospace';
const LABEL_HEIGHT = 17;
const LABEL_MAX_CHARS = 24;
const SETTLE_TICKS = 44;
const RADIUS_MIN = 1.9;
const RADIUS_MAX = 7.6;
const DPR_CAP = 2;
// Edge alpha and width per depth bucket: leaf-to-leaf links read as haze,
// hub links as a slightly brighter filament.
const EDGE_ALPHA = [0.085, 0.135, 0.2, 0.3];
const EDGE_WIDTH = [0.55, 0.75, 0.95, 1.25];
const GOLD = "#e2b569";

/**
 * Reads `#rgb`, `#rrggbb` or `rgb()/rgba()` into an [r, g, b] tuple. Anything
 * else falls back to a neutral ink so a broken custom property cannot blank the
 * chart.
 */
export function rgbTriple(value) {
  const text = String(value || "").trim();
  if (text.charAt(0) === "#") {
    const hex = text.slice(1);
    const full =
      hex.length === 3
        ? hex
            .split("")
            .map((ch) => ch + ch)
            .join("")
        : hex;
    if (full.length >= 6) {
      const int = parseInt(full, 16);
      if (Number.isFinite(int)) return [(int >> 16) & 255, (int >> 8) & 255, int & 255];
    }
  }
  const match = text.match(/rgba?\(([^)]+)\)/i);
  if (match) {
    const parts = match[1]
      .split(/[\s,/]+/)
      .filter(Boolean)
      .map(Number);
    if (parts.length >= 3 && parts.slice(0, 3).every((x) => Number.isFinite(x))) {
      return [parts[0], parts[1], parts[2]];
    }
  }
  return [206, 214, 242];
}

export const rgba = (rgb, alpha) => `rgba(${rgb[0]},${rgb[1]},${rgb[2]},${alpha})`;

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

export function createChart({ canvas, tip, announce, onStats, onSelect }) {
  const c = canvas.getContext("2d");
  const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ── Graph, kept as parallel typed arrays ────────────────────────────────
  let nodes = [];
  let edges = [];
  let n = 0;
  /** @type {Map<string, number>} */
  let indexOf = new Map();
  let eSrc = new Int32Array(0);
  let eTgt = new Int32Array(0);
  let degree = new Int32Array(0);
  let degreeMax = 1;
  let adjOff = new Int32Array(1);
  let adjList = new Int32Array(0);
  let ranked = new Int32Array(0);
  let glowRank = new Int32Array(0);
  let glowLimit = 0;
  let px = new Float32Array(0);
  let py = new Float32Array(0);
  let rad = new Float32Array(0);
  let tdeg = new Float32Array(0);
  let vis = new Uint8Array(0);
  let near = new Uint8Array(0);
  let colHex = [];
  let labelText = [];
  let labelW = new Float32Array(0);
  let shownCount = 0;
  let typeList = [];
  let dx = new Float32Array(0);
  let dy = new Float32Array(0);
  let sx = new Float32Array(0);
  let sy = new Float32Array(0);
  let cellHead = new Int32Array(0);
  let cellNext = new Int32Array(0);
  let edgeStrength = new Float32Array(0);

  // ── View state ──────────────────────────────────────────────────────────
  let selId = null;
  let hoverId = null;
  let selIdx = -1;
  let hoverIdx = -1;
  let sc = 1;
  let vx = 0;
  let vy = 0;
  let dragging = false;
  let dragMoved = false;
  let mx0 = 0;
  let my0 = 0;
  let pinchDist = 0;
  let animId = 0;
  let hoverRaf = 0;
  let easeRaf = 0;
  let ease = null;
  let settled = false;
  let tickN = 0;
  let userMoved = false;
  let destroyed = false;
  let edgeDirty = true;
  let lastStatsKey = "";
  const hidden = new Set();

  // ── Theme palette, sprites and cached pixels ────────────────────────────
  let pal = null;
  let themeStamp = 0;
  let backdrop = null;
  let backdropKey = "";
  /** @type {Map<string, HTMLCanvasElement>} */
  const glowSprites = new Map();
  /** @type {Path2D[]} */
  let edgeBuckets = [];
  const ctl = { cx: 0, cy: 0 };

  const width = () => canvas.parentElement?.clientWidth || 800;
  const height = () => canvas.parentElement?.clientHeight || 500;
  const dpr = () => Math.min(DPR_CAP, window.devicePixelRatio || 1);
  const nodeRadius = (i) => (rad[i] < 0 ? 0 : Math.min(11, Math.max(1.1, rad[i] * sc)));

  // ── Palette ─────────────────────────────────────────────────────────────
  function readPalette() {
    const cs = getComputedStyle(document.documentElement);
    const pick = (name, fallback) => cs.getPropertyValue(name) || fallback;
    pal = {
      bg: rgbTriple(pick("--chart-bg", "#05070f")),
      line: rgbTriple(pick("--chart-line", "#252d55")),
      mute: rgbTriple(pick("--chart-mute", "#8b93ba")),
      dim: rgbTriple(pick("--chart-dim", "#b6bddf")),
      ink: rgbTriple(pick("--chart-ink", "#eef1fb")),
      strong: rgbTriple(pick("--chart-strong", "#d8def5")),
      edge: rgbTriple(pick("--chart-edge", "#4a445f")),
      gold: rgbTriple(pick("--chart-gold", GOLD)),
      cyan: rgbTriple(pick("--cyan", "#6ad6ee")),
      violet: rgbTriple(pick("--violet", "#a68bff")),
    };
    themeStamp++;
    backdropKey = "";
  }

  /** A cached soft-glow sprite per star colour; alpha never needs shadowBlur. */
  function glowSprite(hex) {
    const cached = glowSprites.get(hex);
    if (cached) return cached;
    const size = 64;
    const sprite = document.createElement("canvas");
    sprite.width = size;
    sprite.height = size;
    const g = sprite.getContext("2d");
    if (g) {
      const rgb = rgbTriple(hex);
      const grad = g.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
      grad.addColorStop(0, rgba(rgb, 0.55));
      grad.addColorStop(0.32, rgba(rgb, 0.22));
      grad.addColorStop(1, rgba(rgb, 0));
      g.fillStyle = grad;
      g.fillRect(0, 0, size, size);
    }
    glowSprites.set(hex, sprite);
    return sprite;
  }

  // ── Derived graph data ──────────────────────────────────────────────────
  function prepareGraph() {
    n = nodes.length;
    indexOf = new Map();
    for (let i = 0; i < n; i++) indexOf.set(String(nodes[i].id), i);

    const src = [];
    const tgt = [];
    for (const e of edges) {
      const a = indexOf.get(String(e.source));
      const b = indexOf.get(String(e.target));
      if (a === undefined || b === undefined || a === b) continue;
      src.push(a);
      tgt.push(b);
    }
    eSrc = Int32Array.from(src);
    eTgt = Int32Array.from(tgt);
    const m = eSrc.length;

    degree = new Int32Array(n);
    degreeMax = 1;
    for (let e = 0; e < m; e++) {
      degree[eSrc[e]]++;
      degree[eTgt[e]]++;
    }
    for (let i = 0; i < n; i++) if (degree[i] > degreeMax) degreeMax = degree[i];

    // CSR adjacency: neighbours of a node in one contiguous slice.
    adjOff = new Int32Array(n + 1);
    for (let e = 0; e < m; e++) {
      adjOff[eSrc[e] + 1]++;
      adjOff[eTgt[e] + 1]++;
    }
    for (let i = 0; i < n; i++) adjOff[i + 1] += adjOff[i];
    adjList = new Int32Array(adjOff[n]);
    const cursor = adjOff.slice(0, n);
    for (let e = 0; e < m; e++) {
      adjList[cursor[eSrc[e]]++] = eTgt[e];
      adjList[cursor[eTgt[e]]++] = eSrc[e];
    }

    ranked = new Int32Array(n);
    for (let i = 0; i < n; i++) ranked[i] = i;
    ranked.sort((a, b) => degree[b] - degree[a]);

    // Glow sprites are the most expensive thing on the canvas under software
    // rasterisation, so dense graphs only bloom their true hubs.
    glowRank = new Int32Array(n);
    for (let r = 0; r < n; r++) glowRank[ranked[r]] = r;
    glowLimit = n > 700 ? 48 : n;

    px = new Float32Array(n);
    py = new Float32Array(n);
    sx = new Float32Array(n);
    sy = new Float32Array(n);
    dx = new Float32Array(n);
    dy = new Float32Array(n);
    rad = new Float32Array(n);
    tdeg = new Float32Array(n);
    vis = new Uint8Array(n);
    near = new Uint8Array(n);
    labelW = new Float32Array(n);
    labelText = new Array(n);
    colHex = new Array(n);
    edgeStrength = new Float32Array(eSrc.length);
    for (let e = 0; e < eSrc.length; e++) edgeStrength[e] = 0.75 + 0.5 * hash01(e, 3);

    c.save();
    c.font = LABEL_FONT;
    for (let i = 0; i < n; i++) {
      const node = nodes[i];
      const t = Math.sqrt((degree[i] || 0) / degreeMax);
      tdeg[i] = t;
      rad[i] = Math.min(RADIUS_MAX, RADIUS_MIN + (RADIUS_MAX - RADIUS_MIN) * Math.pow(t, 0.62));
      colHex[i] = typeColor(node.type);
      let text = String(node.name || node.id || "");
      if (text.length > LABEL_MAX_CHARS) text = text.slice(0, LABEL_MAX_CHARS - 1) + "\u2026";
      labelText[i] = text;
      labelW[i] = c.measureText(text).width;
    }
    c.restore();

    recomputeVisible();
    recomputeTypes();
    edgeBuckets = [];
    edgeDirty = true;
  }

  function recomputeVisible() {
    shownCount = 0;
    for (let i = 0; i < n; i++) {
      const on = !hidden.has(typeName(nodes[i].type)) ? 1 : 0;
      vis[i] = on;
      if (on) shownCount++;
    }
  }

  function recomputeTypes() {
    const set = new Set();
    for (let i = 0; i < n; i++) if (vis[i]) set.add(typeName(nodes[i].type));
    typeList = [...set].sort();
  }

  // ── Layout ──────────────────────────────────────────────────────────────
  function initLayout() {
    const w = width();
    const h = height();
    const cx = w / 2;
    const cy = h / 2;
    const maxR = Math.min(w, h) * 0.3;
    for (let rank = 0; rank < n; rank++) {
      const i = ranked[rank];
      // A little deterministic wobble keeps the seeded disc from reading as a
      // perfect ring once the springs even the leaves out.
      const seed = phyllotaxisPoint(rank, n, cx, cy, maxR, hash01(i, 7));
      px[i] = seed.x;
      py[i] = seed.y;
    }
  }

  function exactRepulsion(k2, cut) {
    for (let i = 0; i < n; i++) {
      const ax = px[i];
      const ay = py[i];
      for (let j = i + 1; j < n; j++) {
        let ddx = ax - px[j];
        let ddy = ay - py[j];
        let d = Math.sqrt(ddx * ddx + ddy * ddy);
        if (d < 0.1) {
          ddx = (i % 5) - 2 + 0.1;
          ddy = (j % 5) - 2 + 0.1;
          d = Math.sqrt(ddx * ddx + ddy * ddy);
        }
        if (d > cut) continue;
        const force = k2 / d;
        const ux = (ddx / d) * force;
        const uy = (ddy / d) * force;
        dx[i] += ux;
        dy[i] += uy;
        dx[j] -= ux;
        dy[j] -= uy;
      }
    }
  }

  function gridRepulsion(w, h, k, k2, cut) {
    const gw = Math.max(1, Math.ceil(w / k));
    const gh = Math.max(1, Math.ceil(h / k));
    const cells = gw * gh;
    if (cellHead.length < cells) {
      cellHead = new Int32Array(cells);
      cellNext = new Int32Array(n);
    }
    cellHead.fill(-1, 0, cells);
    for (let i = 0; i < n; i++) {
      const gx = Math.min(gw - 1, Math.max(0, Math.floor(px[i] / k)));
      const gy = Math.min(gh - 1, Math.max(0, Math.floor(py[i] / k)));
      const cell = gy * gw + gx;
      cellNext[i] = cellHead[cell];
      cellHead[cell] = i;
    }
    for (let i = 0; i < n; i++) {
      const gx = Math.min(gw - 1, Math.max(0, Math.floor(px[i] / k)));
      const gy = Math.min(gh - 1, Math.max(0, Math.floor(py[i] / k)));
      for (let oy = -1; oy <= 1; oy++) {
        const row = gy + oy;
        if (row < 0 || row >= gh) continue;
        for (let ox = -1; ox <= 1; ox++) {
          const col = gx + ox;
          if (col < 0 || col >= gw) continue;
          for (let j = cellHead[row * gw + col]; j >= 0; j = cellNext[j]) {
            if (j <= i) continue;
            let ddx = px[i] - px[j];
            let ddy = py[i] - py[j];
            let d = Math.sqrt(ddx * ddx + ddy * ddy);
            if (d < 0.1) {
              ddx = (i % 5) - 2 + 0.1;
              ddy = (j % 5) - 2 + 0.1;
              d = Math.sqrt(ddx * ddx + ddy * ddy);
            }
            if (d > cut) continue;
            const force = k2 / d;
            const ux = (ddx / d) * force;
            const uy = (ddy / d) * force;
            dx[i] += ux;
            dy[i] += uy;
            dx[j] -= ux;
            dy[j] -= uy;
          }
        }
      }
    }
  }

  function springs(k, scale) {
    const m = eSrc.length;
    for (let e = 0; e < m; e++) {
      const a = eSrc[e];
      const b = eTgt[e];
      let ddx = px[a] - px[b];
      let ddy = py[a] - py[b];
      const d = Math.max(0.1, Math.sqrt(ddx * ddx + ddy * ddy));
      const force = (scale * edgeStrength[e] * d * d) / k;
      ddx /= d;
      ddy /= d;
      dx[a] -= ddx * force;
      dy[a] -= ddy * force;
      dx[b] += ddx * force;
      dy[b] += ddy * force;
    }
  }

  function integrate(w, h, temp) {
    const cx = w / 2;
    const cy = h / 2;
    for (let i = 0; i < n; i++) {
      const len = Math.sqrt(dx[i] * dx[i] + dy[i] * dy[i]);
      if (len > 0.0001) {
        const step = Math.min(len, temp);
        px[i] += (dx[i] / len) * step;
        py[i] += (dy[i] / len) * step;
      }
      // No wall and no rim: a clamp is what used to collect the stars into an
      // evenly spaced bead line along the canvas edge. The camera frames the
      // cloud instead, so every star can sit wherever the forces settle it.
      px[i] += (cx - px[i]) * 0.012;
      py[i] += (cy - py[i]) * 0.012;
    }
  }

  function stepLayout(w, h) {
    const { k, k2, temp, cut, big, passes, springScale } = layoutParams(w, h, n, tickN);
    // Repulsion is deliberately weaker than the classic k^2 so a hub with
    // many leaves settles into a lobed cloud instead of a halo ring.
    for (let pass = 0; pass < passes; pass++) {
      dx.fill(0);
      dy.fill(0);
      if (!big) exactRepulsion(k2, cut);
      else gridRepulsion(w, h, k, k2, cut);
      springs(k, springScale);
      integrate(w, h, temp);
    }
  }

  function settleNow() {
    const w = width();
    const h = height();
    tickN = 0;
    if (!n) {
      settled = true;
      drawGraph();
      return;
    }
    if (w && h) {
      for (let i = 0; i < SETTLE_TICKS; i++) {
        stepLayout(w, h);
        tickN++;
      }
    }
    settled = true;
    edgeDirty = true;
    if (!userMoved) fitView();
    else drawGraph();
  }

  function tickGraph() {
    animId = null;
    if (destroyed) return;
    if (!n) {
      settled = true;
      drawGraph();
      return;
    }
    const w = width();
    const h = height();
    if (!w || !h) return;
    stepLayout(w, h);
    tickN++;
    edgeDirty = true;
    if (tickN >= SETTLE_TICKS) {
      settled = true;
      if (!userMoved) fitView();
      else drawGraph();
      return;
    }
    drawGraph();
    animId = requestAnimationFrame(tickGraph);
  }

  function wake() {
    if (destroyed) return;
    settled = false;
    if (!animId) animId = requestAnimationFrame(tickGraph);
  }

  function redraw() {
    if (settled) drawGraph();
    else wake();
  }

  function fitView() {
    const w = width();
    const h = height();
    if (!w || !h || !n) return;
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (let i = 0; i < n; i++) {
      if (!vis[i]) continue;
      if (px[i] < minX) minX = px[i];
      if (py[i] < minY) minY = py[i];
      if (px[i] > maxX) maxX = px[i];
      if (py[i] > maxY) maxY = py[i];
    }
    if (!isFinite(minX)) return;
    const pad = Math.max(26, Math.min(64, Math.min(w, h) * 0.14));
    const bw = Math.max(24, maxX - minX);
    const bh = Math.max(24, maxY - minY);
    sc = Math.max(0.28, Math.min(3, Math.min((w - pad * 2) / bw, (h - pad * 2) / bh))) * 0.94;
    vx = w / 2 - sc * ((minX + maxX) / 2);
    vy = h / 2 - sc * ((minY + maxY) / 2);
    userMoved = false;
    cancelEase();
    stats();
    if (settled) drawGraph();
    else wake();
  }

  // ── Stats and selection ─────────────────────────────────────────────────
  function stats(force) {
    const shown = shownCount;
    const zoom = Math.round(sc * 100);
    const key = shown + "|" + zoom;
    if (!force && key === lastStatsKey) return;
    lastStatsKey = key;
    onStats?.({ shown, links: edges.length, zoom, types: typeList });
  }

  /** The sentence the live region reads: colour must never be the only cue. */
  function starLabel(node) {
    const i = indexOf.get(String(node.id));
    const links = i === undefined ? 0 : degree[i] || 0;
    return `${node.name}, ${typeName(node.type)}, ${fmt(links)} links. Press Enter to inspect.`;
  }

  function announceStar(node) {
    if (!announce) return;
    if (!node) {
      announce.textContent = "No stars shown.";
      return;
    }
    announce.textContent = starLabel(node);
  }

  function selectNode(node) {
    if (!node) return;
    const i = indexOf.get(String(node.id));
    if (i === undefined) return;
    selId = String(node.id);
    selIdx = i;
    hoverId = selId;
    hoverIdx = i;
    announceStar(node);
    redraw();
    easeToNode(i);
    onSelect?.(node);
  }

  function setSelected(id) {
    const next = id === null || id === undefined ? null : String(id);
    if (next === selId) return;
    selId = next;
    selIdx = next === null ? -1 : (indexOf.get(next) ?? -1);
    if (selIdx < 0) selId = null;
    if (selId === null) cancelEase();
    else easeToNode(selIdx);
    redraw();
  }

  function bestVisibleNode() {
    for (let r = 0; r < n; r++) {
      const i = ranked[r];
      if (vis[i]) return nodes[i];
    }
    return null;
  }

  /** The stars currently on screen, in degree order: the keyboard path's list. */
  function visibleNodes() {
    const order = [];
    for (let r = 0; r < n; r++) if (vis[ranked[r]]) order.push(ranked[r]);
    return order;
  }

  function stepStar(dir) {
    const order = visibleNodes();
    if (!order.length) {
      announceStar(null);
      return;
    }
    let at = order.indexOf(hoverIdx);
    at = at < 0 ? (dir > 0 ? 0 : order.length - 1) : (at + dir + order.length) % order.length;
    const i = order[at];
    hoverIdx = i;
    hoverId = String(nodes[i].id);
    const w = width();
    const h = height();
    const margin = 44;
    const x = px[i] * sc + vx;
    const y = py[i] * sc + vy;
    if (x < margin || x > w - margin || y < margin || y > h - margin) {
      cancelEase();
      vx = w / 2 - px[i] * sc;
      vy = h / 2 - py[i] * sc;
      userMoved = true;
      stats();
    }
    announceStar(nodes[i]);
    if (settled) drawGraph();
  }

  function pressEnter() {
    const best = bestVisibleNode();
    const target = hoverIdx >= 0 ? hoverIdx : best ? indexOf.get(String(best.id)) : -1;
    if (target !== undefined && target >= 0) selectNode(nodes[target]);
  }

  // ── Camera easing ───────────────────────────────────────────────────────
  function cancelEase() {
    ease = null;
    if (easeRaf) {
      cancelAnimationFrame(easeRaf);
      easeRaf = 0;
    }
  }

  function easeToNode(i) {
    if (REDUCED || destroyed || !settled || i < 0 || userMoved) return;
    const w = width();
    const h = height();
    if (!w || !h) return;
    const x = px[i] * sc + vx;
    const y = py[i] * sc + vy;
    const offsetX = x - w * 0.5;
    const offsetY = y - h * 0.52;
    // Only nudge when the star is well outside the comfortable centre band.
    if (Math.abs(offsetX) < w * 0.24 && Math.abs(offsetY) < h * 0.26) return;
    const limit = Math.min(w, h) * 0.3;
    const toX = vx - Math.max(-limit, Math.min(limit, offsetX));
    const toY = vy - Math.max(-limit, Math.min(limit, offsetY));
    if (Math.abs(toX - vx) < 1 && Math.abs(toY - vy) < 1) return;
    ease = { x0: vx, y0: vy, x1: toX, y1: toY, t0: performance.now(), dur: 460 };
    if (!easeRaf) easeRaf = requestAnimationFrame(stepEase);
  }

  function stepEase() {
    easeRaf = 0;
    if (!ease || destroyed) return;
    const p = Math.min(1, (performance.now() - ease.t0) / ease.dur);
    const e = 1 - Math.pow(1 - p, 3);
    vx = ease.x0 + (ease.x1 - ease.x0) * e;
    vy = ease.y0 + (ease.y1 - ease.y0) * e;
    drawGraph();
    if (p < 1) easeRaf = requestAnimationFrame(stepEase);
    else {
      ease = null;
      stats();
    }
  }

  // ── Backdrop (cached once per size/theme) ───────────────────────────────
  function ensureBackdrop(w, h) {
    const ratio = dpr();
    const key = `${Math.round(w)}x${Math.round(h)}@${ratio}@${themeStamp}`;
    if (backdrop && key === backdropKey) return backdrop;
    backdropKey = key;
    if (!backdrop) backdrop = document.createElement("canvas");
    const pw = Math.max(1, Math.round(w * ratio));
    const ph = Math.max(1, Math.round(h * ratio));
    if (backdrop.width !== pw || backdrop.height !== ph) {
      backdrop.width = pw;
      backdrop.height = ph;
    }
    const g = backdrop.getContext("2d");
    if (!g) return backdrop;
    g.setTransform(ratio, 0, 0, ratio, 0, 0);
    g.clearRect(0, 0, w, h);

    const cx = w / 2;
    const cy = h * 0.5;
    const R = Math.min(w, h) * 0.44 + Math.max(w, h) * 0.045;

    // Vignette: edges fall away into the page background, centre stays clear.
    const vign = g.createRadialGradient(
      cx,
      cy,
      Math.min(w, h) * 0.14,
      cx,
      cy,
      Math.hypot(w, h) * 0.6,
    );
    vign.addColorStop(0, rgba(pal.bg, 0));
    vign.addColorStop(0.55, rgba(pal.bg, 0.14));
    vign.addColorStop(1, rgba(pal.bg, 0.6));
    g.fillStyle = vign;
    g.fillRect(0, 0, w, h);

    // A whisper of the page's own colour cast, so the chart belongs to the shell.
    const wash = g.createRadialGradient(cx, h * 0.05, 0, cx, h * 0.05, Math.max(w, h) * 0.72);
    wash.addColorStop(0, rgba(pal.violet, 0.055));
    wash.addColorStop(0.5, rgba(pal.cyan, 0.02));
    wash.addColorStop(1, rgba(pal.cyan, 0));
    g.fillStyle = wash;
    g.fillRect(0, 0, w, h);

    // Concentric rings, the instrument's range marks.
    for (const f of [0.34, 0.58, 0.82, 1]) {
      g.strokeStyle = rgba(pal.line, f === 1 ? 0.5 : 0.34);
      g.lineWidth = 1;
      g.beginPath();
      g.arc(cx, cy, R * f, 0, TAU);
      g.stroke();
    }

    // Interior web: twelve spokes from the inner ring outward, barely there.
    g.strokeStyle = rgba(pal.line, 0.26);
    g.lineWidth = 0.8;
    g.beginPath();
    for (let i = 0; i < 12; i++) {
      const a = (i * TAU) / 12 - Math.PI / 2;
      g.moveTo(cx + Math.cos(a) * R * 0.34, cy + Math.sin(a) * R * 0.34);
      g.lineTo(cx + Math.cos(a) * R, cy + Math.sin(a) * R);
    }
    g.stroke();

    // Bearing ticks on the outer ring; every sixth is a long mark.
    g.strokeStyle = rgba(pal.gold, 0.24);
    for (let i = 0; i < 72; i++) {
      const a = (i * TAU) / 72 - Math.PI / 2;
      const long = i % 6 === 0;
      const r0 = R * (long ? 0.952 : 0.974);
      g.lineWidth = long ? 1.05 : 0.55;
      g.beginPath();
      g.moveTo(cx + Math.cos(a) * r0, cy + Math.sin(a) * r0);
      g.lineTo(cx + Math.cos(a) * R, cy + Math.sin(a) * R);
      g.stroke();
    }

    // Faint crosshair through the middle, like a reticle.
    g.strokeStyle = rgba(pal.line, 0.2);
    g.lineWidth = 0.7;
    g.beginPath();
    g.moveTo(cx, cy - R * 0.34);
    g.lineTo(cx, cy + R * 0.34);
    g.moveTo(cx - R * 0.34, cy);
    g.lineTo(cx + R * 0.34, cy);
    g.stroke();
    return backdrop;
  }

  // ── Edges ───────────────────────────────────────────────────────────────
  function edgeControl(a, b) {
    const lo = a < b ? a : b;
    const hi = a < b ? b : a;
    const ax = px[lo];
    const ay = py[lo];
    const bx = px[hi];
    const by = py[hi];
    let ddx = bx - ax;
    let ddy = by - ay;
    const d = Math.sqrt(ddx * ddx + ddy * ddy) || 0.001;
    const bend = Math.min(30, 5 + d * 0.15) * bendOf(a, b);
    ctl.cx = (ax + bx) / 2 - (ddy / d) * bend;
    ctl.cy = (ay + by) / 2 + (ddx / d) * bend;
    return ctl;
  }

  function rebuildEdgeBuckets() {
    edgeBuckets = [new Path2D(), new Path2D(), new Path2D(), new Path2D()];
    const m = eSrc.length;
    for (let e = 0; e < m; e++) {
      const a = eSrc[e];
      const b = eTgt[e];
      if (!vis[a] || !vis[b]) continue;
      const bucket = depthBucket(degree[a], degree[b], degreeMax);
      const path = edgeBuckets[bucket];
      const control = edgeControl(a, b);
      path.moveTo(px[a], py[a]);
      path.quadraticCurveTo(control.cx, control.cy, px[b], py[b]);
    }
    edgeDirty = false;
  }

  function drawIncident(i) {
    const start = adjOff[i];
    const end = adjOff[i + 1];
    if (start === end) return;
    const selected = i === selIdx;
    c.strokeStyle = rgba(pal.gold, selected ? 0.12 : 0.08);
    c.lineWidth = 4 / sc;
    c.beginPath();
    for (let k = start; k < end; k++) {
      const b = adjList[k];
      if (!vis[b]) continue;
      const control = edgeControl(i, b);
      c.moveTo(px[i], py[i]);
      c.quadraticCurveTo(control.cx, control.cy, px[b], py[b]);
    }
    c.stroke();
    c.strokeStyle = rgba(pal.gold, selected ? 0.65 : 0.4);
    c.lineWidth = 1.25 / sc;
    c.stroke();
  }

  function drawEdges() {
    if (edgeDirty) rebuildEdgeBuckets();
    const dim = selIdx >= 0 ? 0.55 : 1;
    c.lineCap = "round";
    for (let b = 0; b < 4; b++) {
      const path = edgeBuckets[b];
      if (!path) continue;
      c.strokeStyle = rgba(pal.mute, EDGE_ALPHA[b] * dim);
      c.lineWidth = EDGE_WIDTH[b] / sc;
      c.stroke(path);
    }
  }

  function drawHotEdges() {
    const hot = selIdx >= 0 ? selIdx : hoverIdx;
    if (hot < 0) return;
    drawIncident(hot);
  }

  // ── Nodes ───────────────────────────────────────────────────────────────
  function drawNodes(w, h) {
    const focus = selIdx;
    const hover = hoverIdx;
    let nearMask = null;
    if (focus >= 0) {
      near.fill(0);
      near[focus] = 1;
      for (let k = adjOff[focus]; k < adjOff[focus + 1]; k++) near[adjList[k]] = 1;
      nearMask = near;
    }
    for (let i = 0; i < n; i++) {
      if (!vis[i]) continue;
      const r = nodeRadius(i);
      const x = sx[i];
      const y = sy[i];
      if (x < -24 || x > w + 24 || y < -24 || y > h + 24) continue;
      const isSel = i === focus;
      const isHover = i === hover;
      const t = tdeg[i];
      let alpha = 0.4 + 0.6 * Math.pow(t, 1.15);
      if (nearMask && !nearMask[i]) alpha *= 0.2;
      if (isSel || isHover) alpha = 1;
      const hex = colHex[i];

      if ((t > 0.48 && glowRank[i] < glowLimit) || isSel || isHover) {
        const glow = r * (isSel || isHover ? 6.4 : 4.6 + t * 2.4);
        c.globalAlpha = alpha * (0.32 + 0.4 * t);
        c.drawImage(glowSprite(hex), x - glow / 2, y - glow / 2, glow, glow);
      }

      c.globalAlpha = alpha;
      c.fillStyle = hex;
      c.beginPath();
      c.arc(x, y, r, 0, TAU);
      c.fill();

      if (r > 3.1) {
        c.strokeStyle = rgba(rgbTriple(hex), 0.42);
        c.lineWidth = 0.9;
        c.beginPath();
        c.arc(x, y, r + 0.6, 0, TAU);
        c.stroke();
      }
      if (r > 4.4) {
        c.fillStyle = "rgba(255,255,255,.7)";
        c.beginPath();
        c.arc(x - r * 0.28, y - r * 0.28, r * 0.26, 0, TAU);
        c.fill();
      }

      if (isHover && !isSel) {
        c.globalAlpha = 1;
        c.strokeStyle = rgba(pal.ink, 0.5);
        c.lineWidth = 1.2;
        c.beginPath();
        c.arc(x, y, r + 4.5, 0, TAU);
        c.stroke();
      }
      if (isSel) {
        c.globalAlpha = 1;
        c.strokeStyle = rgba(pal.gold, 0.95);
        c.lineWidth = 1.3;
        c.beginPath();
        c.arc(x, y, r + 3.4, 0, TAU);
        c.stroke();
        c.strokeStyle = rgba(pal.gold, 0.4);
        c.lineWidth = 1;
        c.beginPath();
        c.arc(x, y, r + 7.2, 0, TAU);
        c.stroke();
        c.strokeStyle = rgba(pal.gold, 0.85);
        c.beginPath();
        for (const [ox, oy] of [
          [1, 0],
          [-1, 0],
          [0, 1],
          [0, -1],
        ]) {
          const inner = r + 9.2;
          const outer = r + 13;
          c.moveTo(x + ox * inner, y + oy * inner);
          c.lineTo(x + ox * outer, y + oy * outer);
        }
        c.stroke();
      }
    }
    c.globalAlpha = 1;
  }

  // ── Labels ──────────────────────────────────────────────────────────────
  function reservedRects() {
    const out = [];
    const wrap = canvas.parentElement;
    if (!wrap) return out;
    const base = canvas.getBoundingClientRect();
    for (const selector of [".chart-hud", ".chart-controls", ".chart-legend", ".chart-hint"]) {
      const el = wrap.querySelector(selector);
      if (!el || el.hidden) continue;
      const rect = el.getBoundingClientRect();
      if (rect.width < 2 || rect.height < 2) continue;
      out.push({
        x: rect.left - base.left - 7,
        y: rect.top - base.top - 7,
        w: rect.width + 14,
        h: rect.height + 14,
      });
    }
    return out;
  }

  function drawLabels(w, h) {
    // While the layout is still moving, labels would swim; the settle ends with
    // a quiet frame and the names appear there.
    if (!settled || !n) return;
    const focus = selIdx;
    const hover = hoverIdx;
    c.font = LABEL_FONT;
    c.textAlign = "left";
    c.textBaseline = "middle";

    const blocked = reservedRects(w, h);
    const placed = [];
    const budget = Math.max(3, Math.min(14, Math.floor((w * h) / 26000)));
    const candidates = [];
    const addCandidate = (i) => {
      if (i < 0 || !vis[i] || candidates.indexOf(i) >= 0) return;
      candidates.push(i);
    };
    addCandidate(focus);
    addCandidate(hover);
    const wanted = Math.max(6, budget * 2);
    for (let r = 0; r < n && candidates.length < wanted; r++) addCandidate(ranked[r]);

    let count = 0;
    for (const i of candidates) {
      if (count >= budget) break;
      const r = nodeRadius(i) + (i === focus ? 1.8 : 0);
      const nx = sx[i];
      const ny = sy[i];
      if (nx < -60 || nx > w + 60 || ny < -40 || ny > h + 40) continue;
      const textWidth = labelW[i];
      const lw = textWidth + 24;
      const rings = i === focus || i === hover ? [1, 1.55, 2.15] : [1];
      let rect = null;
      let bestScore = Infinity;
      let done = false;
      for (const ring of rings) {
        const off = r * ring + 5;
        const slots = [
          [off, -LABEL_HEIGHT / 2],
          [-off - lw, -LABEL_HEIGHT / 2],
          [off * 0.7, -off * 0.7 - LABEL_HEIGHT],
          [-off * 0.7 - lw, -off * 0.7 - LABEL_HEIGHT],
          [off * 0.7, off * 0.7],
          [-off * 0.7 - lw, off * 0.7],
          [-lw / 2, -off - LABEL_HEIGHT],
          [-lw / 2, off],
        ];
        for (const [ox, oy] of slots) {
          const probe = {
            x: Math.round(Math.min(w - 4 - lw, Math.max(4, nx + ox))),
            y: Math.round(Math.min(h - 4 - LABEL_HEIGHT, Math.max(4, ny + oy))),
            w: lw,
            h: LABEL_HEIGHT,
          };
          if (!fitsHard(probe, blocked, placed, w, h)) continue;
          const score = discHits(probe, i);
          if (score === 0) {
            rect = probe;
            done = true;
            break;
          }
          if (score < bestScore) {
            bestScore = score;
            rect = probe;
          }
        }
        if (done) break;
      }
      if (!rect) continue;

      placed.push(rect);
      count++;
      drawLabel(i, rect, nx, ny, r);
    }
  }

  /** How many star discs the label would cover; labels prefer the empty slot. */
  function discHits(rect, own) {
    let hits = 0;
    for (let j = 0; j < n; j++) {
      if (!vis[j] || j === own) continue;
      const r = nodeRadius(j) + 2;
      const x = sx[j];
      const y = sy[j];
      if (x + r < rect.x || x - r > rect.x + rect.w) continue;
      if (y + r < rect.y || y - r > rect.y + rect.h) continue;
      const nearX = Math.max(rect.x, Math.min(x, rect.x + rect.w));
      const nearY = Math.max(rect.y, Math.min(y, rect.y + rect.h));
      const ddx = x - nearX;
      const ddy = y - nearY;
      if (ddx * ddx + ddy * ddy < r * r) {
        hits++;
        if (hits > 4) return hits;
      }
    }
    return hits;
  }

  function drawLabel(i, rect, nx, ny, r) {
    const selected = i === selIdx;
    const hovered = i === hoverIdx;
    const midY = rect.y + rect.h / 2;

    c.globalAlpha = selected ? 0.82 : hovered ? 0.74 : 0.6;
    c.fillStyle = rgba(pal.bg, 1);
    c.beginPath();
    if (c.roundRect) c.roundRect(rect.x, rect.y, rect.w, rect.h, 4);
    else c.rect(rect.x, rect.y, rect.w, rect.h);
    c.fill();
    c.globalAlpha = 1;

    if (selected) {
      c.strokeStyle = rgba(pal.gold, 0.35);
      c.lineWidth = 1;
      c.stroke();
    }

    // Leader line from the star to the label's nearest edge.
    const leader = leaderSegment(nx, ny, r, rect);
    if (leader) {
      c.strokeStyle = rgba(pal.gold, selected ? 0.55 : 0.28);
      c.lineWidth = 1;
      c.beginPath();
      c.moveTo(leader.x1, leader.y1);
      c.lineTo(leader.x2, leader.y2);
      c.stroke();
    }

    // Colour key dot, then the star's name.
    const dotX = rect.x + 8;
    c.fillStyle = colHex[i];
    c.beginPath();
    c.arc(dotX, midY, 2.6, 0, TAU);
    c.fill();

    c.fillStyle = selected
      ? rgba(pal.gold, 0.98)
      : hovered
        ? rgba(pal.strong, 0.96)
        : rgba(pal.dim, 0.82);
    c.fillText(labelText[i], rect.x + 14, midY);
  }

  // ── Frame ───────────────────────────────────────────────────────────────
  function screenCoords() {
    for (let i = 0; i < n; i++) {
      sx[i] = px[i] * sc + vx;
      sy[i] = py[i] * sc + vy;
    }
  }

  function drawGraph() {
    if (destroyed) return;
    const w = width();
    const h = height();
    if (!w || !h) return;
    if (!pal) readPalette();
    const ratio = dpr();
    const bw = Math.max(1, Math.round(w * ratio));
    const bh = Math.max(1, Math.round(h * ratio));
    if (canvas.width !== bw || canvas.height !== bh) {
      canvas.width = bw;
      canvas.height = bh;
      backdropKey = "";
    }
    c.setTransform(ratio, 0, 0, ratio, 0, 0);
    c.clearRect(0, 0, w, h);
    const backdropImage = ensureBackdrop(w, h);
    if (backdropImage) c.drawImage(backdropImage, 0, 0, w, h);

    screenCoords();

    c.save();
    c.translate(vx, vy);
    c.scale(sc, sc);
    drawEdges();
    drawHotEdges();
    c.restore();

    drawNodes(w, h);
    drawLabels(w, h);
  }

  // ── Hit testing and tooltip ─────────────────────────────────────────────
  function nodeAt(clientX, clientY) {
    const rect = canvas.getBoundingClientRect();
    const x = clientX - rect.left;
    const y = clientY - rect.top;
    let best = -1;
    let bestD = Infinity;
    for (let i = 0; i < n; i++) {
      if (!vis[i]) continue;
      const nx = px[i] * sc + vx;
      const ny = py[i] * sc + vy;
      const ddx = x - nx;
      const ddy = y - ny;
      const limit = nodeRadius(i) + 7;
      const d2 = ddx * ddx + ddy * ddy;
      if (d2 <= limit * limit && d2 < bestD) {
        best = i;
        bestD = d2;
      }
    }
    return best >= 0 ? nodes[best] : null;
  }

  let tipTitle = null;
  let tipMeta = null;

  function ensureTipParts() {
    if (!tip) return false;
    if (tipTitle && tipMeta && tip.contains(tipTitle)) return true;
    tip.textContent = "";
    tipTitle = document.createElement("b");
    tipMeta = document.createElement("span");
    tip.append(tipTitle, tipMeta);
    return true;
  }

  function moveTip(node, clientX, clientY) {
    if (!tip) return;
    if (node) {
      if (!ensureTipParts()) return;
      const i = indexOf.get(String(node.id));
      tipTitle.textContent = node.name;
      tipMeta.textContent = `${typeName(node.type)} \u00b7 ${fmt(i === undefined ? 0 : degree[i] || 0)} links`;
      tip.style.display = "block";
      const box = canvas.parentElement.getBoundingClientRect();
      tip.style.left = Math.min(box.width - 70, Math.max(70, clientX - box.left)) + "px";
      tip.style.top = Math.max(34, clientY - box.top) + "px";
    } else {
      tip.style.display = "none";
    }
  }

  // ── Camera moves ────────────────────────────────────────────────────────
  function zoomG(factor) {
    cancelEase();
    sc = Math.max(0.25, Math.min(5, sc * factor));
    userMoved = true;
    stats();
    redraw();
  }

  function centerG() {
    fitView();
  }

  function relayout() {
    cancelEase();
    initLayout();
    settled = false;
    tickN = 0;
    userMoved = false;
    edgeDirty = true;
    if (REDUCED) settleNow();
    else {
      if (animId) cancelAnimationFrame(animId);
      animId = requestAnimationFrame(tickGraph);
    }
  }

  function onPointerDown(e) {
    if (e.button !== 0 && e.pointerType === "mouse") return;
    cancelEase();
    dragging = true;
    dragMoved = false;
    mx0 = e.clientX;
    my0 = e.clientY;
    canvas.classList.add("dragging");
    canvas.setPointerCapture?.(e.pointerId);
  }

  function onPointerMove(e) {
    if (dragging) {
      const moveX = e.clientX - mx0;
      const moveY = e.clientY - my0;
      if (Math.abs(moveX) + Math.abs(moveY) > 2) {
        dragMoved = true;
        userMoved = true;
      }
      vx += moveX;
      vy += moveY;
      mx0 = e.clientX;
      my0 = e.clientY;
      drawGraph();
      return;
    }
    if (e.pointerType !== "mouse") return;
    const clientX = e.clientX;
    const clientY = e.clientY;
    if (hoverRaf) return;
    hoverRaf = requestAnimationFrame(() => {
      hoverRaf = 0;
      const found = nodeAt(clientX, clientY);
      const nextId = found ? String(found.id) : null;
      if (nextId !== hoverId) {
        hoverId = nextId;
        hoverIdx = nextId === null ? -1 : (indexOf.get(nextId) ?? -1);
        canvas.style.cursor = found ? "pointer" : "grab";
        if (settled) drawGraph();
      }
      moveTip(found, clientX, clientY);
    });
  }

  function endDrag() {
    dragging = false;
    canvas.classList.remove("dragging");
  }

  function onWheel(e) {
    e.preventDefault();
    cancelEase();
    const rect = canvas.getBoundingClientRect();
    const cx = e.clientX - rect.left;
    const cy = e.clientY - rect.top;
    const factor = e.deltaY < 0 ? 1.12 : 1 / 1.12;
    const next = Math.max(0.25, Math.min(5, sc * factor));
    if (next === sc) return;
    vx = cx - (cx - vx) * (next / sc);
    vy = cy - (cy - vy) * (next / sc);
    sc = next;
    userMoved = true;
    stats();
    redraw();
  }

  function onTouchMove(e) {
    if (e.touches.length !== 2) return;
    e.preventDefault();
    cancelEase();
    const [a, b] = e.touches;
    const d = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
    if (pinchDist > 0) {
      const rect = canvas.getBoundingClientRect();
      const cx = (a.clientX + b.clientX) / 2 - rect.left;
      const cy = (a.clientY + b.clientY) / 2 - rect.top;
      const next = Math.max(0.25, Math.min(5, sc * (d / pinchDist)));
      vx = cx - (cx - vx) * (next / sc);
      vy = cy - (cy - vy) * (next / sc);
      sc = next;
      userMoved = true;
      stats();
      redraw();
    }
    pinchDist = d;
  }

  function onClick(e) {
    if (dragMoved) {
      dragMoved = false;
      return;
    }
    const node = nodeAt(e.clientX, e.clientY);
    if (node) {
      selectNode(node);
      return;
    }
    selId = null;
    selIdx = -1;
    cancelEase();
    onSelect?.(null);
    if (settled) drawGraph();
  }

  function onKeyDown(e) {
    const step = e.shiftKey ? 60 : 24;
    if (e.key === "ArrowLeft") {
      cancelEase();
      vx += step;
      userMoved = true;
      stats();
      redraw();
      e.preventDefault();
      return;
    }
    if (e.key === "ArrowRight") {
      cancelEase();
      vx -= step;
      userMoved = true;
      stats();
      redraw();
      e.preventDefault();
      return;
    }
    if (e.key === "ArrowUp") {
      cancelEase();
      vy += step;
      userMoved = true;
      stats();
      redraw();
      e.preventDefault();
      return;
    }
    if (e.key === "ArrowDown") {
      cancelEase();
      vy -= step;
      userMoved = true;
      stats();
      redraw();
      e.preventDefault();
      return;
    }
    if (e.key === "+" || e.key === "=") {
      zoomG(1.2);
      e.preventDefault();
      return;
    }
    if (e.key === "-") {
      zoomG(1 / 1.2);
      e.preventDefault();
      return;
    }
    if (e.key === "0") {
      fitView();
      e.preventDefault();
      return;
    }
    if (e.key === "n" || e.key === "N" || e.key === "]") {
      stepStar(1);
      e.preventDefault();
      return;
    }
    if (e.key === "p" || e.key === "P" || e.key === "[") {
      stepStar(-1);
      e.preventDefault();
      return;
    }
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      pressEnter();
    }
  }

  function onFocus() {
    if (hoverIdx >= 0) return;
    const best = bestVisibleNode();
    if (!best) return;
    hoverIdx = indexOf.get(String(best.id)) ?? -1;
    hoverId = String(best.id);
    announceStar(best);
    if (settled) drawGraph();
  }

  function onBlur() {
    if (tip) tip.style.display = "none";
    if (hoverIdx >= 0) {
      hoverIdx = -1;
      hoverId = null;
      if (settled) drawGraph();
    }
  }

  const resizeObserver = new ResizeObserver(() => {
    backdropKey = "";
    if (!settled) return;
    if (!userMoved) fitView();
    else drawGraph();
  });

  const themeObserver = new MutationObserver(() => {
    readPalette();
    if (settled) drawGraph();
    else if (n) wake();
  });

  function setupCanvas() {
    canvas.addEventListener("pointerdown", onPointerDown);
    canvas.addEventListener("pointermove", onPointerMove);
    canvas.addEventListener("pointerup", endDrag);
    canvas.addEventListener("pointercancel", endDrag);
    window.addEventListener("pointerup", endDrag);
    canvas.addEventListener("pointerleave", onBlur);
    canvas.addEventListener("wheel", onWheel, { passive: false });
    canvas.addEventListener("touchmove", onTouchMove, { passive: false });
    canvas.addEventListener("touchend", () => {
      pinchDist = 0;
    });
    canvas.addEventListener("click", onClick);
    canvas.addEventListener("keydown", onKeyDown);
    canvas.addEventListener("focus", onFocus);
    canvas.addEventListener("blur", onBlur);
    resizeObserver.observe(canvas.parentElement);
    themeObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-theme"],
    });
    canvas.style.cursor = "grab";
    readPalette();
  }

  function setGraph(d) {
    cancelEase();
    nodes = Array.isArray(d?.nodes) ? d.nodes : [];
    edges = Array.isArray(d?.edges) ? d.edges : [];
    prepareGraph();
    hidden.clear();
    selId = null;
    selIdx = -1;
    hoverId = null;
    hoverIdx = -1;
    initLayout();
    settled = false;
    tickN = 0;
    userMoved = false;
    edgeDirty = true;
    lastStatsKey = "";
    stats(true);
    if (REDUCED) {
      settleNow();
      return;
    }
    if (animId) cancelAnimationFrame(animId);
    animId = requestAnimationFrame(tickGraph);
  }

  function setHiddenTypes(types) {
    hidden.clear();
    (types || []).forEach((t) => hidden.add(String(t)));
    recomputeVisible();
    recomputeTypes();
    edgeDirty = true;
    stats(true);
    if (settled) drawGraph();
    else wake();
  }

  function destroy() {
    destroyed = true;
    if (animId) cancelAnimationFrame(animId);
    if (hoverRaf) cancelAnimationFrame(hoverRaf);
    cancelEase();
    animId = 0;
    hoverRaf = 0;
    resizeObserver.disconnect();
    themeObserver.disconnect();
    canvas.removeEventListener("pointerdown", onPointerDown);
    canvas.removeEventListener("pointermove", onPointerMove);
    canvas.removeEventListener("pointerup", endDrag);
    canvas.removeEventListener("pointercancel", endDrag);
    window.removeEventListener("pointerup", endDrag);
    canvas.removeEventListener("pointerleave", onBlur);
    canvas.removeEventListener("wheel", onWheel);
    canvas.removeEventListener("touchmove", onTouchMove);
    canvas.removeEventListener("click", onClick);
    canvas.removeEventListener("keydown", onKeyDown);
    canvas.removeEventListener("focus", onFocus);
    canvas.removeEventListener("blur", onBlur);
    glowSprites.clear();
    edgeBuckets = [];
    backdrop = null;
  }

  setupCanvas();

  return {
    setGraph,
    setHiddenTypes,
    setSelected,
    step: stepStar,
    fit: fitView,
    zoom: zoomG,
    center: centerG,
    relayout,
    destroy,
    get selectedId() {
      return selId;
    },
    get destroyed() {
      return destroyed;
    },
  };
}
