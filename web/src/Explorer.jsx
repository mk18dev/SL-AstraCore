import { useRef } from "react";
import { Icon } from "./ui.jsx";
import { activeElement } from "./dom.js";
import { fmt } from "./format.js";
import { useStore } from "./store.js";
import {
  activateTreeRow,
  collapseAll,
  openAddModal,
  removeCurrentRepo,
  setExplorerFilter,
  setTreeFocus,
  toggleDir,
} from "./controllers.js";

export function highlight(text, q) {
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

export function treePathOf(n) {
  return n.path || n.name;
}

/* A file's colour in the tree carries its role, the way an editor's icon strip
   does: code, tests, docs and configuration read apart at a glance. */
const KIND_BY_EXT = {
  js: "code",
  jsx: "code",
  mjs: "code",
  cjs: "code",
  ts: "code",
  tsx: "code",
  py: "code",
  go: "code",
  rs: "code",
  c: "code",
  h: "code",
  cpp: "code",
  java: "code",
  rb: "code",
  php: "code",
  sh: "code",
  ps1: "code",
  sql: "code",
  css: "code",
  scss: "code",
  html: "code",
  md: "doc",
  mdx: "doc",
  rst: "doc",
  txt: "doc",
  json: "config",
  yaml: "config",
  yml: "config",
  toml: "config",
  ini: "config",
  cfg: "config",
  lock: "config",
  png: "asset",
  jpg: "asset",
  jpeg: "asset",
  svg: "asset",
  ico: "asset",
  webp: "asset",
  woff: "asset",
  woff2: "asset",
};

export function fileKind(name, path) {
  const lower = String(path || name || "").toLowerCase();
  if (
    /(^|[\\/])(tests?|__tests__|specs?)[\\/]/.test(lower) ||
    /\.(test|spec)\.[a-z0-9]+$/.test(lower)
  ) {
    return "test";
  }
  const ext = lower.includes(".") ? lower.slice(lower.lastIndexOf(".") + 1) : "";
  return KIND_BY_EXT[ext] || "asset";
}

export function buildRows(tree, filter, collapsed) {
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

export function Explorer() {
  const s = useStore();
  const { tree, filter, collapsed, focusPath, busy, count, error } = s.explorer;
  const rows = tree ? buildRows(tree, filter, collapsed) : [];
  const current = rows.find((r) => r.path === focusPath)?.path || rows[0]?.path || null;
  const q = filter.trim().toLowerCase();
  const bodyRef = useRef(null);

  const move = (delta) => {
    const items = [...(bodyRef.current?.querySelectorAll(".tree-item") || [])];
    const idx = items.indexOf(activeElement());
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
            {q ? `${fmt(rows.length)} of ${fmt(count)}` : fmt(count)}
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
                data-kind={row.isDir ? undefined : fileKind(row.node.name, row.path)}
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
