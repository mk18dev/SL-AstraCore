// The star chart: a canvas renderer with its own physics, camera and keyboard
// path. React owns the surrounding panel; this module owns the pixels.
//
// The engine stays here — graph in typed arrays, the solver, the camera, hit
// testing and the event wiring. The parts it delegates live in chart/: geometry
// (pure maths), scale (fit and zoom), palette (colour roles), render (canvas
// painting), legend (type filters) and tooltip (the hover card). The public API
// is unchanged: this file still exports the engine and the pure helpers.
//
// Everything expensive is precomputed once per graph: adjacency in CSR form,
// degree, radii, edge paths and the backdrop. The frame loop only touches
// typed arrays and cached sprites, so a 2-3k node chart stays interactive.

import { typeColor, typeName, fmt } from "./format.js";
import {
  SETTLE_TICKS,
  bendOf,
  depthBucket,
  hash01,
  layoutParams,
  phyllotaxisPoint,
} from "./chart/geometry.js";
import { createTypeLegend } from "./chart/legend.js";
import { readPalette as readShellPalette, rgba, rgbTriple } from "./chart/palette.js";
import {
  LABEL_FONT,
  paintBackdrop,
  paintEdges,
  paintIncident,
  paintLabels,
  paintNodes,
} from "./chart/render.js";
import { clampScale, fitTransform, zoomAbout } from "./chart/scale.js";
import { createTooltip } from "./chart/tooltip.js";

// The pure helpers moved into chart/ but stay on this module's surface, so every
// importer (and the suites) keeps a single entry point.
export {
  bendOf,
  depthBucket,
  fitsHard,
  hash01,
  layoutParams,
  leaderSegment,
  overlaps,
  phyllotaxisPoint,
} from "./chart/geometry.js";
export { rgbTriple, rgba } from "./chart/palette.js";

const LABEL_MAX_CHARS = 24;
const RADIUS_MIN = 1.9;
const RADIUS_MAX = 7.6;
const DPR_CAP = 2;

export function createChart({ canvas, tip, announce, onStats, onSelect }) {
  const c = canvas.getContext("2d");
  const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ── Graph, kept as parallel typed arrays ────────────────────────────────
  let nodes = [];
  let edges = [];
  let n = 0;
  // An empty chart and a chart whose sample has not arrived yet paint the same
  // pixels, but they mean different things to a screen reader.
  let hydrated = false;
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
  const legend = createTypeLegend({ typeName });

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
  const tooltip = createTooltip(tip);

  const width = () => canvas.parentElement?.clientWidth || 800;
  const height = () => canvas.parentElement?.clientHeight || 500;
  const dpr = () => Math.min(DPR_CAP, window.devicePixelRatio || 1);
  const nodeRadius = (i) => (rad[i] < 0 ? 0 : Math.min(11, Math.max(1.1, rad[i] * sc)));

  // ── Palette ─────────────────────────────────────────────────────────────
  function readPalette() {
    pal = readShellPalette();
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
    shownCount = legend.visible(nodes, vis);
  }

  function recomputeTypes() {
    typeList = legend.names(nodes, vis);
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
    const next = fitTransform({ w: width(), h: height(), n, vis, px, py });
    if (!next) return;
    sc = next.sc;
    vx = next.vx;
    vy = next.vy;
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
      announce.textContent = hydrated
        ? "No stars shown."
        : "The star chart is still loading. Try again when the stars appear.";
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
    paintBackdrop(g, w, h, pal);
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

  /**
   * The frame the painters read: live typed arrays by reference plus the few
   * scalars a repaint needs. Assembled per drawn frame, so nothing is copied and
   * nothing leaks back.
   */
  function frameFor(w, h) {
    return {
      w,
      h,
      n,
      vis,
      px,
      py,
      sx,
      sy,
      tdeg,
      colHex,
      labelText,
      labelW,
      ranked,
      adjOff,
      adjList,
      near,
      glowRank,
      glowLimit,
      selIdx,
      hoverIdx,
      settled,
      sc,
      pal,
      edgeBuckets,
      nodeRadius,
      rgbTriple,
      glowSprite,
      edgeControl,
      blocked: reservedRects,
    };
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
    // The buckets are baked in world space, so rebuild them before the frame is
    // handed over: the painters read the paths, they do not build them.
    if (edgeDirty) rebuildEdgeBuckets();
    const frame = frameFor(w, h);

    c.save();
    c.translate(vx, vy);
    c.scale(sc, sc);
    paintEdges(c, frame);
    const hot = selIdx >= 0 ? selIdx : hoverIdx;
    if (hot >= 0) paintIncident(c, frame, hot);
    c.restore();

    paintNodes(c, frame);
    paintLabels(c, frame);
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

  function moveTip(node, clientX, clientY) {
    if (!tip) return;
    if (!node) {
      tooltip.hide();
      return;
    }
    const i = indexOf.get(String(node.id));
    tooltip.show({
      name: node.name,
      meta: `${typeName(node.type)} \u00b7 ${fmt(i === undefined ? 0 : degree[i] || 0)} links`,
      clientX,
      clientY,
      box: canvas.parentElement.getBoundingClientRect(),
    });
  }

  // ── Camera moves ────────────────────────────────────────────────────────
  function zoomG(factor) {
    cancelEase();
    sc = clampScale(sc * factor);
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
    const factor = e.deltaY < 0 ? 1.12 : 1 / 1.12;
    const next = zoomAbout({ sc, vx, vy }, factor, e.clientX - rect.left, e.clientY - rect.top);
    if (!next) return;
    sc = next.sc;
    vx = next.vx;
    vy = next.vy;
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
      const next = zoomAbout(
        { sc, vx, vy },
        d / pinchDist,
        (a.clientX + b.clientX) / 2 - rect.left,
        (a.clientY + b.clientY) / 2 - rect.top,
      );
      if (next) {
        sc = next.sc;
        vx = next.vx;
        vy = next.vy;
        userMoved = true;
        stats();
        redraw();
      }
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
    tooltip.hide();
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
    hydrated = true;
    // A test or an operator can wait for the sample without polling the API.
    // (The chart also runs against bare canvas doubles that have no dataset.)
    if (canvas.dataset) canvas.dataset.stars = String(nodes.length);
    prepareGraph();
    legend.clear();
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
    legend.apply(types);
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
