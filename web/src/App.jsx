import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useStore } from "./store.js";
import { fmt, ago, fileName, typeName } from "./format.js";
import {
  TAB_ORDER,
  addRepo,
  analyzePatch,
  applyPatch,
  applyProviderDefaults,
  boot,
  centerChart,
  closeAddModal,
  closePalette,
  closeProviderModal,
  collapseAll,
  contextQueryChanged,
  dismissToast,
  findPath,
  fitChart,
  loadDiff,
  loadEvents,
  movePalette,
  openAddModal,
  openContextFile,
  openPalette,
  openProviderModal,
  paletteItems,
  relayoutChart,
  reviewProposal,
  runAgent,
  runContextQuery,
  saveProviderConfig,
  selectRepo,
  setAgentReply,
  setExplorerFilter,
  setPaletteIndex,
  setPaletteQuery,
  setPatchText,
  setPathTarget,
  setProviderField,
  showTab,
  stopAgent,
  testProviderConnection,
  toggleDir,
  toggleLegendType,
  toggleTheme,
  runExampleQuery,
  zoomChart,
  activateTreeRow,
  attachChart,
  removeCurrentRepo,
  replayJournal,
  runPaletteItem,
  setTreeFocus,
  selectNodeById,
  toast,
  trapFocus,
  openDialog,
} from "./controllers.js";
import { promptForToken } from "./api.js";

// ── Icons ──────────────────────────────────────────────────────────────
const SYMBOLS = {
  "i-plus": <path d="M12 5.5v13M5.5 12h13" />,
  "i-search": (
    <>
      <circle cx="10.5" cy="10.5" r="6.5" />
      <path d="M15.2 15.2L21 21" />
      <path d="M10.5 6.7v2.1M6.7 10.5h2.1" strokeOpacity=".55" strokeWidth="1.3" />
    </>
  ),
  "i-moon": (
    <>
      <path d="M19.6 15.2A8 8 0 1 1 10.3 4.1a8.4 8.4 0 0 0 9.3 11.1z" />
      <path d="M20 3.6v2.2M18.9 4.7h2.2" strokeOpacity=".55" strokeWidth="1.3" />
    </>
  ),
  "i-collapse": (
    <>
      <path d="M4 5.5h16M4 18.5h16" />
      <path d="M9.5 9.5L6.5 12l3 2.5M14.5 9.5l3 2.5-3 2.5" />
    </>
  ),
  "i-fit": (
    <path d="M9 4H6a2 2 0 0 0-2 2v3M15 4h3a2 2 0 0 1 2 2v3M20 15v3a2 2 0 0 1-2 2h-3M4 15v3a2 2 0 0 0 2 2h3" />
  ),
  "i-center": (
    <>
      <circle cx="12" cy="12" r="6.5" />
      <circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none" />
      <path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3" strokeOpacity=".55" strokeWidth="1.3" />
    </>
  ),
  "i-grid": (
    <>
      <rect x="3.5" y="3.5" width="6.5" height="6.5" rx="1.6" />
      <rect x="14" y="3.5" width="6.5" height="6.5" rx="1.6" />
      <rect x="3.5" y="14" width="6.5" height="6.5" rx="1.6" />
      <rect x="14" y="14" width="6.5" height="6.5" rx="1.6" />
    </>
  ),
  "i-zoom-in": (
    <>
      <circle cx="10.5" cy="10.5" r="6.5" />
      <path d="M15.2 15.2L21 21" />
      <path d="M10.5 7.5v6M7.5 10.5h6" />
    </>
  ),
  "i-zoom-out": (
    <>
      <circle cx="10.5" cy="10.5" r="6.5" />
      <path d="M15.2 15.2L21 21" />
      <path d="M7.5 10.5h6" />
    </>
  ),
  "i-copy": (
    <>
      <rect x="8.5" y="8.5" width="11" height="11" rx="2.2" />
      <path d="M15.5 8.5v-3a2.2 2.2 0 0 0-2.2-2.2H5.7A2.2 2.2 0 0 0 3.5 5.5v7.6a2.2 2.2 0 0 0 2.2 2.2h2.8" />
    </>
  ),
  "i-context": (
    <>
      <path d="M4 6.5h16M4 12h10.5M4 17.5h7" />
      <path d="M18.5 8.5v7" strokeOpacity=".55" strokeWidth="1.3" />
    </>
  ),
  "i-monitor": <path d="M3 13h3.2l2-6 3.6 11 2.3-7 1.4 2H21" />,
  "i-patch": (
    <>
      <path d="M13 3.5H7A2.5 2.5 0 0 0 4.5 6v12A2.5 2.5 0 0 0 7 20.5h10a2.5 2.5 0 0 0 2.5-2.5V9.5z" />
      <path d="M13 3.5v6h6" />
      <path d="M8.5 15.2l2.3 2.3 4.7-4.7" />
    </>
  ),
  "i-proposal": (
    <>
      <path d="M12 3l2 5.4 5.4 2-5.4 2-2 5.4-2-5.4-5.4-2 5.4-2z" />
      <circle cx="18.5" cy="18.5" r="1.2" fill="currentColor" stroke="none" />
    </>
  ),
  "i-runtime": (
    <>
      <rect x="3.5" y="5" width="17" height="5.5" rx="1.8" />
      <rect x="3.5" y="13.5" width="17" height="5.5" rx="1.8" />
      <path d="M7 7.75h3.5M7 16.25h3.5" strokeOpacity=".55" strokeWidth="1.3" />
    </>
  ),
  "i-telemetry": (
    <>
      <path d="M4 4.5v15h15.5" />
      <path d="M7.5 14.5l3-3.5 3 2.5 4.5-6" />
      <circle cx="7.5" cy="14.5" r="1.1" fill="currentColor" stroke="none" />
      <circle cx="18" cy="7.5" r="1.1" fill="currentColor" stroke="none" />
    </>
  ),
  "i-signals": (
    <>
      <circle cx="12" cy="12" r="1.7" fill="currentColor" stroke="none" />
      <path d="M8.8 8.8a4.5 4.5 0 0 0 0 6.4M15.2 8.8a4.5 4.5 0 0 1 0 6.4" />
      <path
        d="M5.8 5.8a8.8 8.8 0 0 0 0 12.4M18.2 5.8a8.8 8.8 0 0 1 0 12.4"
        strokeOpacity=".55"
        strokeWidth="1.3"
      />
    </>
  ),
  "i-close": <path d="M6.5 6.5l11 11M17.5 6.5l-11 11" />,
  "i-cube": (
    <>
      <path d="M12 3.2l7.8 4.4v8.8L12 20.8l-7.8-4.4V7.6z" />
      <path d="M4.2 7.6L12 12l7.8-4.4M12 12v8.8" />
    </>
  ),
  "i-folder": (
    <path d="M3.5 7.4A2.4 2.4 0 0 1 5.9 5h3.3l2.2 2.6h6.7a2.4 2.4 0 0 1 2.4 2.4v7.6a2.4 2.4 0 0 1-2.4 2.4H5.9a2.4 2.4 0 0 1-2.4-2.4z" />
  ),
  "i-file": (
    <>
      <path d="M6.5 3.5h7L19 9v11.5H6.5z" />
      <path d="M13.5 3.5V9H19" />
    </>
  ),
  "i-caret": <path d="M7.5 9.8l4.5 4.5 4.5-4.5" />,
  "i-alert": (
    <>
      <circle cx="12" cy="12" r="8" />
      <path d="M12 7.5v5.2" />
      <circle cx="12" cy="16.4" r="1" fill="currentColor" stroke="none" />
    </>
  ),
  "i-cube-large": (
    <>
      <path d="M16 4.5l10 5.6v11.2L16 27l-10-5.7V10.1z" />
      <path d="M6 10.1L16 16l10-5.9M16 16v11" />
      <path d="M23.2 6.4l1.4 1.4" strokeOpacity=".55" strokeWidth="1.6" />
    </>
  ),
  "i-alert-large": (
    <>
      <circle cx="16" cy="16" r="10" />
      <path d="M16 10v7" />
      <circle cx="16" cy="22" r="1.3" fill="currentColor" stroke="none" />
    </>
  ),
};

function Icon({ name, className, size }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className={className}
      aria-hidden="true"
      focusable="false"
      style={size ? { width: size, height: size } : undefined}
    >
      <use href={"#" + name} />
    </svg>
  );
}

function Sprite() {
  return (
    <svg
      className="icon-sprite"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      focusable="false"
    >
      {Object.entries(SYMBOLS).map(([id, body]) => (
        <symbol
          key={id}
          id={id}
          viewBox={id === "i-cube-large" || id === "i-alert-large" ? "0 0 32 32" : "0 0 24 24"}
        >
          <g
            fill="none"
            stroke="currentColor"
            strokeWidth={id === "i-cube-large" || id === "i-alert-large" ? 2.1 : 1.7}
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            {body}
          </g>
        </symbol>
      ))}
    </svg>
  );
}

