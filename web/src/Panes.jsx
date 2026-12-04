import { useEffect, useRef } from "react";
import { Icon } from "./ui.jsx";
import { fileName, fmt } from "./format.js";
import { useStore } from "./store.js";
import {
  analyzePatch,
  applyPatch,
  contextQueryChanged,
  loadDiff,
  loadEvents,
  openContextFile,
  replayJournal,
  reviewProposal,
  runAgent,
  runContextQuery,
  runExampleQuery,
  setAgentReply,
  setPatchText,
  stopAgent,
} from "./controllers.js";
export function ContextPane() {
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
export function MonitorPane() {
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
export function PatchPane() {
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
export function ProposalPane() {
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
export function Review({ result }) {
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
export function RuntimePane() {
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
export function Sparkline({ values, color, flat }) {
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
export function TelemetryPane() {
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
export function PerfCard({ label, value, suffix, color, values, digits }) {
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
export function SignalsPane() {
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
