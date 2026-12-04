import { useEffect, useRef, useState } from "react";
import { ago, fmt } from "./format.js";
import { useStore } from "./store.js";
export function useCountUp(target) {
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
export function StatCard({ index, label, value, sub, tone, title, delay }) {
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
export function Stats() {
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