// ── Small helpers ──────────────────────────────────────────────────────
const STREAM_LABEL = {
  live: "live",
  retrying: "retry",
  snapshot: "snapshot",
  offline: "offline",
  paused: "paused",
};

function highlight(text, q) {
  if (!q) return text;
  const at = String(text).toLowerCase().indexOf(q);
  if (at < 0) return text;
  return (
    <>
      {String(text).slice(0, at)}
      <mark>{String(text).slice(at, at + q.length)}</mark>
      {String(text).slice(at + q.length)}
    </>
  );
}

function treePathOf(n) {
  return n.path || n.name;
}

function buildRows(tree, filter, collapsed) {
  const q = filter.trim().toLowerCase();
  const hasMatch = (n) => {
    if (!q) return true;
    if (
      String(n.name || "")
        .toLowerCase()
        .includes(q)
    )
      return true;
    return (n.children || []).some(hasMatch);
  };
  const rows = [];
  const walk = (n, depth) => {
    if (!n) return;
    const kids = (n.children || []).filter(Boolean);
    const isDir = kids.length > 0 || !n.path;
    if (q && !hasMatch(n)) return;
    const path = treePathOf(n);
    const folded = !q && collapsed.includes(path) && kids.length > 0;
    rows.push({ node: n, depth, isDir, path, folded, kids: kids.length });
    if (!folded) kids.forEach((c) => walk(c, depth + 1));
  };
  walk(tree, 0);
  return rows;
}

// ── Top bar ────────────────────────────────────────────────────────────
function Topbar() {
  const s = useStore();
  const repo = s.curRepo;
  const stream = STREAM_LABEL[s.stream] || "idle";
  return (
    <header className="topbar">
      <div className="brand">
        <div className="brand-mark" aria-hidden="true">
          ✦
        </div>
        <div>
          <h1 className="brand-name">
            ASTRA<em>CORE</em>
          </h1>
          <span className="brand-sub">Repository Observatory</span>
        </div>
      </div>
      <div className="repo-select">
        <label htmlFor="repoSelect">Repository</label>
        <select
          id="repoSelect"
          value={repo ? repo.path : ""}
          onChange={(e) => {
            const next = s.repos.find((r) => r.path === e.target.value);
            if (next) selectRepo(next);
          }}
        >
          {s.repos.length ? (
            s.repos.map((r) => (
              <option key={r.path} value={r.path}>
                {r.name} · {fmt(r.nodes)}n/{fmt(r.edges)}e
              </option>
            ))
          ) : (
            <option value="">No repositories yet</option>
          )}
        </select>
      </div>
      <div className="topbar-spacer" />
      <div className="live-pill" id="livePill" data-state={stream} aria-hidden="true">
        <span className="live-dot" />
        <span id="liveLabel">{stream}</span>
      </div>
      <button className="btn btn-primary" onClick={openAddModal}>
        <Icon name="i-plus" />
        Add repository
      </button>
      <button
        className="icon-btn"
        id="paletteBtn"
        title="Search files and commands (Ctrl+K)"
        aria-label="Open search palette"
        aria-haspopup="dialog"
        onClick={() => openPalette()}
      >
        <Icon name="i-search" />
      </button>
      <button
        className="icon-btn"
        id="themeToggle"
        title={s.theme === "light" ? "Switch to dark theme" : "Switch to light theme"}
        aria-label={s.theme === "light" ? "Switch to dark theme" : "Switch to light theme"}
        onClick={toggleTheme}
      >
        <Icon name="i-moon" />
      </button>
      <button className="btn btn-ghost" onClick={openProviderModal}>
        Model settings
      </button>
    </header>
  );
}

// ── Stats ──────────────────────────────────────────────────────────────
function useCountUp(target) {
  const [shown, setShown] = useState(typeof target === "number" ? target : 0);
  const from = useRef(typeof target === "number" ? target : 0);
  const reduced = useRef(false);
  if (!reduced.current && typeof matchMedia === "function") {
    reduced.current = matchMedia("(prefers-reduced-motion: reduce)").matches;
  }
  useEffect(() => {
    if (typeof target !== "number" || !Number.isFinite(target)) return;
    const base = from.current;
    if (base === target) {
      setShown(target);
      return;
    }
    if (reduced.current) {
      from.current = target;
      setShown(target);
      return;
    }
    const start = performance.now();
    const duration = 620;
    let raf = 0;
    const step = (now) => {
      const p = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - p, 3);
      setShown(p === 1 ? target : base + (target - base) * eased);
      if (p < 1) raf = requestAnimationFrame(step);
      else from.current = target;
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [target]);
  return shown;
}

function StatCard({ index, label, value, sub, tone, title, delay }) {
  const numeric = typeof value === "number";
  const counted = useCountUp(numeric ? value : 0);
  return (
    <div className="stat" data-tone={tone} title={title} style={{ "--i": delay }}>
      <div className="stat-top">
        <span className="stat-idx">{index}</span>
        <span className="stat-lbl">{label}</span>
      </div>
      <div className="stat-val">{numeric ? fmt(Math.round(counted)) : value}</div>
      <div className="stat-sub">
        <span className="tick" />
        {sub}
      </div>
    </div>
  );
}

function Stats() {
  const { repos } = useStore();
  const files = repos.reduce((a, x) => a + (x.files || 0), 0);
  const nodes = repos.reduce((a, x) => a + (x.nodes || 0), 0);
  const edges = repos.reduce((a, x) => a + (x.edges || 0), 0);
  const last = repos.length
    ? repos
        .map((r) => r.last_indexed)
        .filter(Boolean)
        .sort()
        .pop()
    : null;
  const warnings = repos.flatMap((r) => (r.warnings || []).map((w) => `${r.name}: ${w}`));
  const failed = repos.filter((r) => r.status === "failed");
  const active = repos.filter((r) => r.status === "active").length;
  const bad = warnings.length + failed.length;
  return (
    <section className="stats" id="metricsRow" aria-label="Overview statistics">
      <StatCard
        index="01"
        label="Repositories"
        value={repos.length}
        sub={`${active} active`}
        delay={0}
      />
      <StatCard index="02" label="Files indexed" value={files} sub="full corpus" delay={1} />
      <StatCard index="03" label="Graph nodes" value={nodes} sub="stars on chart" delay={2} />
      <StatCard index="04" label="Graph edges" value={edges} sub="relations traced" delay={3} />
      <StatCard
        index="05"
        label="Last scan"
        value={last ? ago(last) : "—"}
        sub="incremental, resumable"
        delay={4}
      />
      <StatCard
        index="06"
        label="Index warnings"
        value={bad}
        sub={failed.length ? `${failed.length} repo failed` : "files skipped"}
        tone={bad ? "warn" : undefined}
        title={warnings.slice(0, 20).join("\n")}
        delay={5}
      />
    </section>
  );
}

// ── Explorer ───────────────────────────────────────────────────────────
function Explorer() {
  const s = useStore();
  const { tree, filter, collapsed, focusPath, busy, count, error } = s.explorer;
  const rows = tree ? buildRows(tree, filter, collapsed) : [];
  const current = rows.find((r) => r.path === focusPath)?.path || rows[0]?.path || null;
  const q = filter.trim().toLowerCase();
  const bodyRef = useRef(null);

  const move = (delta) => {
    const items = [...(bodyRef.current?.querySelectorAll(".tree-item") || [])];
    const idx = items.indexOf(document.activeElement);
    const next = items[Math.max(0, Math.min(items.length - 1, idx + delta))];
    if (next) {
      setTreeFocus(next.dataset.path);
      next.tabIndex = 0;
      next.focus();
    }
  };

  const onRowKeyDown = (event, row) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      activateTreeRow(row.path, row.isDir);
      return;
    }
    if (row.isDir && (event.key === "ArrowRight" || event.key === "ArrowLeft")) {
      event.preventDefault();
      const open = !collapsed.includes(row.path);
      if (event.key === "ArrowRight" && !open) toggleDir(row.path);
      if (event.key === "ArrowLeft" && open) toggleDir(row.path);
      return;
    }
    if (event.key === "ArrowDown") {
      event.preventDefault();
      move(1);
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      move(-1);
    }
  };

  return (
    <section className="panel explorer" aria-labelledby="expTitle">
      <div className="panel-head">
        <span className="panel-title">
          <span className="plate-index">01</span>
          <h2 id="expTitle">Explorer</h2>
          <span className="count" id="explorerCount" title={`${fmt(count)} entries`}>
            {fmt(count)}
          </span>
        </span>
        <span className="panel-actions">
          <button
            className="icon-btn"
            id="collapseAll"
            title="Collapse every folder"
            aria-label="Collapse every folder"
            onClick={collapseAll}
          >
            <Icon name="i-collapse" />
          </button>
          <button
            className="btn btn-ghost btn-sm btn-danger"
            onClick={removeCurrentRepo}
            title="Stop indexing this repository and forget it"
          >
            Remove
          </button>
        </span>
      </div>
      <div className="panel-search">
        <Icon name="i-search" />
        <input
          id="explorerFilter"
          type="search"
          placeholder="Filter files and folders…"
          aria-label="Filter files and folders"
          autoComplete="off"
          spellCheck="false"
          value={filter}
          onChange={(e) => setExplorerFilter(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              setExplorerFilter("");
              return;
            }
            if (e.key === "ArrowDown") {
              e.preventDefault();
              const first = bodyRef.current?.querySelector('.tree-item[tabindex="0"]');
              first?.focus();
            }
          }}
        />
      </div>
      <div
        className="panel-body tree"
        id="explorerBody"
        aria-label="Repository files"
        aria-busy={busy ? "true" : "false"}
        role={rows.length ? "tree" : undefined}
        ref={bodyRef}
      >
        {busy && !tree ? (
          <div className="sk-row">
            {Array.from({ length: 9 }, (_, i) => (
              <div className="skeleton" key={i} />
            ))}
          </div>
        ) : error ? (
          <div className="empty">
            <Icon name="i-alert-large" />
            <span>Could not list {s.curRepo?.name || "the repository"}.</span>
            <small>{error}</small>
          </div>
        ) : !tree ? (
          s.repos.length ? (
            <div className="tree-empty">No repository open.</div>
          ) : (
            <div className="empty">
              <Icon name="i-cube-large" />
              <span>No repository open yet.</span>
              <button className="btn btn-primary btn-sm" onClick={openAddModal}>
                Add repository
              </button>
            </div>
          )
        ) : !rows.length ? (
          <div className="tree-empty">No file matches that filter.</div>
        ) : (
          rows.map((row) => {
            const on = !row.isDir && row.path === s.patch.file;
            return (
              <div
                key={row.path}
                className={
                  "tree-item " +
                  (row.isDir ? "dir" : "file") +
                  (row.folded ? " collapsed" : "") +
                  (on ? " selected" : "")
                }
                data-path={row.path}
                data-dir={row.isDir ? "1" : "0"}
                role="treeitem"
                aria-selected={row.isDir ? undefined : on ? "true" : "false"}
                aria-expanded={row.isDir ? (row.kids ? String(!row.folded) : "false") : undefined}
                tabIndex={row.path === current ? 0 : -1}
                style={{ paddingLeft: Math.max(4, 8 + row.depth * 14) }}
                title={row.path}
                onClick={() => activateTreeRow(row.path, row.isDir)}
                onKeyDown={(e) => onRowKeyDown(e, row)}
                onFocus={() => setTreeFocus(row.path)}
              >
                {row.isDir ? (
                  row.kids ? (
                    <Icon name="i-caret" className="caret" />
                  ) : (
                    <span className="caret" />
                  )
                ) : (
                  <Icon name="i-file" className="glyph" />
                )}
                {row.isDir && <Icon name="i-folder" className="glyph" />}
                <span className="name">{highlight(String(row.node.name || row.path), q)}</span>
                {row.isDir && row.kids > 0 && <span className="badge">{row.kids}</span>}
              </div>
            );
          })
        )}
      </div>
    </section>
  );
}

