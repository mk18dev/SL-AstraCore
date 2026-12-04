// The star chart: a canvas renderer with its own physics, camera and keyboard
// path. React owns the surrounding panel; this module owns the pixels.

import { typeColor, typeName, fmt } from "./format.js";

const GOLD = "#e2b569";

export function createChart({ canvas, tip, announce, onStats, onSelect }) {
  const c = canvas.getContext("2d");
  const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;

  let graph = { nodes: [], edges: [] };
  let pos = {};
  let degree = {};
  let degreeMax = 1;
  let phases = [];
  let selId = null;
  let hoverId = null;
  let sc = 1;
  let vx = 0;
  let vy = 0;
  let dragging = false;
  let mx0 = 0;
  let my0 = 0;
  let pinchDist = 0;
  let animId = null;
  let settled = false;
  let tickN = 0;
  let userMoved = false;
  let fitPending = false;
  let hoverRaf = 0;
  let destroyed = false;
  const hidden = new Set();

  const width = () => canvas.parentElement.clientWidth || 800;
  const height = () => canvas.parentElement.clientHeight || 500;
  const typeVisible = (n) => !hidden.has(typeName(n.type));
  const visibleNodes = () => graph.nodes.filter(typeVisible);

  function bestVisibleNode() {
    return (
      visibleNodes()
        .slice()
        .sort((a, b) => (degree[b.id] || 0) - (degree[a.id] || 0))[0] || null
    );
  }

  function starLabel(n) {
    return `${n.name}, ${typeName(n.type)}, ${fmt(degree[n.id] || 0)} links`;
  }

  function announceStar(n) {
    if (!announce) return;
    announce.textContent = n ? `${starLabel(n)}. Press Enter to inspect.` : "No stars shown.";
  }

  function stats() {
    const shown = visibleNodes().length;
    onStats?.({
      shown,
      links: graph.edges.length,
      zoom: Math.round(sc * 100),
      types: [...new Set(graph.nodes.map((n) => typeName(n.type)))].sort(),
    });
  }

  function selectNode(n) {
    if (!n) return;
    selId = n.id;
    hoverId = n.id;
    announceStar(n);
    redraw();
    onSelect?.(n);
  }

  function setSelected(id) {
    selId = id;
    drawGraph();
  }

  function stepStar(dir) {
    const order = visibleNodes()
      .slice()
      .sort(
        (a, b) =>
          (degree[b.id] || 0) - (degree[a.id] || 0) || String(a.name).localeCompare(String(b.name)),
      );
    if (!order.length) {
      announceStar(null);
      return;
    }
    let i = order.findIndex((n) => n.id === hoverId);
    i = i < 0 ? (dir > 0 ? 0 : order.length - 1) : (i + dir + order.length) % order.length;
    const n = order[i];
    hoverId = n.id;
    const p = pos[n.id];
    if (p) {
      const w = width();
      const h = height();
      const s = worldToScreen(p);
      const m = 44;
      if (s.x < m || s.x > w - m || s.y < m || s.y > h - m) {
        vx = w / 2 - p.x * sc;
        vy = h / 2 - p.y * sc;
        userMoved = true;
        stats();
      }
    }
    announceStar(n);
    if (settled) drawGraph();
  }

  function acceptStar(n) {
    if (n) selectNode(n);
  }

  function pressEnter() {
    const best = bestVisibleNode();
    const target = hoverId || (best && best.id);
    if (target) acceptStar(graph.nodes.find((x) => x.id === target));
  }

  function initLayout() {
    pos = {};
    const w = width();
    const h = height();
    const cx = w / 2;
    const cy = h / 2;
    const maxR = Math.min(w, h) * 0.46;
    const ranked = [...graph.nodes].sort((a, b) => (degree[b.id] || 0) - (degree[a.id] || 0));
    ranked.forEach((n, i) => {
      const angle = i * 2.399963229728653;
      const radius = Math.sqrt((i + 0.5) / Math.max(1, ranked.length)) * maxR;
      pos[n.id] = { x: cx + Math.cos(angle) * radius, y: cy + Math.sin(angle) * radius };
    });
  }

  function tickGraph() {
    tickN++;
    const { nodes, edges } = graph;
    if (nodes.length && !settled) {
      const w = width();
      const h = height();
      const cx = w / 2;
      const cy = h / 2;
      const k = Math.sqrt((w * h) / Math.max(1, nodes.length)) * 1.15;
      // Fruchterman-Reingold: every pair repels, edges pull, displacement cools.
      for (let pass = 0; pass < 12; pass++) {
        const disp = {};
        nodes.forEach((n) => {
          disp[n.id] = { x: 0, y: 0 };
        });
        for (let i = 0; i < nodes.length; i++) {
          const a = pos[nodes[i].id];
          if (!a) continue;
          for (let j = i + 1; j < nodes.length; j++) {
            const b = pos[nodes[j].id];
            if (!b) continue;
            let dx = a.x - b.x;
            let dy = a.y - b.y;
            const d = Math.max(0.1, Math.hypot(dx, dy));
            const force = (k * k) / d;
            dx /= d;
            dy /= d;
            disp[nodes[i].id].x += dx * force;
            disp[nodes[i].id].y += dy * force;
            disp[nodes[j].id].x -= dx * force;
            disp[nodes[j].id].y -= dy * force;
          }
        }
        edges.forEach((e) => {
          const s = pos[e.source];
          const t = pos[e.target];
          if (!s || !t) return;
          let dx = s.x - t.x;
          let dy = s.y - t.y;
          const d = Math.max(0.1, Math.hypot(dx, dy));
          const force = (d * d) / k;
          dx /= d;
          dy /= d;
          disp[e.source].x -= dx * force;
          disp[e.source].y -= dy * force;
          disp[e.target].x += dx * force;
          disp[e.target].y += dy * force;
        });
        const temperature = Math.max(0.6, Math.min(w, h) * 0.12 * (1 - tickN / 240));
        nodes.forEach((n) => {
          const p = pos[n.id];
          const d = disp[n.id];
          if (!p || !d) return;
          const len = Math.max(0.01, Math.hypot(d.x, d.y));
          const step = Math.min(len, temperature);
          p.x += (d.x / len) * step + (cx - p.x) * 0.002;
          p.y += (d.y / len) * step + (cy - p.y) * 0.002;
          p.x = Math.max(28, Math.min(w - 28, p.x));
          p.y = Math.max(24, Math.min(h - 24, p.y));
        });
      }
      if (tickN >= 20) settled = true;
      if (settled && fitPending) {
        fitPending = false;
        if (!userMoved) {
          fitView();
          animId = null;
          return;
        }
      }
      drawGraph();
    } else {
      if (tickN <= 2) drawGraph();
      animId = null;
      return;
    }
    // Park the loop the moment the layout settles; a permanent rAF was the bug.
    animId = requestAnimationFrame(tickGraph);
  }

  function wake() {
    if (settled) {
      settled = false;
      tickN = 0;
    }
    if (!animId) animId = requestAnimationFrame(tickGraph);
  }

  function redraw() {
    if (settled) drawGraph();
    else wake();
  }

  function drawBackdrop(ctx, w, h) {
    const cx = w / 2;
    const cy = h / 2;
    const R = Math.max(w, h) * 0.46;
    ctx.save();
    ctx.strokeStyle = "rgba(226,181,105,.04)";
    ctx.lineWidth = 1;
    [0.34, 0.67, 1].forEach((f) => {
      ctx.beginPath();
      ctx.arc(cx, cy, R * f, 0, Math.PI * 2);
      ctx.stroke();
    });
    ctx.strokeStyle = "rgba(148,162,214,.055)";
    for (let i = 0; i < 12; i++) {
      const a = (i * Math.PI) / 6;
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(a) * R * 0.34, cy + Math.sin(a) * R * 0.34);
      ctx.lineTo(cx + Math.cos(a) * R, cy + Math.sin(a) * R);
      ctx.stroke();
    }
    ctx.strokeStyle = "rgba(226,181,105,.16)";
    for (let i = 0; i < 72; i++) {
      const a = (i * Math.PI) / 36;
      const long = i % 5 === 0;
      const r1 = R * (long ? 0.955 : 0.975);
      ctx.lineWidth = long ? 1.2 : 0.7;
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(a) * r1, cy + Math.sin(a) * r1);
      ctx.lineTo(cx + Math.cos(a) * R, cy + Math.sin(a) * R);
      ctx.stroke();
    }
    ctx.restore();
  }

  function fitView() {
    const w = width();
    const h = height();
    const nodes = visibleNodes();
    if (!w || !h || !nodes.length) return;
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    nodes.forEach((n) => {
      const p = pos[n.id];
      if (!p) return;
      minX = Math.min(minX, p.x);
      minY = Math.min(minY, p.y);
      maxX = Math.max(maxX, p.x);
      maxY = Math.max(maxY, p.y);
    });
    if (!isFinite(minX)) return;
    const pad = 38;
    const bw = Math.max(24, maxX - minX);
    const bh = Math.max(24, maxY - minY);
    sc = Math.max(0.35, Math.min(3, Math.min((w - pad * 2) / bw, (h - pad * 2) / bh)));
    vx = w / 2 - sc * ((minX + maxX) / 2);
    vy = h / 2 - sc * ((minY + maxY) / 2);
    userMoved = false;
    stats();
    if (settled) drawGraph();
    else wake();
  }

  function starRadius(n) {
    const t = Math.sqrt((degree[n.id] || 0) / Math.max(1, degreeMax));
    return 2.1 + t * 6.0;
  }

  function worldToScreen(p) {
    return { x: p.x * sc + vx, y: p.y * sc + vy };
  }

  function neighborsOf(id) {
    const set = new Set();
    for (const e of graph.edges) {
      if (e.source === id) set.add(e.target);
      else if (e.target === id) set.add(e.source);
    }
    return set;
  }

  function drawGraph() {
    const w = width();
    const h = height();
    if (!w || !h) return;
    const dpr = devicePixelRatio || 1;
    if (canvas.width !== w * dpr || canvas.height !== h * dpr) {
      canvas.width = w * dpr;
      canvas.height = h * dpr;
    }
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    c.clearRect(0, 0, w, h);
    drawBackdrop(c, w, h);

    const shown = new Set(visibleNodes().map((n) => n.id));
    const focus = selId;
    const nearSet = focus ? neighborsOf(focus) : null;

    c.save();
    c.translate(vx, vy);
    c.scale(sc, sc);

    for (const e of graph.edges) {
      if (!shown.has(e.source) || !shown.has(e.target)) continue;
      const s = pos[e.source];
      const t = pos[e.target];
      if (!s || !t) continue;
      const hot = focus && (e.source === focus || e.target === focus);
      c.strokeStyle = hot ? "rgba(226,181,105,.6)" : "rgba(148,162,214,.12)";
      c.lineWidth = (hot ? 1.6 : 0.8) / Math.max(0.7, sc);
      c.beginPath();
      c.moveTo(s.x, s.y);
      c.lineTo(t.x, t.y);
      c.stroke();
    }

    const now = performance.now() / 1000;
    graph.nodes.forEach((n, i) => {
      if (!shown.has(n.id)) return;
      const p = pos[n.id];
      if (!p) return;
      const near = !focus || n.id === focus || nearSet.has(n.id);
      const r = starRadius(n) + (n.id === focus ? 2.4 : 0) + (n.id === hoverId ? 1.2 : 0);
      const col = typeColor(n.type);
      const tdeg = Math.sqrt((degree[n.id] || 0) / Math.max(1, degreeMax));
      const lum = n.id === focus || n.id === hoverId ? 1 : 0.38 + 0.62 * Math.pow(tdeg, 1.5);
      const tw = REDUCED ? 1 : Math.sin(now * 1.1 + phases[i % phases.length]) * 0.14 + 0.86;
      c.globalAlpha = (near ? tw : tw * 0.3) * lum;
      const g = c.createRadialGradient(p.x, p.y, 0, p.x, p.y, r * 3.2);
      g.addColorStop(0, col + "52");
      g.addColorStop(1, col + "00");
      c.fillStyle = g;
      c.beginPath();
      c.arc(p.x, p.y, r * 3.2, 0, Math.PI * 2);
      c.fill();
      if (tdeg > 0.62) {
        c.strokeStyle = col + "33";
        c.lineWidth = 1 / Math.max(0.7, sc);
        c.beginPath();
        c.arc(p.x, p.y, r + 4.5, 0, Math.PI * 2);
        c.stroke();
      }
      c.fillStyle = col;
      c.beginPath();
      c.arc(p.x, p.y, r, 0, Math.PI * 2);
      c.fill();
      if (r > 4.2) {
        c.fillStyle = "rgba(255,255,255,.72)";
        c.beginPath();
        c.arc(p.x - r * 0.26, p.y - r * 0.26, r * 0.26, 0, Math.PI * 2);
        c.fill();
      }
      c.globalAlpha = 1;
      if (n.id === focus) {
        c.strokeStyle = GOLD;
        c.lineWidth = 1.1 / sc;
        const rr = r + 8 / sc;
        c.beginPath();
        c.arc(p.x, p.y, rr, 0, Math.PI * 2);
        c.stroke();
        [
          [rr + 3, 0, rr + 8, 0],
          [-rr - 3, 0, -rr - 8, 0],
          [0, rr + 3, 0, rr + 8],
          [0, -rr - 3, 0, -rr - 8],
        ].forEach(([a, b, x, y]) => {
          c.beginPath();
          c.moveTo(p.x + a / sc, p.y + b / sc);
          c.lineTo(p.x + x / sc, p.y + y / sc);
          c.stroke();
        });
      }
      if (n.id === hoverId && n.id !== focus) {
        c.strokeStyle = "rgba(233,237,250,.55)";
        c.lineWidth = 1 / Math.max(0.7, sc);
        c.beginPath();
        c.arc(p.x, p.y, r + 4 / sc, 0, Math.PI * 2);
        c.stroke();
      }
    });
    c.restore();

    drawLabels(c, shown, w, h);
  }

  function drawLabels(ctx, shown, w, h) {
    const ranked = [...graph.nodes]
      .filter((n) => shown.has(n.id))
      .sort((a, b) => (degree[b.id] || 0) - (degree[a.id] || 0));
    const chosen = ranked.slice(0, Math.max(4, Math.min(12, Math.floor(w / 90))));
    const selected = graph.nodes.find((n) => n.id === selId);
    if (selected && shown.has(selected.id)) chosen.unshift(selected);
    const hovered = graph.nodes.find((n) => n.id === hoverId);
    if (hovered && shown.has(hovered.id) && hovered.id !== selId) chosen.unshift(hovered);
    ctx.font = "11px ui-monospace, Consolas, monospace";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    const placed = [];
    for (const n of chosen) {
      if (!n) continue;
      const p = pos[n.id];
      if (!p) continue;
      const s = worldToScreen(p);
      if (s.x < -40 || s.x > w + 40 || s.y < -20 || s.y > h + 20) continue;
      const raw = String(n.name || "");
      const text = raw.length > 24 ? raw.slice(0, 23) + "\u2026" : raw;
      const labelWidth = Math.min(190, ctx.measureText(text).width + 12);
      const x = Math.min(w - labelWidth - 6, Math.max(6, s.x - labelWidth / 2));
      const y = Math.min(h - 12, Math.max(14, s.y + starRadius(n) * sc + 13));
      const rect = { x, y: y - 8, w: labelWidth, h: 16 };
      if (
        placed.some(
          (r) =>
            !(
              rect.x + rect.w < r.x ||
              rect.x > r.x + r.w ||
              rect.y + rect.h < r.y ||
              rect.y > r.y + r.h
            ),
        )
      )
        continue;
      placed.push(rect);
      const on = n.id === selId;
      ctx.fillStyle = "rgba(5,7,15,.58)";
      if (ctx.roundRect) {
        ctx.beginPath();
        ctx.roundRect(rect.x, y - 10, labelWidth, 20, 6);
        ctx.fill();
      } else {
        ctx.fillRect(rect.x, y - 10, labelWidth, 20);
      }
      ctx.lineWidth = 2.5;
      ctx.strokeStyle = "rgba(5,7,15,.9)";
      ctx.strokeText(text, rect.x + 6, y);
      ctx.fillStyle = on ? "rgba(226,181,105,.98)" : "rgba(233,237,250,.9)";
      ctx.fillText(text, rect.x + 6, y);
      if (on) {
        ctx.strokeStyle = "rgba(226,181,105,.28)";
        ctx.beginPath();
        ctx.moveTo(s.x, s.y);
        ctx.lineTo(s.x, y - 13);
        ctx.stroke();
      }
    }
  }

  function nodeAt(clientX, clientY) {
    const rect = canvas.getBoundingClientRect();
    const ex = (clientX - rect.left - vx) / sc;
    const ey = (clientY - rect.top - vy) / sc;
    for (const n of visibleNodes()) {
      const p = pos[n.id];
      if (p && Math.hypot(ex - p.x, ey - p.y) < starRadius(n) + 7) return n;
    }
    return null;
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

  function moveTip(n, clientX, clientY) {
    if (!tip) return;
    if (n) {
      if (!ensureTipParts()) return;
      tipTitle.textContent = n.name;
      tipMeta.textContent = `${typeName(n.type)} \u00b7 ${fmt(degree[n.id] || 0)} links`;
      tip.style.display = "block";
      const box = canvas.parentElement.getBoundingClientRect();
      tip.style.left = Math.min(box.width - 70, Math.max(70, clientX - box.left)) + "px";
      tip.style.top = Math.max(34, clientY - box.top) + "px";
    } else {
      tip.style.display = "none";
    }
  }

  function zoomG(f) {
    sc = Math.max(0.25, Math.min(5, sc * f));
    userMoved = true;
    stats();
    redraw();
  }

  function centerG() {
    fitView();
  }

  function relayout() {
    initLayout();
    settled = false;
    tickN = 0;
    userMoved = false;
    fitPending = true;
    wake();
  }

  function onPointerDown(e) {
    if (e.button !== 0 && e.pointerType === "mouse") return;
    dragging = true;
    mx0 = e.clientX;
    my0 = e.clientY;
    userMoved = true;
    canvas.classList.add("dragging");
    canvas.setPointerCapture?.(e.pointerId);
  }

  function onPointerMove(e) {
    if (dragging) {
      vx += e.clientX - mx0;
      vy += e.clientY - my0;
      mx0 = e.clientX;
      my0 = e.clientY;
      stats();
      drawGraph();
      return;
    }
    if (e.pointerType !== "mouse") return;
    if (hoverRaf) return;
    hoverRaf = requestAnimationFrame(() => {
      hoverRaf = 0;
      const found = nodeAt(e.clientX, e.clientY);
      if ((found ? found.id : null) !== hoverId) {
        hoverId = found ? found.id : null;
        canvas.style.cursor = found ? "pointer" : "grab";
        if (settled) drawGraph();
      }
      moveTip(found, e.clientX, e.clientY);
    });
  }

  function endDrag() {
    dragging = false;
    canvas.classList.remove("dragging");
  }

  function onWheel(e) {
    e.preventDefault();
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
    const n = nodeAt(e.clientX, e.clientY);
    if (n) {
      selectNode(n);
      return;
    }
    selId = null;
    onSelect?.(null);
    if (settled) drawGraph();
  }

  function onKeyDown(e) {
    const step = e.shiftKey ? 60 : 24;
    if (e.key === "ArrowLeft") {
      vx += step;
      userMoved = true;
      stats();
      redraw();
      e.preventDefault();
      return;
    }
    if (e.key === "ArrowRight") {
      vx -= step;
      userMoved = true;
      stats();
      redraw();
      e.preventDefault();
      return;
    }
    if (e.key === "ArrowUp") {
      vy += step;
      userMoved = true;
      stats();
      redraw();
      e.preventDefault();
      return;
    }
    if (e.key === "ArrowDown") {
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
    if (hoverId) return;
    const best = bestVisibleNode();
    if (best) {
      hoverId = best.id;
      announceStar(best);
      if (settled) drawGraph();
    }
  }

  function onBlur() {
    if (tip) tip.style.display = "none";
    if (hoverId) {
      hoverId = null;
      if (settled) drawGraph();
    }
  }

  const resizeObserver = new ResizeObserver(() => {
    if (!settled) return;
    if (!userMoved) fitView();
    else drawGraph();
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
    canvas.style.cursor = "grab";
  }

  function setGraph(d) {
    graph = {
      nodes: Array.isArray(d?.nodes) ? d.nodes : [],
      edges: Array.isArray(d?.edges) ? d.edges : [],
    };
    degree = {};
    graph.edges.forEach((e) => {
      degree[e.source] = (degree[e.source] || 0) + 1;
      degree[e.target] = (degree[e.target] || 0) + 1;
    });
    degreeMax = Math.max(1, ...Object.values(degree));
    phases = graph.nodes.map((_, i) => i * 2.399963);
    hidden.clear();
    selId = null;
    hoverId = null;
    initLayout();
    settled = false;
    tickN = 0;
    userMoved = false;
    fitPending = true;
    if (!animId) animId = requestAnimationFrame(tickGraph);
    stats();
  }

  function setHiddenTypes(types) {
    hidden.clear();
    (types || []).forEach((t) => hidden.add(t));
    stats();
    drawGraph();
  }

  function destroy() {
    destroyed = true;
    if (animId) cancelAnimationFrame(animId);
    if (hoverRaf) cancelAnimationFrame(hoverRaf);
    animId = null;
    resizeObserver.disconnect();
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
  }

  setupCanvas();

  return {
    setGraph,
    setHiddenTypes,
    setSelected: setSelected,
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
