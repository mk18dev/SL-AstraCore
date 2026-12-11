// Canvas painting. Every function takes the 2D context plus an explicit frame
// object (typed arrays and scalars read from the engine) and draws exactly what
// the previous in-closure renderer drew. Nothing here holds state: the engine
// owns the arrays, this owns the pixels.

import { LABEL_HEIGHT, TAU, fitsHard, leaderSegment } from "./geometry.js";
import { rgba } from "./palette.js";

export const LABEL_FONT = '500 11px ui-monospace, "Cascadia Mono", Consolas, monospace';

// Edge alpha and width per depth bucket: leaf-to-leaf links read as haze, hub
// links as a slightly brighter filament.
const EDGE_ALPHA = [0.085, 0.135, 0.2, 0.3];
const EDGE_WIDTH = [0.55, 0.75, 0.95, 1.25];

/**
 * The instrument backdrop: vignette, colour wash, range rings, spokes, bearing
 * ticks and a reticle. Painted once into an offscreen canvas per size/theme.
 */
export function paintBackdrop(g, w, h, pal) {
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
}

/** The four bucketed edge paths, dimmed while a star is selected. */
export function paintEdges(c, f) {
  const dim = f.selIdx >= 0 ? 0.55 : 1;
  c.lineCap = "round";
  for (let b = 0; b < 4; b++) {
    const path = f.edgeBuckets[b];
    if (!path) continue;
    c.strokeStyle = rgba(f.pal.mute, EDGE_ALPHA[b] * dim);
    c.lineWidth = EDGE_WIDTH[b] / f.sc;
    c.stroke(path);
  }
}

/** The links of one star: a wide soft pass, then a thin bright one. */
export function paintIncident(c, f, i) {
  const start = f.adjOff[i];
  const end = f.adjOff[i + 1];
  if (start === end) return;
  const selected = i === f.selIdx;
  c.strokeStyle = rgba(f.pal.gold, selected ? 0.12 : 0.08);
  c.lineWidth = 4 / f.sc;
  c.beginPath();
  for (let k = start; k < end; k++) {
    const b = f.adjList[k];
    if (!f.vis[b]) continue;
    const control = f.edgeControl(i, b);
    c.moveTo(f.px[i], f.py[i]);
    c.quadraticCurveTo(control.cx, control.cy, f.px[b], f.py[b]);
  }
  c.stroke();
  c.strokeStyle = rgba(f.pal.gold, selected ? 0.65 : 0.4);
  c.lineWidth = 1.25 / f.sc;
  c.stroke();
}