// ── Chart ──────────────────────────────────────────────────────────────
function ChartPanel() {
  const s = useStore();
  const canvasRef = useRef(null);
  const tipRef = useRef(null);
  const announceRef = useRef(null);

  useEffect(
    () =>
      attachChart({
        canvas: canvasRef.current,
        tip: tipRef.current,
        announce: announceRef.current,
      }),
    [],
  );

  const stats = s.graphStats;
  const hidden = s.hiddenTypes;
  const repo = s.curRepo;
  const hud = !repo ? "no repository" : !(s.graphNodes || []).length ? "building the chart…" : null;

  return (
    <section className="panel graph" aria-labelledby="graphTitle">
      <div className="panel-head">
        <span className="panel-title">
          <span className="plate-index">02</span>
          <h2 id="graphTitle">Star Chart</h2>
          <span className="count" id="chartCount">
            {s.chartCount || ""}
          </span>
        </span>
        <span className="panel-actions">
          <button
            className="icon-btn"
            id="fitBtn"
            title="Fit all stars in view"
            aria-label="Fit all stars in view"
            onClick={fitChart}
          >
            <Icon name="i-fit" />
          </button>
          <button
            className="icon-btn"
            title="Center and reset zoom"
            onClick={centerChart}
            aria-label="Center and reset zoom"
          >
            <Icon name="i-center" />
          </button>
          <button
            className="icon-btn"
            title="Re-run the layout"
            onClick={relayoutChart}
            aria-label="Re-run the layout"
          >
            <Icon name="i-grid" />
          </button>
        </span>
      </div>
      <div className="chart-wrap">
        <canvas
          id="gCanvas"
          ref={canvasRef}
          tabIndex={0}
          role="img"
          aria-label="Knowledge graph star chart. N and P step through stars and read each one out; Enter inspects the selected star; arrow keys pan; plus and minus zoom; 0 fits the view."
        />
        <div className="chart-hud" id="chartHud">
          {hud || (
            <>
              <b>{repo.name}</b>
              <span className="hud-sep" />
              <span>{fmt(stats.shown)} stars shown</span>
              <span className="hud-extra">
                <span className="hud-sep" />
                <span>{fmt(stats.links)} links</span>
                <span className="hud-sep" />
                <span>{stats.zoom}%</span>
              </span>
            </>
          )}
        </div>
        <div className="chart-controls">
          <button className="zoom-btn" onClick={() => zoomChart(1.3)} aria-label="Zoom in">
            <Icon name="i-zoom-in" />
          </button>
          <button className="zoom-btn" onClick={() => zoomChart(0.72)} aria-label="Zoom out">
            <Icon name="i-zoom-out" />
          </button>
        </div>
        <div
          className="chart-legend"
          id="graphLegend"
          role="group"
          aria-label="Filter star types"
          hidden={!s.legendTypes.length}
        >
          {s.legendTypes.map((type) => {
            const on = !hidden.includes(type);
            return (
              <button
                key={type}
                className="legend-item"
                type="button"
                data-type={type}
                aria-pressed={on}
                title={`${on ? "Hide" : "Show"} ${type} stars`}
                onClick={() => toggleLegendType(type)}
              >
                <span
                  className="legend-dot"
                  style={{ background: s.typeColors?.[type] || "#8891b8" }}
                />
                {type}
              </button>
            );
          })}
        </div>
        <div className="chart-tip" id="chartTip" role="status" aria-live="off" ref={tipRef} />
        <div
          className="sr-only"
          id="chartAnnounce"
          role="status"
          aria-live="polite"
          ref={announceRef}
        />
      </div>
    </section>
  );
}

