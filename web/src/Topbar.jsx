import { Icon, STREAM_LABEL } from "./ui.jsx";
import { fmt } from "./format.js";
import { useStore } from "./store.js";
import {
  openAddModal,
  openPalette,
  openProviderModal,
  selectRepo,
  toggleTheme,
} from "./controllers.js";
export function Topbar() {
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