/** Every visible star: glow, disc, rim highlight, hover ring, selection reticle. */
export function paintNodes(c, f) {
  const focus = f.selIdx;
  const hover = f.hoverIdx;
  let nearMask = null;
  if (focus >= 0) {
    f.near.fill(0);
    f.near[focus] = 1;
    for (let k = f.adjOff[focus]; k < f.adjOff[focus + 1]; k++) f.near[f.adjList[k]] = 1;
    nearMask = f.near;
  }
  for (let i = 0; i < f.n; i++) {
    if (!f.vis[i]) continue;
    const r = f.nodeRadius(i);
    const x = f.sx[i];
    const y = f.sy[i];
    if (x < -24 || x > f.w + 24 || y < -24 || y > f.h + 24) continue;
    const isSel = i === focus;
    const isHover = i === hover;
    const t = f.tdeg[i];
    let alpha = 0.4 + 0.6 * Math.pow(t, 1.15);
    if (nearMask && !nearMask[i]) alpha *= 0.2;
    if (isSel || isHover) alpha = 1;
    const hex = f.colHex[i];

    if ((t > 0.48 && f.glowRank[i] < f.glowLimit) || isSel || isHover) {
      const glow = r * (isSel || isHover ? 6.4 : 4.6 + t * 2.4);
      c.globalAlpha = alpha * (0.32 + 0.4 * t);
      c.drawImage(f.glowSprite(hex), x - glow / 2, y - glow / 2, glow, glow);
    }

    c.globalAlpha = alpha;
    c.fillStyle = hex;
    c.beginPath();
    c.arc(x, y, r, 0, TAU);
    c.fill();

    if (r > 3.1) {
      c.strokeStyle = rgba(f.rgbTriple(hex), 0.42);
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
      c.strokeStyle = rgba(f.pal.ink, 0.5);
      c.lineWidth = 1.2;
      c.beginPath();
      c.arc(x, y, r + 4.5, 0, TAU);
      c.stroke();
    }
    if (isSel) {
      c.globalAlpha = 1;
      c.strokeStyle = rgba(f.pal.gold, 0.95);
      c.lineWidth = 1.3;
      c.beginPath();
      c.arc(x, y, r + 3.4, 0, TAU);
      c.stroke();
      c.strokeStyle = rgba(f.pal.gold, 0.4);
      c.lineWidth = 1;
      c.beginPath();
      c.arc(x, y, r + 7.2, 0, TAU);
      c.stroke();
      c.strokeStyle = rgba(f.pal.gold, 0.85);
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

/** How many star discs the label would cover; labels prefer the empty slot. */
function discHits(rect, own, f) {
  let hits = 0;
  for (let j = 0; j < f.n; j++) {
    if (!f.vis[j] || j === own) continue;
    const r = f.nodeRadius(j) + 2;
    const x = f.sx[j];
    const y = f.sy[j];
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

/** One placed label: its plate, the selected outline, the leader and the name. */
function paintLabel(c, f, i, rect, nx, ny, r) {
  const selected = i === f.selIdx;
  const hovered = i === f.hoverIdx;
  const midY = rect.y + rect.h / 2;

  c.globalAlpha = selected ? 0.82 : hovered ? 0.74 : 0.6;
  c.fillStyle = rgba(f.pal.bg, 1);
  c.beginPath();
  if (c.roundRect) c.roundRect(rect.x, rect.y, rect.w, rect.h, 4);
  else c.rect(rect.x, rect.y, rect.w, rect.h);
  c.fill();
  c.globalAlpha = 1;

  if (selected) {
    c.strokeStyle = rgba(f.pal.gold, 0.35);
    c.lineWidth = 1;
    c.stroke();
  }

  // Leader line from the star to the label's nearest edge.
  const leader = leaderSegment(nx, ny, r, rect);
  if (leader) {
    c.strokeStyle = rgba(f.pal.gold, selected ? 0.55 : 0.28);
    c.lineWidth = 1;
    c.beginPath();
    c.moveTo(leader.x1, leader.y1);
    c.lineTo(leader.x2, leader.y2);
    c.stroke();
  }

  // Colour key dot, then the star's name.
  const dotX = rect.x + 8;
  c.fillStyle = f.colHex[i];
  c.beginPath();
  c.arc(dotX, midY, 2.6, 0, TAU);
  c.fill();

  c.fillStyle = selected
    ? rgba(f.pal.gold, 0.98)
    : hovered
      ? rgba(f.pal.strong, 0.96)
      : rgba(f.pal.dim, 0.82);
  c.fillText(f.labelText[i], rect.x + 14, midY);
}

/**
 * Place and paint the star names: a capped budget, candidates in degree order,
 * a ring of slots per candidate, and the first rect that clears the reserved
 * chrome and the other labels wins. `f.blocked()` is the chrome rectangles.
 */
export function paintLabels(c, f) {
  // While the layout is still moving, labels would swim; the settle ends with
  // a quiet frame and the names appear there.
  if (!f.settled || !f.n) return;
  const focus = f.selIdx;
  const hover = f.hoverIdx;
  c.font = LABEL_FONT;
  c.textAlign = "left";
  c.textBaseline = "middle";

  const blocked = f.blocked();
  const placed = [];
  const budget = Math.max(3, Math.min(14, Math.floor((f.w * f.h) / 26000)));
  const candidates = [];
  const addCandidate = (i) => {
    if (i < 0 || !f.vis[i] || candidates.indexOf(i) >= 0) return;
    candidates.push(i);
  };
  addCandidate(focus);
  addCandidate(hover);
  const wanted = Math.max(6, budget * 2);
  for (let r = 0; r < f.n && candidates.length < wanted; r++) addCandidate(f.ranked[r]);

  let count = 0;
  for (const i of candidates) {
    if (count >= budget) break;
    const r = f.nodeRadius(i) + (i === focus ? 1.8 : 0);
    const nx = f.sx[i];
    const ny = f.sy[i];
    if (nx < -60 || nx > f.w + 60 || ny < -40 || ny > f.h + 40) continue;
    const textWidth = f.labelW[i];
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
          x: Math.round(Math.min(f.w - 4 - lw, Math.max(4, nx + ox))),
          y: Math.round(Math.min(f.h - 4 - LABEL_HEIGHT, Math.max(4, ny + oy))),
          w: lw,
          h: LABEL_HEIGHT,
        };
        if (!fitsHard(probe, blocked, placed, f.w, f.h)) continue;
        const score = discHits(probe, i, f);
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
    paintLabel(c, f, i, rect, nx, ny, r);
  }
}