// ── Inspector ──────────────────────────────────────────────────────────
function Inspector() {
  const s = useStore();
  const { node, details, impact, pathTarget, pathResult, pipeline } = s.inspector;
  const graphNodes = s.graphNodes || [];
  return (
    <section className="panel inspector" aria-labelledby="inspTitle">
      <div className="panel-head">
        <span className="panel-title">
          <span className="plate-index">03</span>
          <h2 id="inspTitle">Inspector</h2>
        </span>
        <span className="panel-actions">
          <button
            className="icon-btn"
            id="copyNodeBtn"
            title="Copy node identifier"
            aria-label="Copy node identifier"
            hidden={!node}
            onClick={() =>
              node &&
              navigator.clipboard
                ?.writeText(String(node.id))
                .then(() => toast("Node ID copied"))
                .catch(() => toast("The browser blocked clipboard access", true))
            }
          >
            <Icon name="i-copy" />
          </button>
        </span>
      </div>
      <div className="panel-body" id="execBody" tabIndex={0} aria-label="Pipeline journal">
        {node ? (
          <>
            <div className="inspector-kpis">
              <div className="kpi">
                <div className="kpi-lbl">Links out</div>
                <div className="kpi-val" id="depCount">
                  {details ? fmt(details.dependency_count) : "…"}
                </div>
              </div>
              <div className="kpi">
                <div className="kpi-lbl">Links in</div>
                <div className="kpi-val" id="depOnCount">
                  {details ? fmt(details.dependent_count) : "…"}
                </div>
              </div>
            </div>
            <div className="detail-row">
              <span className="detail-lbl">Type</span>
              <span
                className="detail-val"
                style={{ color: s.typeColors?.[typeName(node.type)] || "#8891b8" }}
              >
                {typeName(node.type)}
              </span>
            </div>
            <div className="detail-row">
              <span className="detail-lbl">Name</span>
              <span className="detail-val accent" title={node.name}>
                {node.name}
              </span>
            </div>
            <div className="detail-row">
              <span className="detail-lbl">Node ID</span>
              <span className="detail-val" title={node.id}>
                {String(node.id).length > 30 ? String(node.id).slice(0, 29) + "…" : node.id}
              </span>
            </div>
            <div className="detail-row">
              <span className="detail-lbl">Repository</span>
              <span className="detail-val">{s.curRepo?.name || "—"}</span>
            </div>
            {details && (
              <>
                <div className="detail-block">
                  <span className="detail-lbl">Depends on</span>
                  <br />
                  {details.dependencies?.length ? (
                    details.dependencies.slice(0, 6).map((x) => (
                      <span
                        key={x.id}
                        className="dep-chip clickable"
                        data-node={x.id}
                        title={x.id}
                        onClick={() => selectNodeById(x.id)}
                      >
                        {x.name}
                      </span>
                    ))
                  ) : (
                    <span className="detail-val">none</span>
                  )}
                </div>
                <div className="detail-block">
                  <span className="detail-lbl">Depended on by</span>
                  <br />
                  {details.dependents?.length ? (
                    details.dependents.slice(0, 6).map((x) => (
                      <span
                        key={x.id}
                        className="dep-chip clickable"
                        data-node={x.id}
                        title={x.id}
                        onClick={() => selectNodeById(x.id)}
                      >
                        {x.name}
                      </span>
                    ))
                  ) : (
                    <span className="detail-val">none</span>
                  )}
                </div>
              </>
            )}
            {impact && impact.affected_count ? (
              <div className="detail-block">
                <span className="detail-lbl">
                  Blast radius · {fmt(impact.affected_count)} node(s)
                </span>
                <br />
                {impact.affected.slice(0, 8).map((a) => (
                  <span
                    key={a.id}
                    className="dep-chip clickable"
                    data-node={a.id}
                    title={a.id}
                    style={{
                      color: "var(--amber)",
                      borderColor: "color-mix(in srgb,var(--amber) 30%,transparent)",
                      background: "color-mix(in srgb,var(--amber) 10%,transparent)",
                    }}
                    onClick={() => selectNodeById(a.id)}
                  >
                    {a.name}
                  </span>
                ))}
              </div>
            ) : null}
            <div className="detail-block">
              <label className="detail-lbl" htmlFor="pathTarget">
                Import path from this node
              </label>
              <div style={{ display: "flex", gap: 6, marginTop: 6 }}>
                <select
                  id="pathTarget"
                  className="form-input"
                  style={{ padding: "6px 8px", fontSize: 12 }}
                  value={pathTarget}
                  onChange={(e) => setPathTarget(e.target.value)}
                >
                  <option value="">choose a target…</option>
                  {graphNodes
                    .filter((x) => x.id !== node.id)
                    .slice(0, 60)
                    .map((x) => (
                      <option key={x.id} value={x.id}>
                        {x.name || x.id}
                      </option>
                    ))}
                </select>
                <button className="btn btn-ghost btn-sm" onClick={() => findPath(pathTarget)}>
                  Find
                </button>
              </div>
              <div id="pathResult">
                {pathResult ? (
                  <div
                    className="patch-meta"
                    style={{ color: pathResult.empty ? "var(--mute)" : undefined }}
                  >
                    {pathResult.hops.map((h, i) => (
                      <span key={i}>
                        {i > 0 && (
                          <>
                            {" "}
                            <b>→</b>{" "}
                          </>
                        )}
                        {h}
                      </span>
                    ))}
                  </div>
                ) : null}
              </div>
            </div>
          </>
        ) : pipeline && !pipeline.error ? (
          <>
            <div className="detail-row">
              <span className="detail-lbl">Repository</span>
              <span className="detail-val accent">{pipeline.repo}</span>
            </div>
            <div className="detail-row">
              <span className="detail-lbl">Pipeline</span>
              <span className="detail-val ok">{pipeline.status}</span>
            </div>
            <div className="detail-row">
              <span className="detail-lbl">Files</span>
              <span className="detail-val">{fmt(pipeline.files)}</span>
            </div>
            <div className="detail-row">
              <span className="detail-lbl">Nodes</span>
              <span className="detail-val">{fmt(pipeline.nodes)}</span>
            </div>
            <div className="detail-row">
              <span className="detail-lbl">Edges</span>
              <span className="detail-val">{fmt(pipeline.edges)}</span>
            </div>
            <div className="detail-row">
              <span className="detail-lbl">Last indexed</span>
              <span className="detail-val">{ago(pipeline.last_indexed)}</span>
            </div>
            <div className="detail-block">
              <span className="detail-lbl">Tip</span>
              <br />
              <span className="hint">
                Click any star to see its links, blast radius and a path to another node.
              </span>
            </div>
          </>
        ) : pipeline?.error ? (
          <div className="empty">
            Could not read pipeline state.
            <br />
            <small>{pipeline.error}</small>
          </div>
        ) : (
          <div className="empty">
            {s.curRepo ? "Pick a star to inspect it." : "Add a repository to see pipeline state."}
          </div>
        )}
      </div>
    </section>
  );
}

