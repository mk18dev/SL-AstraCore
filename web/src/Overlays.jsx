import { useEffect, useRef, useState } from "react";
import { Icon } from "./ui.jsx";
import { useStore } from "./store.js";
import {
  addRepo,
  applyProviderDefaults,
  closeAddModal,
  closePalette,
  closeProviderModal,
  dismissToast,
  movePalette,
  paletteItems,
  runPaletteItem,
  saveProviderConfig,
  setPaletteIndex,
  setPaletteQuery,
  setProviderField,
  testProviderConnection,
} from "./controllers.js";
import { promptForToken } from "./api.js";
export function AddModal() {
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
export function ProviderModal() {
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
export function Palette() {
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
    >
      <button
        type="button"
        className="palette-backdrop"
        aria-label="Close search palette"
        tabIndex={-1}
        onClick={closePalette}
      />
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
                tabIndex={-1}
                onMouseMove={() => {
                  if (i !== s.palette.index) {
                    setPaletteIndex(i);
                  }
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    runPaletteItem(i);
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
export function Toasts() {
  const s = useStore();
  return (
    <div className="toast" id="toast" role="status" aria-live="polite">
      {s.toasts.map((t) => (
        <div
          className={`toast-item${t.err ? " error" : ""}`}
          key={t.id}
          role="button"
          tabIndex={0}
          onClick={() => dismissToast(t.id)}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              dismissToast(t.id);
            }
          }}
        >
          {t.msg}
        </div>
      ))}
    </div>
  );
}
export function TokenExpired() {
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
          Paste the token from the link you were given — a hosted dashboard is reached as{" "}
          <code>…/?token=…</code> — or the one printed in the terminal where SL-AstraCore is
          running. The token is kept only for this browser tab and is never placed in the address
          bar.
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
