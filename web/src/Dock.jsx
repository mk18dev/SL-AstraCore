import { useRef } from "react";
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