// ── Dock panes ─────────────────────────────────────────────────────────
function ContextPane() {
  const s = useStore();
  const ctx = s.context;
  const inputRef = useRef(null);
  return (
    <section
      className={"dock-pane" + (s.activeTab === "context" ? " is-active" : "")}
      id="tab-context"
      role="tabpanel"
      aria-labelledby="tabbtn-context"
      tabIndex={0}
      hidden={s.activeTab !== "context"}
    >
      <div className="ctx-bar">
        <div className="field">
          <Icon name="i-search" />
          <input
            id="ctxQuery"
            type="search"
            placeholder="Ask the repo — e.g. how does import resolution work?"
            aria-label="Context query"
            autoComplete="off"
            ref={inputRef}
            value={ctx.query}
            onChange={(e) => contextQueryChanged(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                runContextQuery();
              }
              if (e.key === "Escape") {
                contextQueryChanged("");
                runContextQuery();
              }
            }}
          />
        </div>
        <button className="btn btn-primary btn-sm" id="ctxRun" onClick={runContextQuery}>
          Build context
        </button>
        <button
          className="btn btn-ghost btn-sm"
          onClick={runAgent}
          title="Send the query to the configured model and review its proposal"
        >
          AI review
        </button>
      </div>
      <div className="ctx-stats" id="ctxStats" style={ctx.stats ? undefined : { display: "none" }}>
        {ctx.stats && (
          <>
            <div
              className="ctx-stat"
              title="Estimated prompt tokens for the whole pack. The budget is the cap the pack was built against, not a claim about its size."
            >
              <div className="ctx-stat-lbl">
                Est. tokens
                {ctx.stats.truncated && (
                  <span
                    title="The pack exceeded its budget, so lower-ranked content was dropped."
                    style={{ color: "var(--amber)" }}
                  >
                    {" "}
                    (trimmed)
                  </span>
                )}
              </div>
              <div className="ctx-stat-val">
                {fmt(ctx.stats.tokens)}
                {ctx.stats.budget ? (
                  <span style={{ fontSize: 11, color: "var(--dim)", fontWeight: 400 }}>
                    {" "}
                    / {fmt(ctx.stats.budget)}
                  </span>
                ) : null}
              </div>
            </div>
            <div className="ctx-stat">
              <div className="ctx-stat-lbl">Nodes</div>
              <div className="ctx-stat-val">{fmt(ctx.stats.nodes)}</div>
            </div>
            <div className="ctx-stat">
              <div className="ctx-stat-lbl">Edges</div>
              <div className="ctx-stat-val">{fmt(ctx.stats.edges)}</div>
            </div>
            <div className="ctx-stat" title="Mean relevance of the files in the pack, 0 to 1.">
              <div className="ctx-stat-lbl">Confidence</div>
              <div className="ctx-stat-val">{Number(ctx.stats.score ?? 0).toFixed(2)}</div>
            </div>
          </>
        )}
      </div>
      <div className="ctx-files" id="ctxFiles" aria-busy={ctx.loading ? "true" : "false"}>
        {ctx.loading ? (
          <div className="sk-row">
            {Array.from({ length: 5 }, (_, i) => (
              <div className="skeleton" key={i} />
            ))}
          </div>
        ) : ctx.error ? (
          <div className="empty">
            Context request failed.
            <br />
            <small>{ctx.error}</small>
          </div>
        ) : ctx.files.length ? (
          ctx.files.map((f, i) => (
            <button
              key={f.id}
              type="button"
              className="topfile"
              style={{ "--row": i }}
              data-file={f.path}
              data-node={f.id}
              title={`Open ${f.path || f.name} in the patch panel — relevance ${f.rel}`}
              onClick={() => openContextFile(f.path)}
            >
              <span className="tf-name" title={f.path || f.name}>
                {f.name}
              </span>
              <span className="tf-bar">
                <span
                  className="tf-fill"
                  style={{ width: `${f.pct}%`, background: f.color, display: "block" }}
                />
              </span>
              <span className="tf-score" style={{ color: f.color }}>
                {f.pct}%
              </span>
            </button>
          ))
        ) : !ctx.empty ? (
          <div className="empty">No matching files — try a filename or a symbol from the repo.</div>
        ) : (
          <div className="ctx-empty">
            <div className="ctx-empty-icon" aria-hidden="true">
              <Icon name="i-context" />
            </div>
            <h3>Ask the index a question</h3>
            <p>
              A context pack lists the files the answer was built from, with the token cost, the
              node count and a confidence score.
            </p>
            <div className="ctx-chips">
              <button
                type="button"
                className="chip"
                data-q="how does patch apply validate an anchor"
                onClick={() => runExampleQuery("how does patch apply validate an anchor")}
              >
                patch apply
              </button>
              <button
                type="button"
                className="chip"
                data-q="how does import resolution work"
                onClick={() => runExampleQuery("how does import resolution work")}
              >
                import resolution
              </button>
              <button
                type="button"
                className="chip"
                data-q="where is the execution journal recorded"
                onClick={() => runExampleQuery("where is the execution journal recorded")}
              >
                execution journal
              </button>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}

function MonitorPane() {
  const s = useStore();
  const m = s.monitor;
  return (
    <section
      className={s.activeTab === "monitor" ? "dock-pane is-active" : "dock-pane"}
      id="tab-monitor"
      role="tabpanel"
      aria-labelledby="tabbtn-monitor"
      tabIndex={0}
      hidden={s.activeTab !== "monitor"}
    >
      <div className="pane-split three">
        <div className="pane-col">
          <div className="pane-head">
            <h3>Steps</h3>
            <span className="spacer" />
            <span
              id="monitorStatus"
              className="pill"
              style={{
                color:
                  m.tone === "ok"
                    ? "var(--green)"
                    : m.tone === "bad"
                      ? "var(--red)"
                      : m.tone === "warn"
                        ? "var(--amber)"
                        : undefined,
              }}
            >
              {m.status}
            </span>
            <button
              className="btn btn-ghost btn-sm"
              onClick={replayJournal}
              title="Replay the execution journal through the recorded handlers"
            >
              Replay
            </button>
          </div>
          <div className="scroll">
            <table className="step-table">
              <thead>
                <tr>
                  <th scope="col">Step</th>
                  <th scope="col">Source</th>
                </tr>
              </thead>
              <tbody id="stepsBody">
                {m.steps.length ? (
                  m.steps.map((step, i) => (
                    <tr key={i}>
                      <td>
                        <span className={`step-dot ${step.run ? "run" : "done"}`} />
                        {step.type}
                      </td>
                      <td>{step.source}</td>
                    </tr>
                  ))
                ) : (
                  <tr className="step-empty">
                    <td colSpan={2} className="tree-empty">
                      No steps yet — an index or patch run fills this.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
        <div className="pane-col">
          <div className="pane-head">
            <h3>Timeline</h3>
          </div>
          <div className="scroll" id="timelineBody">
            {m.timeline.length ? (
              m.timeline.map((e, i) => (
                <div className="patch-meta" key={i}>
                  <b>{e.event}</b> · {e.source || ""}
                  {e.detail
                    ? " · " +
                      (typeof e.detail === "string"
                        ? e.detail
                        : JSON.stringify(e.detail).slice(0, 80))
                    : ""}
                </div>
              ))
            ) : (
              <div className="empty">No events yet.</div>
            )}
          </div>
        </div>
        <div className="pane-col">
          <div className="pane-head">
            <h3>Journal</h3>
          </div>
          <div className="scroll" id="journalBody">
            {m.journal.length ? (
              m.journal.map((e, i) => (
                <div className="patch-meta" key={i}>
                  <b>#{fmt(e.sequence)}</b> {e.type || ""}
                  {e.data && Object.keys(e.data).length
                    ? " · " + JSON.stringify(e.data).slice(0, 80)
                    : ""}
                </div>
              ))
            ) : (
              <div className="empty">No journal entries yet.</div>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}

function PatchPane() {
  const s = useStore();
  const p = s.patch;
  const visibleLines = p.lines.slice(0, 140);
  return (
    <section
      className={s.activeTab === "patch" ? "dock-pane is-active" : "dock-pane"}
      id="tab-patch"
      role="tabpanel"
      aria-labelledby="tabbtn-patch"
      tabIndex={0}
      hidden={s.activeTab !== "patch"}
    >
      <div className="scroll" id="patchBody" aria-busy={p.loading ? "true" : "false"}>
        {p.loading ? (
          <div className="empty">Loading {fileName(p.file)}…</div>
        ) : p.error ? (
          <div className="empty">
            Could not load this file.
            <br />
            <small>{p.error}</small>
          </div>
        ) : !p.file ? (
          <div className="empty">Open a file in the Explorer to review it.</div>
        ) : p.message ? (
          <div className="empty">{p.message}</div>
        ) : (
          <>
            <div className="patch-meta">
              {fileName(p.file)} · {fmt(p.total)} lines
            </div>
            <div className="diff-block">
              {visibleLines.map((l, i) => {
                const kind = l.type === "add" ? "add" : l.type === "del" ? "del" : "ctx";
                return (
                  <div className={`diff-${kind}`} key={i}>
                    <span className="diff-line-num">{l.num}</span>
                    <span className={`diff-${kind}`}>{l.text || " "}</span>
                  </div>
                );
              })}
            </div>
            <label className="patch-lbl" htmlFor="patchOld">
              Find
            </label>
            <textarea
              id="patchOld"
              className="patch-ta"
              rows={3}
              placeholder="the exact text to replace"
              value={p.oldText}
              onChange={(e) => setPatchText("oldText", e.target.value)}
            />
            <label className="patch-lbl" htmlFor="patchNew">
              Replace with
            </label>
            <textarea
              id="patchNew"
              className="patch-ta"
              rows={3}
              placeholder="leave empty to delete"
              value={p.newText}
              onChange={(e) => setPatchText("newText", e.target.value)}
            />
            <div id="patchAnalysis">
              {p.analysis ? (
                <>
                  <div
                    className={`patch-risk ${p.analysis.risk_level === "high" ? "is-high" : "is-low"}`}
                  >
                    <span>
                      risk <b>{p.analysis.risk_level || "low"}</b>
                    </span>
                    <span>score {fmt(p.analysis.risk_score)}</span>
                    <span>confidence {Number(p.analysis.confidence ?? 0).toFixed(2)}</span>
                    <span>{fmt(p.analysis.dependency_impact?.downstream ?? 0)} dependents</span>
                  </div>
                  <div className="patch-meta">
                    added {(p.analysis.ast_diff?.added_symbols || []).join(", ") || "none"}
                  </div>
                  <div className="patch-meta">
                    removed {(p.analysis.ast_diff?.removed_symbols || []).join(", ") || "none"}
                  </div>
                  <div className="patch-meta">
                    modified {(p.analysis.ast_diff?.modified_symbols || []).join(", ") || "none"}
                  </div>
                </>
              ) : p.analysisError ? (
                <div className="patch-meta" style={{ color: "var(--amber)" }}>
                  {p.analysisError}
                </div>
              ) : null}
            </div>
            <div className="patch-actions">
              <button className="btn btn-ghost btn-sm" onClick={analyzePatch}>
                Analyse
              </button>
              <button
                className="btn btn-primary btn-sm"
                id="patchApplyBtn"
                disabled={p.applyDisabled}
                title="Analyse first — the risk score is what you are approving"
                onClick={applyPatch}
              >
                Apply patch
              </button>
              <button className="btn btn-ghost btn-sm" onClick={() => loadDiff(p.file)}>
                Refresh
              </button>
            </div>
          </>
        )}
      </div>
    </section>
  );
}

function ProposalPane() {
  const s = useStore();
  const agent = s.agent;
  return (
    <section
      className={s.activeTab === "proposal" ? "dock-pane is-active" : "dock-pane"}
      id="tab-proposal"
      role="tabpanel"
      aria-labelledby="tabbtn-proposal"
      tabIndex={0}
      hidden={s.activeTab !== "proposal"}
    >
      <div className="pane-split">
        <div className="pane-col">
          <div className="pane-head">
            <h3>Model reply (JSON)</h3>
            <span className="spacer" />
            <span className="hint">review only · writes nothing</span>
          </div>
          <textarea
            id="agentReply"
            className="patch-ta grow"
            rows={4}
            placeholder={
              '{"edits":[{"path":"pkg/billing.py","old_text":"...","new_text":"...","reason":"..."}]}'
            }
            value={s.agentReply}
            onChange={(e) => setAgentReply(e.target.value)}
          />
          <div className="patch-actions">
            <button className="btn btn-primary btn-sm" onClick={reviewProposal}>
              Review proposal
            </button>
          </div>
        </div>
        <div className="pane-col">
          <div className="pane-head">
            <h3>Review</h3>
          </div>
          <div className="scroll" id="agentResult">
            {agent ? (
              agent.review ? (
                <Review result={agent.review} />
              ) : agent.running ? (
                <div className="agent-live">
                  <div className="agent-live-head">
                    <span id="agentPhase">{agent.phase || "Building context…"}</span>
                    <button className="btn btn-ghost btn-sm" type="button" onClick={stopAgent}>
                      Stop
                    </button>
                  </div>
                  <pre
                    className="code-block agent-reply"
                    id="agentLiveReply"
                    aria-live="polite"
                    aria-busy="true"
                  >
                    {agent.live}
                  </pre>
                </div>
              ) : agent.stopped ? (
                <div className="empty">AI review stopped.</div>
              ) : agent.error ? (
                <>
                  <div className="empty">
                    AI review failed.
                    <br />
                    <small>{agent.error}</small>
                  </div>
                  {agent.live ? <pre className="code-block">{agent.live}</pre> : null}
                </>
              ) : agent.live ? (
                <pre className="code-block">{agent.live}</pre>
              ) : (
                <div className="empty">Paste a model reply to check it against the real files.</div>
              )
            ) : (
              <div className="empty">Paste a model reply to check it against the real files.</div>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}

function Review({ result }) {
  if (result.status !== "reviewed") {
    return (
      <>
        <div className="patch-risk is-high">
          <span>{result.status}</span>
        </div>
        {(result.warnings || []).map((w, i) => (
          <div className="patch-meta" key={i}>
            {w}
          </div>
        ))}
      </>
    );
  }
  const edits = result.edits || [];
  const context = result.context || {};
  return (
    <>
      <div className={`patch-risk ${result.risk === "high" ? "is-high" : "is-low"}`}>
        <span>
          review <b>{result.status}</b>
        </span>
        <span>
          risk <b>{result.risk}</b>
        </span>
        <span>confidence {fmt(Math.round((result.confidence || 0) * 100))}%</span>
        <span>{fmt(edits.length)} edit(s)</span>
        <span>{fmt(result.downstream ?? 0)} dependents</span>
      </div>
      {edits.map((e, i) => (
        <div className="patch-meta" key={i}>
          {e.path} &nbsp; +{fmt(e.added)} −{fmt(e.removed)} ~{fmt(e.modified)}
          {e.reason ? " · " + e.reason : ""}
        </div>
      ))}
      {(result.warnings || []).map((w, i) => (
        <div className="patch-meta" key={i} style={{ color: "var(--amber)" }}>
          {w}
        </div>
      ))}
      <div className="patch-meta">
        {fmt(context.nodes)} context nodes · {fmt(context.tokens)} / {fmt(context.token_budget)}{" "}
        tokens
      </div>
      <div className="patch-meta" style={{ marginTop: ".4rem" }}>
        Nothing was changed on disk. Apply with <code>astra apply</code> after saving the proposal.
      </div>
    </>
  );
}

function RuntimePane() {
  const s = useStore();
  const health = s.runtime.health || {};
  const parsers = s.runtime.parsers || {};
  const langs = parsers.languages || [];
  const exts = parsers.extensions || [];
  const nodes = s.repos.reduce((a, x) => a + (x.nodes || 0), 0);
  const edges = s.repos.reduce((a, x) => a + (x.edges || 0), 0);
  const backends = [...new Set(s.repos.map((x) => x.backend || "duckdb"))].join(", ") || "duckdb";
  const memory = s.runtime.memoryMb || 0;
  const checks = Object.entries(health.components || {});
  return (
    <section
      className={s.activeTab === "runtime" ? "dock-pane is-active" : "dock-pane"}
      id="tab-runtime"
      role="tabpanel"
      aria-labelledby="tabbtn-runtime"
      tabIndex={0}
      hidden={s.activeTab !== "runtime"}
    >
      <div className="mini-grid" id="runtimeGrid">
        <div className="mini-card">
          <div className="mini-title">Graph Store</div>
          <div className="mini-row">
            <span className="mini-lbl">Health</span>
            <span className={`mini-val ${health.status === "healthy" ? "ok" : "warn"}`}>
              {health.status || "unknown"}
            </span>
          </div>
          <div className="mini-row">
            <span className="mini-lbl">Backend</span>
            <span className="mini-val">{backends}</span>
          </div>
          {checks.length > 0 && (
            <div className="mini-row">
              <span className="mini-lbl">Checks</span>
              <span className="mini-val">
                {checks.map(([k, v]) => (
                  <span className="dep-chip" key={k}>
                    {k}: {v && typeof v === "object" ? v.status || JSON.stringify(v) : v}
                  </span>
                ))}
              </span>
            </div>
          )}
        </div>
        <div className="mini-card">
          <div className="mini-title">Storage</div>
          <div className="mini-row">
            <span className="mini-lbl">Nodes</span>
            <span className="mini-val">{fmt(nodes)}</span>
          </div>
          <div className="mini-row">
            <span className="mini-lbl">Edges</span>
            <span className="mini-val">{fmt(edges)}</span>
          </div>
        </div>
        <div className="mini-card">
          <div className="mini-title">Parsers</div>
          <div className="mini-row">
            <span className="mini-lbl">Languages</span>
            <span className="mini-val">{langs.length}</span>
          </div>
          <div className="mini-row">
            <span className="mini-lbl">Extensions</span>
            <span className="mini-val">{exts.length}</span>
          </div>
          <div className="mini-row">
            <span className="mini-lbl">List</span>
            <span className="mini-val" title={langs.join(", ")}>
              {langs.slice(0, 3).join(", ")}
              {langs.length > 3 ? ` +${langs.length - 3}` : ""}
            </span>
          </div>
        </div>
        <div className="mini-card" style={{ gridColumn: "1/-1" }}>
          <div className="mini-title">Process memory</div>
          <div className="mini-row">
            <span className="mini-lbl">RSS</span>
            <span className="mini-val">{(memory / 1024).toFixed(2)} GB</span>
          </div>
          <div className="mem-gauge">
            <div
              className="mem-fill"
              style={{ width: `${Math.min(100, (memory / 16384) * 100)}%` }}
            />
          </div>
        </div>
      </div>
    </section>
  );
}

function Sparkline({ values, color, flat }) {
  const ref = useRef(null);
  useEffect(() => {
    const c = ref.current;
    if (!c) return;
    const dpr = devicePixelRatio || 1;
    const w = c.clientWidth || 100;
    const h = c.clientHeight || 22;
    c.width = w * dpr;
    c.height = h * dpr;
    const x = c.getContext("2d");
    x.setTransform(dpr, 0, 0, dpr, 0, 0);
    x.clearRect(0, 0, w, h);
    if (values.length < 2) return;
    const mn = Math.min(...values);
    const mx = Math.max(...values);
    const range = mx - mn || 1;
    x.beginPath();
    values.forEach((v, i) => {
      const px = (i / (values.length - 1)) * (w - 2) + 1;
      const py = h - 2 - (flat ? 0.6 : (v - mn) / range) * (h - 5);
      if (i) x.lineTo(px, py);
      else x.moveTo(px, py);
    });
    x.strokeStyle = color;
    x.lineWidth = 1.3;
    x.stroke();
  }, [values, color, flat]);
  return <canvas className="perf-canvas" ref={ref} />;
}

function TelemetryPane() {
  const s = useStore();
  const perf = s.perf;
  return (
    <section
      className={s.activeTab === "telemetry" ? "dock-pane is-active" : "dock-pane"}
      id="tab-telemetry"
      role="tabpanel"
      aria-labelledby="tabbtn-telemetry"
      tabIndex={0}
      hidden={s.activeTab !== "telemetry"}
    >
      <div className="perf-grid" id="perfGrid">
        <PerfCard
          label="Parse"
          value={perf.parse.at(-1)}
          suffix="ms"
          color="#63d3ea"
          values={perf.parse}
          digits={1}
        />
        <PerfCard
          label="Graph Query"
          value={perf.query.at(-1)}
          suffix="ms"
          color="#9d7bff"
          values={perf.query}
          digits={1}
        />
        <PerfCard
          label="Context Build"
          value={perf.context.at(-1)}
          suffix="ms"
          color="#d9a84e"
          values={perf.context}
          digits={0}
        />
        <div className="perf-card">
          <div className="perf-title">Uptime Signal</div>
          <div className="perf-val" style={{ color: "var(--green)" }}>
            ● LIVE
          </div>
          <Sparkline values={[1, 1, 1]} color="#5bd692" flat />
        </div>
      </div>
    </section>
  );
}

function PerfCard({ label, value, suffix, color, values, digits }) {
  return (
    <div className="perf-card">
      <div className="perf-title">{label}</div>
      <div className="perf-val">
        {Number(value ?? 0).toFixed(digits)}
        {suffix}
      </div>
      <Sparkline values={values} color={color} />
    </div>
  );
}

function SignalsPane() {
  const s = useStore();
  const events = s.events;
  return (
    <section
      className={s.activeTab === "signals" ? "dock-pane is-active" : "dock-pane"}
      id="tab-signals"
      role="tabpanel"
      aria-labelledby="tabbtn-signals"
      tabIndex={0}
      hidden={s.activeTab !== "signals"}
    >
      <div className="scroll" id="eventsBody">
        {events.length && events[0]?.error ? (
          <div className="empty">
            Could not read the signal log.
            <br />
            <small>{events[0].error}</small>
            <button className="btn btn-ghost btn-sm" onClick={loadEvents}>
              Retry
            </button>
          </div>
        ) : events.length ? (
          <div className="events-list">
            {events.map((e, i) => (
              <div className="event-item" key={i}>
                <span className="event-time">{e.time}</span>
                <span className="event-type">{e.type}</span>
                <span className="event-desc">{e.desc}</span>
              </div>
            ))}
          </div>
        ) : (
          <div className="empty">Waiting for events…</div>
        )}
      </div>
    </section>
  );
}

// ── Dock shell ─────────────────────────────────────────────────────────
function Dock() {
  const s = useStore();
  const badges = s.activeTab !== "signals" && s.events.some((e) => e.live);
  const hints = {
    context: s.curRepo ? "pack budget 8,000 tokens" : "",
    patch: s.patch.file ? fileName(s.patch.file) : "no file selected",
    proposal: "review only · nothing is written",
    monitor: "live runtime events",
    runtime: s.curRepo ? `${fmt(s.curRepo.nodes || 0)} nodes indexed` : "",
    telemetry: "last 24 samples",
    signals: "newest first",
  };
  const containerRef = useRef(null);
  return (
    <section className="dock" aria-label="Workspace panels">
      <div className="dock-bar">
        <div
          className="dock-tabs"
          role="tablist"
          aria-label="Workspace panels"
          ref={containerRef}
          onKeyDown={(e) => {
            const buttons = [...(containerRef.current?.querySelectorAll(".dock-tab") || [])];
            const i = buttons.indexOf(document.activeElement);
            let next = null;
            if (e.key === "ArrowRight") next = (i + 1) % buttons.length;
            else if (e.key === "ArrowLeft") next = (i - 1 + buttons.length) % buttons.length;
            else if (e.key === "Home") next = 0;
            else if (e.key === "End") next = buttons.length - 1;
            if (next === null) return;
            e.preventDefault();
            buttons[next].focus();
            showTab(buttons[next].dataset.tab);
          }}
        >
          {TAB_ORDER.map((slug) => {
            const on = s.activeTab === slug;
            return (
              <button
                key={slug}
                className={
                  "dock-tab" +
                  (on ? " is-active" : "") +
                  (slug === "signals" && badges ? " has-new" : "")
                }
                role="tab"
                id={`tabbtn-${slug}`}
                aria-controls={`tab-${slug}`}
                aria-selected={on ? "true" : "false"}
                data-tab={slug}
                tabIndex={on ? 0 : -1}
                onClick={() => showTab(slug)}
              >
                <Icon name={`i-${slug}`} />
                {TAB_LABEL_TEXT[slug]}
                <span className="tab-badge" aria-hidden="true" />
              </button>
            );
          })}
        </div>
        <div className="dock-meta" id="dockMeta">
          {hints[s.activeTab] || ""}
        </div>
      </div>
      <div className="dock-panes">
        <ContextPane />
        <MonitorPane />
        <PatchPane />
        <ProposalPane />
        <RuntimePane />
        <TelemetryPane />
        <SignalsPane />
      </div>
    </section>
  );
}

const TAB_LABEL_TEXT = {
  context: "Context",
  monitor: "Monitor",
  patch: "Patch review",
  proposal: "Proposal",
  runtime: "Runtime",
  telemetry: "Telemetry",
  signals: "Signals",
};

// ── Footer ─────────────────────────────────────────────────────────────
function Footer() {
  const s = useStore();
  const health = s.runtime.health || {};
  const stream = s.stream;
  return (
    <footer className="statusbar">
      <span className="live">
        <span
          className={`dot ${health.status === "healthy" ? "ok" : health.status ? "warn" : ""}`}
          id="footHealthDot"
        />
        <span id="footHealth">{health.status ? "runtime " + health.status : "connecting…"}</span>
      </span>
      <span className="sep" aria-hidden="true" />
      <span id="footRepo">{s.curRepo ? s.curRepo.name : "no repository"}</span>
      <span className="sep" aria-hidden="true" />
      <span id="footGraph">
        {s.curRepo
          ? `${fmt(s.curRepo.nodes || 0)} nodes · ${fmt(s.curRepo.edges || 0)} edges`
          : "graph idle"}
      </span>
      <span className="foot-right">
        <span
          id="footStream"
          style={{
            color:
              stream === "live"
                ? "var(--green)"
                : stream === "retrying"
                  ? "var(--amber)"
                  : stream === "snapshot"
                    ? "var(--gold)"
                    : "var(--mute)",
          }}
        >
          stream: {stream}
        </span>
        <span className="kbd-hint">
          <kbd>Ctrl</kbd>
          <kbd>K</kbd> search · <kbd>1</kbd>–<kbd>7</kbd> panels
        </span>
      </span>
    </footer>
  );
}

// ── Modals ─────────────────────────────────────────────────────────────
function AddModal() {
  const s = useStore();
  const [path, setPath] = useState("");
  return (
    <div
      className={"modal" + (s.addOpen ? " open" : "")}
      id="mAdd"
      role="dialog"
      aria-modal="true"
      aria-labelledby="mAddTitle"
    >
      <div className="modal-box">
        <div className="modal-hd">
          <span className="modal-title" id="mAddTitle">
            Add repository
          </span>
          <button className="icon-btn" onClick={closeAddModal} aria-label="Close">
            <Icon name="i-close" />
          </button>
        </div>
        <div className="form-group">
          <label className="form-label" htmlFor="repoPathInput">
            Local path
          </label>
          <input
            className="form-input"
            type="text"
            id="repoPathInput"
            placeholder="F:\projects\my-repo"
            autoComplete="off"
            spellCheck="false"
            value={path}
            onChange={(e) => setPath(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                addRepo(path).then(() => setPath(""));
              }
            }}
          />
          <div className="form-hint">
            The folder is registered and indexed in place. Nothing is copied or uploaded.
          </div>
        </div>
        <div className="modal-actions">
          <button className="btn btn-ghost" onClick={closeAddModal}>
            Cancel
          </button>
          <button className="btn btn-primary" onClick={() => addRepo(path).then(() => setPath(""))}>
            Index &amp; open
          </button>
        </div>
      </div>
    </div>
  );
}

function ProviderModal() {
  const s = useStore();
  const p = s.provider;
  const [apiKey, setApiKey] = useState("");
  const [clearKey, setClearKey] = useState(false);
  useEffect(() => {
    if (p.open) {
      setApiKey("");
      setClearKey(false);
    }
  }, [p.open]);
  const needsKey = p.config.provider !== "openai-compatible";
  return (
    <div
      className={"modal" + (p.open ? " open" : "")}
      id="mProvider"
      role="dialog"
      aria-modal="true"
      aria-labelledby="mProviderTitle"
    >
      <div className="modal-box" aria-busy={p.busy ? "true" : "false"}>
        <div className="modal-hd">
          <span className="modal-title" id="mProviderTitle">
            Model provider
          </span>
          <button className="icon-btn" onClick={closeProviderModal} aria-label="Close">
            <Icon name="i-close" />
          </button>
        </div>
        <div className="form-group">
          <label className="form-label" htmlFor="providerKind">
            Provider protocol
          </label>
          <select
            className="form-input"
            id="providerKind"
            value={p.config.provider}
            disabled={p.busy}
            onChange={(e) => {
              setProviderField("provider", e.target.value);
              applyProviderDefaults(false);
            }}
          >
            <option value="openai-compatible">OpenAI-compatible API</option>
            <option value="anthropic">Anthropic Messages API</option>
            <option value="google">Google Gemini API</option>
          </select>
          <div className="form-hint">
            Works with OpenAI, OpenRouter, Groq, Together, DeepSeek and local Ollama endpoints that
            expose /v1/chat/completions.
          </div>
        </div>
        <div className="form-group">
          <label className="form-label" htmlFor="providerBaseUrl">
            Base URL
          </label>
          <input
            className="form-input"
            type="url"
            id="providerBaseUrl"
            value={p.config.base_url}
            disabled={p.busy}
            autoComplete="url"
            onChange={(e) => setProviderField("base_url", e.target.value)}
          />
        </div>
        <div className="form-group">
          <label className="form-label" htmlFor="providerModel">
            Model ID
          </label>
          <input
            className="form-input"
            type="text"
            id="providerModel"
            value={p.config.model}
            disabled={p.busy}
            autoComplete="off"
            onChange={(e) => setProviderField("model", e.target.value)}
          />
        </div>
        <div className="form-group">
          <label className="form-label" htmlFor="providerApiKey">
            API key
          </label>
          <input
            className="form-input"
            type="password"
            id="providerApiKey"
            placeholder={
              needsKey ? "Required for this protocol" : "Leave blank to keep the saved key"
            }
            autoComplete="new-password"
            value={apiKey}
            disabled={p.busy}
            onChange={(e) => setApiKey(e.target.value)}
          />
          <div className="form-hint" id="providerKeyState">
            {p.keyState ||
              "The key is sent to this local server and never returned to the browser."}
          </div>
        </div>
        <label
          className="form-label"
          style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 12 }}
        >
          <input
            type="checkbox"
            id="providerClearKey"
            checked={clearKey}
            disabled={p.busy}
            onChange={(e) => setClearKey(e.target.checked)}
          />{" "}
          Remove saved API key
        </label>
        <div id="providerMessage" className="form-hint" role="status" aria-live="polite">
          {p.message}
        </div>
        <div className="modal-actions">
          <button className="btn btn-ghost" onClick={closeProviderModal}>
            Close
          </button>
          <button
            className="btn btn-ghost"
            disabled={p.busy}
            onClick={() => saveProviderConfig(apiKey, clearKey)}
          >
            Save settings
          </button>
          <button
            className="btn btn-primary"
            disabled={p.busy}
            onClick={() => testProviderConnection(apiKey, clearKey)}
          >
            Save &amp; test
          </button>
        </div>
      </div>
    </div>
  );
}

function Palette() {
  const s = useStore();
  const items = paletteItems();
  const inputRef = useRef(null);
  useEffect(() => {
    if (s.palette.open) requestAnimationFrame(() => inputRef.current?.focus());
  }, [s.palette.open]);
  return (
    <div
      className="palette"
      id="palette"
      role="dialog"
      aria-modal="true"
      aria-label="Search files and commands"
      hidden={!s.palette.open}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) closePalette();
      }}
    >
      <div className="palette-box">
        <div className="palette-input">
          <Icon name="i-search" />
          <input
            id="paletteInput"
            ref={inputRef}
            type="text"
            role="combobox"
            aria-expanded="true"
            aria-controls="paletteList"
            aria-autocomplete="list"
            aria-activedescendant={items.length ? `palette-opt-${s.palette.index}` : undefined}
            placeholder="Jump to a file, or run a command…"
            autoComplete="off"
            spellCheck="false"
            value={s.palette.query}
            onChange={(e) => setPaletteQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") {
                e.preventDefault();
                movePalette(1);
              } else if (e.key === "ArrowUp") {
                e.preventDefault();
                movePalette(-1);
              } else if (e.key === "Enter") {
                e.preventDefault();
                runPaletteItem(s.palette.index);
              } else if (e.key === "Escape") {
                e.preventDefault();
                closePalette();
              }
            }}
          />
          <kbd>esc</kbd>
        </div>
        <div className="palette-list" id="paletteList" role="listbox" aria-label="Results">
          {items.length === 0 ? (
            <div className="palette-empty">Nothing matches. Try a filename or “theme”.</div>
          ) : (
            items.map((it, i) => (
              <div
                key={i}
                className="palette-item"
                role="option"
                id={`palette-opt-${i}`}
                aria-selected={i === s.palette.index}
                data-index={i}
                onMouseMove={() => {
                  if (i !== s.palette.index) {
                    setPaletteIndex(i);
                  }
                }}
                onClick={() => runPaletteItem(i)}
              >
                <span className="pi-kind">
                  {it.kind === "file"
                    ? "file"
                    : it.kind === "panel"
                      ? "panel"
                      : it.kind === "ask"
                        ? "ask"
                        : "action"}
                </span>
                <span className="pi-label">{it.label}</span>
                {it.hint ? <span className="pi-hint">{it.hint}</span> : null}
              </div>
            ))
          )}
        </div>
        <div className="palette-foot">
          <span>↑ ↓ navigate</span>
          <span>↵ open</span>
          <span>esc close</span>
        </div>
      </div>
    </div>
  );
}

function Toasts() {
  const s = useStore();
  return (
    <div className="toast" id="toast" role="status" aria-live="polite">
      {s.toasts.map((t) => (
        <div
          className={`toast-item${t.err ? " error" : ""}`}
          key={t.id}
          onClick={() => dismissToast(t.id)}
        >
          {t.msg}
        </div>
      ))}
    </div>
  );
}

function TokenExpired() {
  const s = useStore();
  if (!s.tokenExpired) return null;
  return (
    <div
      id="tokenExpired"
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 9999,
        display: "grid",
        placeContent: "center",
        background: "rgba(6,8,19,.94)",
        backdropFilter: "blur(6px)",
        textAlign: "center",
        padding: "2rem",
      }}
    >
      <div style={{ maxWidth: 460 }}>
        <div style={{ fontSize: "2rem", color: "var(--gold)", marginBottom: ".75rem" }}>✦</div>
        <h1 style={{ fontSize: "1.1rem", fontWeight: 600, marginBottom: ".6rem" }}>
          Dashboard access token required
        </h1>
        <p style={{ color: "var(--dim)", fontSize: ".85rem", lineHeight: 1.6 }}>
          Paste the current token printed in the terminal where SL-AstraCore is running. The token
          is kept only for this browser tab and is never placed in the address bar.
        </p>
        <button
          className="btn btn-primary"
          style={{ marginTop: "1rem" }}
          onClick={() => {
            if (promptForToken()) location.reload();
          }}
        >
          Enter token
        </button>
      </div>
    </div>
  );
}

