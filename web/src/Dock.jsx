import { useRef, useState } from "react";
import { Icon } from "./ui.jsx";
import { activeElement } from "./dom.js";
import {
  ContextPane,
  MonitorPane,
  PatchPane,
  ProposalPane,
  RuntimePane,
  SignalsPane,
  TelemetryPane,
} from "./Panes.jsx";
import { fileName, fmt } from "./format.js";
import { useStore } from "./store.js";
import { TAB_ORDER, showTab } from "./controllers.js";
export function Dock() {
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
  // The drawer is chrome, not the instrument: on a short screen it starts
  // collapsed so the chart and the tree get the height instead.
  const [open, setOpen] = useState(() =>
    typeof window === "undefined" ? true : window.innerHeight >= 860,
  );
  return (
    <section className={"dock" + (open ? "" : " is-collapsed")} aria-label="Workspace panels">
      <div className="dock-bar">
        <div
          className="dock-tabs"
          role="tablist"
          aria-label="Workspace panels"
          ref={containerRef}
          onKeyDown={(e) => {
            const buttons = [...(containerRef.current?.querySelectorAll(".dock-tab") || [])];
            const i = buttons.indexOf(activeElement());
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
                aria-label={TAB_LABEL_TEXT[slug]}
                title={TAB_LABEL_TEXT[slug]}
                data-tab={slug}
                tabIndex={on ? 0 : -1}
                onClick={() => {
                  showTab(slug);
                  setOpen(true);
                }}
              >
                <Icon name={`i-${slug}`} />
                <span className="tab-label">{TAB_LABEL_TEXT[slug]}</span>
                <span className="tab-badge" aria-hidden="true" />
              </button>
            );
          })}
        </div>
        <div className="dock-meta" id="dockMeta">
          {hints[s.activeTab] || ""}
        </div>
        <button
          className={"dock-toggle" + (open ? " is-open" : "")}
          id="dockToggle"
          aria-expanded={open ? "true" : "false"}
          aria-controls="dockPanes"
          title={open ? "Collapse the workspace panels" : "Expand the workspace panels"}
          onClick={() => setOpen((v) => !v)}
        >
          <Icon name="i-caret" />
          <span className="sr-only">
            {open ? "Collapse workspace panels" : "Expand workspace panels"}
          </span>
        </button>
      </div>
      <div className="dock-panes" id="dockPanes" hidden={!open}>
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
export const TAB_LABEL_TEXT = {
  context: "Context",
  monitor: "Monitor",
  patch: "Patch review",
  proposal: "Proposal",
  runtime: "Runtime",
  telemetry: "Telemetry",
  signals: "Signals",
};
// ── Footer ─────────────────────────────────────────────────────────────
