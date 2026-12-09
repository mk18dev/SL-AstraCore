// Automated accessibility gate. The static lint can see a missing alt or an
// invalid ARIA attribute; only axe can see what the rendered tree actually
// looks like: duplicate ids, a tablist with the wrong children, a control with
// no accessible name. Each surface is rendered on its own so a failure names
// the component instead of pointing at the whole page.
import axe from "axe-core";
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

import { Dock } from "./Dock.jsx";
import { Explorer } from "./Explorer.jsx";
import { Footer } from "./Footer.jsx";
import { ContextPane, MonitorPane, PatchPane, RuntimePane } from "./Panes.jsx";
import { Topbar } from "./Topbar.jsx";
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

async function violations(node) {
  const result = await axe.run(node, {
    // happy-dom does no layout, so geometric rules cannot produce a verdict.
    rules: {
      "color-contrast": { enabled: false },
      "target-size": { enabled: false },
    },
  });
  return result.violations.map(
    (v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`,
  );
}

beforeEach(() => {
  set(() => ({ ...initial }));
  // The panes draw a sparkline into a canvas; happy-dom has no 2D engine.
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
  vi.restoreAllMocks();
  document.body.innerHTML = "";
});

describe("accessibility", () => {
  it("detects a real defect, so a clean run means something", async () => {
    // A negative control: without this, an axe that silently no-ops would look
    // exactly like an accessible page.
    const el = await mount(<div role="button" />);
    const found = await violations(el);
    expect(found.length).toBeGreaterThan(0);
    expect(found.join(" ")).toMatch(/aria-command-name|button-name/);
  });

  it("renders the top bar and footer without violations", async () => {
    const el = await mount(
      <>
        <Topbar />
        <Footer />
      </>,
    );
    expect(await violations(el)).toEqual([]);
  });

  it("renders the explorer and dock without violations", async () => {
    const el = await mount(
      <>
        <Explorer />
        <Dock />
      </>,
    );
    expect(await violations(el)).toEqual([]);
  });

  it("renders the panes without violations", async () => {
    const el = await mount(
      <>
        <ContextPane />
        <MonitorPane />
        <PatchPane />
        <RuntimePane />
      </>,
    );
    expect(await violations(el)).toEqual([]);
  });

  it("renders the populated panes without violations", async () => {
    set((s) => ({
      ...s,
      monitor: {
        status: "Running",
        tone: "ok",
        steps: [{ type: "scan", source: "runtime", run: true }],
        timeline: [{ event: "one", detail: "detail" }],
        journal: [{ event: "two" }],
      },
      patch: {
        ...s.patch,
        file: "astra/cli.py",
        lines: ["one", "two"],
        total: 2,
        oldText: "a",
        newText: "b",
        analysis: { risk_level: "low", risk_score: 1, confidence: 0.9 },
      },
    }));
    const el = await mount(
      <>
        <MonitorPane />
        <PatchPane />
      </>,
    );
    expect(await violations(el)).toEqual([]);
  });
});