// ── App ────────────────────────────────────────────────────────────────
export default function App() {
  const s = useStore();
  const booted = useRef(false);

  useEffect(() => {
    if (booted.current) return;
    booted.current = true;
    boot();
    return () => {};
  }, []);

  useLayoutEffect(() => {
    document.documentElement.dataset.theme = s.theme;
  }, [s.theme]);

  useEffect(() => {
    const onKey = (e) => {
      const el = document.activeElement;
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(el?.tagName || "") || !!el?.isContentEditable;
      trapFocus(e, openDialog());
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        openPalette();
        return;
      }
      if (!typing && !s.palette.open && e.key === "/") {
        e.preventDefault();
        document.getElementById("explorerFilter")?.focus();
        return;
      }
      if (!typing && !s.palette.open && /^[1-7]$/.test(e.key)) {
        showTab(TAB_ORDER[Number(e.key) - 1]);
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "n") {
        e.preventDefault();
        openAddModal();
        return;
      }
      if (e.key === "Escape") {
        if (s.palette.open) closePalette();
        else if (s.addOpen) closeAddModal();
        else if (s.provider.open) closeProviderModal();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [s.palette.open, s.addOpen, s.provider.open]);

  return (
    <>
      <Sprite />
      <a className="skip-link" href="#workspace">
        Skip to workspace
      </a>
      <div className="wrap">
        <Topbar />
        <Stats />
        <main className="main" id="workspace">
          <Explorer />
          <ChartPanel />
          <Inspector />
        </main>
        <Dock />
        <Footer />
      </div>
      <AddModal />
      <ProviderModal />
      <Palette />
      <Toasts />
      <TokenExpired />
    </>
  );
}
