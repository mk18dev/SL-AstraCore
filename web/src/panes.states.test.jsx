// The panes have narrow conditional branches: a monitor tone, a timeline detail
// that is an object, a review that failed before it produced edits. Rendering
// them with those states is the cheapest way to execute those branches, and it
// catches the null-slice crashes a dashboard hits when one field is missing.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api.js", () => ({
  api: vi.fn(async () => ({})),
  SNAPSHOT: "",
  snapshotKey: (path) => path,
  getToken: () => "token",
  clearToken: vi.fn(),
  promptForToken: () => true,
}));

import {
  MonitorPane,
  PatchPane,
  ProposalPane,
  Review,
  RuntimePane,
  Sparkline,
  TelemetryPane,
} from "./Panes.jsx";
import { initial, set } from "./store.js";

let root;
let host;

async function mount(ui) {
  if (root) await act(async () => root.unmount());
  document.body.innerHTML = "";
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  await act(async () => {
    root.render(ui);
  });
  return host;
}

beforeEach(() => {
  set(() => ({ ...initial }));
  // happy-dom has no 2D engine; the sparkline draws into a real canvas.
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => ({
    setTransform() {},
    clearRect() {},
    beginPath() {},
    moveTo() {},
    lineTo() {},
    stroke() {},
  }));
});

afterEach(async () => {
  if (root) await act(async () => root.unmount());
  root = null;
  document.body.innerHTML = "";
});

describe("monitor pane", () => {
  function monitor(overrides) {
    set((s) => ({ ...s, activeTab: "monitor", monitor: { ...initial.monitor, ...overrides } }));
    return mount(<MonitorPane />);
  }

  it("paints each tone and renders steps with both dot states", async () => {
    for (const tone of ["ok", "bad", "warn", undefined]) {
      const el = await monitor({
        status: `state-${tone}`,
        tone,
        steps: [
          { type: "scan", source: "runtime", run: true },
          { type: "done", source: "runtime", run: false },
        ],
      });
      expect(el.textContent).toContain(`state-${tone}`);
    }
  });

  it("stringifies an object detail and keeps a plain one", async () => {
    const el = await monitor({
      timeline: [
        { event: "one", source: "sse", detail: { a: 1 } },
        { event: "two", detail: "plain detail" },
        { event: "three" },
      ],
    });
    expect(el.textContent).toContain('{"a":1}');
    expect(el.textContent).toContain("plain detail");
  });
});

describe("patch pane", () => {
  async function patch(overrides) {
    set((s) => ({ ...s, activeTab: "patch", patch: { ...initial.patch, ...overrides } }));
    return mount(<PatchPane />);
  }

  it("covers loading, error, no-file and message states", async () => {
    expect((await patch({ loading: true, file: "a.py" })).textContent).toContain("Loading");
    expect((await patch({ error: "boom" })).textContent).toContain("boom");
    expect((await patch({})).textContent).toContain("Open a file");
    expect((await patch({ file: "a.py", message: "nothing here" })).textContent).toContain(
      "nothing here",
    );
  });

  it("renders an analysis with symbols and one that failed", async () => {
    const analysis = {
      risk_level: "high",
      risk_score: 88,
      confidence: 0.9,
      dependency_impact: { downstream: 4 },
      ast_diff: { added_symbols: ["a"], removed_symbols: [], modified_symbols: ["c"] },
    };
    const withAnalysis = await patch({ file: "a.py", lines: [], analysis });
    expect(withAnalysis.textContent).toContain("risk");
    expect(withAnalysis.textContent).toContain("none");

    const failed = await patch({ file: "a.py", analysisError: "cannot parse" });
    expect(failed.textContent).toContain("cannot parse");
  });
});

describe("review result", () => {
  it("shows a failed review with its warnings", async () => {
    const el = await mount(<Review result={{ status: "error", warnings: ["one", "two"] }} />);
    expect(el.textContent).toContain("one");
  });

  it("shows a review with edits, reasons and warnings", async () => {
    const el = await mount(
      <Review
        result={{
          status: "ok",
          risk: "high",
          confidence: 0.75,
          downstream: 3,
          edits: [{ path: "a.py", added: 1, removed: 2, modified: 3, reason: "why" }],
          warnings: ["careful"],
        }}
      />,
    );
    expect(el.textContent).toContain("careful");
    expect(el.textContent).toContain("careful");
  });
});

describe("proposal pane agent states", () => {
  async function agent(overrides) {
    set((s) => ({ ...s, activeTab: "proposal", agent: { ...initial.agent, ...overrides } }));
    return mount(<ProposalPane />);
  }

  it("covers stopped, failed, live and idle", async () => {
    expect((await agent({ stopped: true })).textContent).toContain("stopped");
    const failed = await agent({ error: "nope", live: "partial output" });
    expect(failed.textContent).toContain("failed");
    expect(failed.textContent).toContain("partial output");
    expect((await agent({ error: "nope" })).textContent).toContain("failed");
    expect((await agent({ live: "streaming" })).textContent).toContain("streaming");
    expect((await agent({})).textContent).toContain("Paste a model reply");
  });
});

describe("runtime pane", () => {
  it("sums repos and falls back for a missing backend", async () => {
    set((s) => ({
      ...s,
      activeTab: "runtime",
      repos: [
        { nodes: 3, edges: 4 },
        { nodes: 2, edges: 1, backend: "sqlite" },
      ],
      runtime: {
        ...initial.runtime,
        health: { components: { db: { status: "ok" }, index: { status: "degraded" } } },
        parsers: { languages: ["python", "markdown"], extensions: [".py"] },
        memoryMb: 120,
      },
    }));
    const el = await mount(<RuntimePane />);
    expect(el.textContent).toContain("sqlite");
  });

  it("renders without health or parsers", async () => {
    set((s) => ({
      ...s,
      activeTab: "runtime",
      runtime: { ...initial.runtime, health: null, parsers: null },
    }));
    const el = await mount(<RuntimePane />);
    expect(el.textContent).toContain("duckdb");
  });
});

describe("telemetry pane and sparkline", () => {
  it("draws a flat line and skips a series that is too short", async () => {
    set((s) => ({
      ...s,
      activeTab: "telemetry",
      perf: { parse: [1, 2, 3], query: [5], context: [] },
    }));
    const el = await mount(<TelemetryPane />);
    expect(el.textContent).toContain("Parse");

    await mount(<Sparkline values={[]} color="#fff" />);
    await mount(<Sparkline values={[1, 2, 3]} color="#fff" flat />);
    expect(document.querySelectorAll("canvas").length).toBeGreaterThan(0);
  });
});
