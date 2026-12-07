import { useEffect, useRef } from "react";
import { Icon } from "./ui.jsx";
import { ago, fmt, typeName } from "./format.js";
import { useStore } from "./store.js";
import {
  attachChart,
  centerChart,
  findPath,
  fitChart,
  relayoutChart,
  selectNodeById,
  setPathTarget,
  toast,
  toggleLegendType,
  zoomChart,
} from "./controllers.js";
export function ChartPanel() {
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
                <span>zoom {stats.zoom}%</span>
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
        <div className="chart-hint" aria-hidden="true">
          <kbd>drag</kbd> pan
          <kbd>scroll</kbd> zoom
          <kbd>N</kbd>
          <kbd>P</kbd> cycle
        </div>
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
export function Inspector() {
  const s = useStore();
  const { node, details, impact, pathTarget, pathResult, pipeline } = s.inspector;
  const graphNodes = s.graphNodes || [];
  const density = pipeline?.nodes ? (pipeline.edges || 0) / pipeline.nodes : 0;
  // The dependency chips are buttons in all but element name: a click and a
  // keyboard activation must do the same thing.
  const chipKeyDown = (event, id) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      selectNodeById(id);
    }
  };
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
      <div
        className="panel-body"
        id="execBody"
        // The journal scrolls, and axe requires every scrollable region to
        // have a focus target (`scrollable-region-focusable`); the tab index
        // is what lets a keyboard user reach and scroll it.
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        role="region"
        aria-label="Pipeline journal"
      >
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
                        role="button"
                        tabIndex={0}
                        data-node={x.id}
                        title={x.id}
                        onClick={() => selectNodeById(x.id)}
                        onKeyDown={(e) => chipKeyDown(e, x.id)}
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
                        role="button"
                        tabIndex={0}
                        data-node={x.id}
                        title={x.id}
                        onClick={() => selectNodeById(x.id)}
                        onKeyDown={(e) => chipKeyDown(e, x.id)}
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
                    role="button"
                    tabIndex={0}
                    data-node={a.id}
                    title={a.id}
                    onKeyDown={(e) => chipKeyDown(e, a.id)}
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
            <div className="inspector-kpis three">
              <div className="kpi">
                <div className="kpi-lbl">Files</div>
                <div className="kpi-val">{fmt(pipeline.files)}</div>
              </div>
              <div className="kpi">
                <div className="kpi-lbl">Nodes</div>
                <div className="kpi-val">{fmt(pipeline.nodes)}</div>
              </div>
              <div className="kpi">
                <div className="kpi-lbl">Edges</div>
                <div className="kpi-val">{fmt(pipeline.edges)}</div>
              </div>
            </div>
            <div className="detail-row">
              <span className="detail-lbl">Repository</span>
              <span className="detail-val accent">{pipeline.repo}</span>
            </div>
            <div className="detail-row">
              <span className="detail-lbl">Pipeline</span>
              <span className="detail-val ok">{pipeline.status}</span>
            </div>
            <div className="detail-row">
              <span className="detail-lbl">Last indexed</span>
              <span className="detail-val">{ago(pipeline.last_indexed)}</span>
            </div>
            <div className="health">
              <div className="health-row">
                <span>Graph density</span>
                <b>{density ? `${density.toFixed(2)} links/node` : "no edges yet"}</b>
              </div>
              <div className="health-bar">
                <span
                  className="health-fill"
                  data-tone="ok"
                  style={{ width: `${Math.min(100, Math.round((density / 3) * 100))}%` }}
                />
              </div>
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
