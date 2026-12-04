import { fmt } from "./format.js";
import { useStore } from "./store.js";

export function Footer() {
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
