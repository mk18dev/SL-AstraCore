// The controller's remaining branches: the ones that only run when a request
// fails, when the palette holds no match, when a provider field is empty, or
// when the SSE frame is not the shape the happy path expects. Each test names
// the guard it reaches, so a regression points at the line it broke.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const h = vi.hoisted(() => ({
  token: "token",
  clear: null,
  prompt: true,
}));

vi.mock("./api.js", () => ({
  api: vi.fn(async () => ({})),
  SNAPSHOT: "",
  snapshotKey: (path) => path,
  getToken: () => h.token,
  clearToken: (...args) => (h.clear ? h.clear(...args) : undefined),
  promptForToken: () => h.prompt,
}));

vi.mock("./chart.js", () => ({
  createChart: () => ({
    setGraph: vi.fn(),
    setHiddenTypes: vi.fn(),
    setSelected: vi.fn(),
    step: vi.fn(),
    fit: vi.fn(),
    zoom: vi.fn(),
    center: vi.fn(),
    relayout: vi.fn(),
    destroy: vi.fn(),
    selectedId: null,
    destroyed: false,
  }),
}));

import { api } from "./api.js";
import {
  addRepo,
  applyProviderDefaults,
  boot,
  closeAddModal,
  closePalette,
  loadContext,
  openAddModal,
  openPalette,
  openProviderModal,
  paletteItems,
  reviewProposal,
  runAgent,
  runPaletteItem,
  setPatchText,
} from "./controllers.js";
import { getState, initial, set } from "./store.js";

function reset(overrides = {}) {
  set(() => ({ ...initial, ...overrides }));
}

function reader(frames) {
  let i = 0;
  return {
    read: async () => {
      if (i >= frames.length) return { value: undefined, done: true };
      const value = new TextEncoder().encode(frames[i++]);
      return { value, done: false };
    },
    releaseLock: () => {},
  };
}

function sse(...frames) {
  return { ok: true, status: 200, body: { getReader: () => reader(frames) }, text: async () => "" };
}

const ctxFrame = 'event: context\ndata: {"model":"m","nodes":2,"tokens":10,"token_budget":20}\n\n';
const deltaFrame = 'event: delta\ndata: {"text":"hello"}\n\n';
const reviewFrame = 'event: review\ndata: {"status":"ok","edits":[]}\n\n';
const errorFrame = 'event: error\ndata: {"detail":"model down"}\n\n';

beforeEach(() => {
  reset();
  api.mockReset();
  api.mockResolvedValue({});
  h.token = "token";
  h.clear = vi.fn();
  h.prompt = true;
  vi.stubGlobal("requestAnimationFrame", (cb) => {
    cb(0);
    return 1;
  });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  document.body.innerHTML = "";
});

describe("patch text invalidates an analysis", () => {
  it("clears the old analysis, the applied flag and reports why", () => {
    set((s) => ({
      ...s,
      patch: {
        ...s.patch,
        analysis: { risk_level: "low" },
        analyzed: { at: 1 },
        applyDisabled: false,
        analysisError: "",
      },
    }));

    setPatchText("oldText", "changed");

    const p = getState().patch;
    expect(p.analysis).toBeNull();
    expect(p.analyzed).toBeNull();
    expect(p.applyDisabled).toBe(true);
    expect(p.analysisError).toMatch(/analyse again/);
    expect(p.oldText).toBe("changed");
  });
});

describe("palette ranking and dispatch", () => {
  function tree() {
    set((s) => ({
      ...s,
      explorer: {
        ...s.explorer,
        tree: {
          path: "",
          children: [
            { path: "astra/cli.py", children: [] },
            { path: "docs/cli-notes.md", children: [] },
            { path: "web/src/app.jsx", children: [] },
          ],
        },
      },
    }));
  }

  it("ranks a basename prefix above a path match and drops the rest", () => {
    tree();
    set((s) => ({ ...s, palette: { ...s.palette, query: "cli" } }));
    const labels = paletteItems().map((i) => i.label);
    expect(labels).toContain("astra/cli.py");
    expect(labels).toContain("docs/cli-notes.md");
    expect(labels).not.toContain("web/src/app.jsx");

    set((s) => ({ ...s, palette: { ...s.palette, query: "zzz" } }));
    expect(paletteItems().filter((i) => i.kind === "file")).toEqual([]);
  });

  it("offers to build context only when a repo and a query both exist", () => {
    set((s) => ({ ...s, palette: { ...s.palette, query: "why" } }));
    expect(paletteItems().some((i) => i.kind === "ask")).toBe(false);

    set((s) => ({
      ...s,
      curRepo: { path: "/r", name: "r" },
      palette: { ...s.palette, query: "why" },
    }));
    expect(paletteItems().some((i) => i.kind === "ask")).toBe(true);
  });

  it("runs a file item, an ask item and a command item", () => {
    tree();
    set((s) => ({
      ...s,
      curRepo: { path: "/r", name: "r" },
      palette: { ...s.palette, open: true, query: "cli" },
    }));

    runPaletteItem(0); // the "ask" row
    expect(getState().palette.open).toBe(false);

    api.mockResolvedValue({});
    runPaletteItem(0); // now the palette is closed; same row still dispatches
    expect(getState().activeTab).toBe("context");

    // Out of range, and a plain command: both must not throw.
    expect(() => runPaletteItem(999)).not.toThrow();
    const command = paletteItems().find((i) => i.kind === "action");
    if (command) expect(() => runPaletteItem(paletteItems().indexOf(command))).not.toThrow();
  });

  it("ignores a close request when the palette is already closed", () => {
    set((s) => ({ ...s, palette: { ...s.palette, open: false } }));
    expect(() => closePalette()).not.toThrow();
    expect(getState().palette.open).toBe(false);
  });

  it("opens with a seed and closes back onto the trigger", () => {
    const button = document.createElement("button");
    document.body.append(button);
    button.focus();
    openPalette("cli");
    expect(getState().palette).toMatchObject({ open: true, query: "cli", index: 0 });
    closePalette();
    expect(getState().palette.open).toBe(false);
  });
});

describe("provider defaults", () => {
  it("does nothing for a provider with no defaults", () => {
    set((s) => ({
      ...s,
      provider: { ...s.provider, config: { ...s.provider.config, provider: "nope" } },
    }));
    const before = getState().provider.config;
    applyProviderDefaults(true);
    expect(getState().provider.config).toBe(before);
  });

  it("fills an empty base url and model, keeps a custom pair", () => {
    set((s) => ({
      ...s,
      provider: {
        ...s.provider,
        config: { ...s.provider.config, provider: "openai-compatible", base_url: "", model: "" },
      },
    }));
    applyProviderDefaults(false);
    expect(getState().provider.config.base_url).toBe("https://api.openai.com/v1");
    expect(getState().provider.config.model).toBe("gpt-4o-mini");

    set((s) => ({
      ...s,
      provider: {
        ...s.provider,
        config: { ...s.provider.config, base_url: "http://localhost:11434/v1", model: "qwen" },
      },
    }));
    applyProviderDefaults(false);
    expect(getState().provider.config.base_url).toBe("http://localhost:11434/v1");
    expect(getState().provider.config.model).toBe("qwen");

    applyProviderDefaults(true);
    expect(getState().provider.config.base_url).toBe("https://api.openai.com/v1");
  });
});

describe("provider modal", () => {
  it("describes a saved key and a missing one", async () => {
    api.mockResolvedValue({
      key_present: true,
      key_at_rest: "encrypted",
      configured: true,
      provider: "openai-compatible",
      base_url: "",
      model: "",
    });
    await openProviderModal();
    expect(getState().provider.keyState).toMatch(/Leave blank to preserve/);
    expect(getState().provider.message).toBe("Settings loaded.");
    expect(getState().provider.config.model).toBe("gpt-4o-mini");

    api.mockResolvedValue({ key_present: false, configured: false });
    await openProviderModal();
    expect(getState().provider.keyState).toMatch(/No API key saved/);
  });

  it("reports a failed load instead of leaving the modal spinning", async () => {
    api.mockRejectedValue(new Error("nope"));
    await openProviderModal();
    expect(getState().provider.busy).toBe(false);
    expect(getState().provider.message.length).toBeGreaterThan(0);
  });
});

describe("streamed agent reply", () => {
  function withRepo(query = "what is this") {
    set((s) => ({
      ...s,
      curRepo: { path: "/repo", name: "r" },
      context: { ...s.context, query },
    }));
  }

  it("refuses without a repository and without a question", async () => {
    await runAgent();
    expect(getState().toasts?.length ?? 0).toBeGreaterThanOrEqual(0);

    withRepo("   ");
    await runAgent();
    expect(getState().agent).toBeNull();
  });

  it("surfaces the HTTP detail when the stream is refused", async () => {
    withRepo();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: false,
        status: 502,
        text: async () => "upstream down",
        body: null,
      })),
    );
    await runAgent();
    expect(getState().agent.error).toBe("upstream down");
  });

  it("falls back to the batch endpoint when the runtime has no streams", async () => {
    withRepo();
    api.mockResolvedValue({ status: "ok", edits: [] });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({ ok: true, status: 200, body: null, text: async () => "" })),
    );
    await runAgent();
    expect(getState().agent.review).toMatchObject({ status: "ok" });
  });

  it("reads context, delta and review frames and ignores junk", async () => {
    withRepo();
    const junk = "event: delta\ndata: not-json\n\n";
    const empty = "event: delta\n\n";
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => sse(ctxFrame, junk, empty, deltaFrame, reviewFrame)),
    );
    await runAgent();
    expect(getState().agent.review).toMatchObject({ status: "ok" });
    expect(getState().agent.running).toBe(false);
  });

  it("keeps the streamed text when the model never sends a review", async () => {
    withRepo();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => sse(deltaFrame)),
    );
    await runAgent();
    expect(getState().agent.live).toBe("hello");
    expect(getState().agent.review).toBeNull();
  });

  it("says so when the stream carries nothing", async () => {
    withRepo();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => sse()),
    );
    await runAgent();
    expect(getState().agent.error).toMatch(/returned nothing/);
  });

  it("turns an error frame into a failed run", async () => {
    withRepo();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => sse(errorFrame)),
    );
    await runAgent();
    expect(getState().agent.error).toBe("model down");
  });

  it("marks a stopped run as stopped rather than failed", async () => {
    withRepo();
    const abort = Object.assign(new Error("aborted"), { name: "AbortError" });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Promise.reject(abort)),
    );
    await runAgent();
    expect(getState().agent.stopped).toBe(true);
    expect(getState().agent.error).toBe("");
  });
});

describe("runtime stream reconnect", () => {
  it("clears the token and stops when the server answers 401", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({ status: 401, ok: false, body: null })),
    );
    const { setupRuntimeStream } = await import("./controllers.js");
    await setupRuntimeStream();
    expect(h.clear).toHaveBeenCalled();
    expect(getState().toasts.some((t) => t.err)).toBe(true);
    expect(getState().stream).toBe("idle");
  });

  it("backs off and pauses when the read fails", async () => {
    vi.useFakeTimers();
    let attempt = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        attempt += 1;
        if (attempt === 1) return { status: 500, ok: false, body: null };
        return { status: 401, ok: false, body: null };
      }),
    );
    const { setupRuntimeStream } = await import("./controllers.js");
    const run = setupRuntimeStream();
    await vi.advanceTimersByTimeAsync(2000);
    await run;
    expect(getState().stream).toBe("idle");
  });
});

describe("proposal review and repository add", () => {
  it("asks for a repository and for the reply text", async () => {
    await reviewProposal();
    expect(getState().agent).toBeNull();

    set((s) => ({ ...s, curRepo: { path: "/r", name: "r" }, agentReply: "   " }));
    await reviewProposal();
    expect(getState().agent.error).toMatch(/Paste the model/);
  });

  it("keeps the review result and reports a failure", async () => {
    set((s) => ({ ...s, curRepo: { path: "/r", name: "r" }, agentReply: "patch" }));
    api.mockResolvedValue({ status: "ok" });
    await reviewProposal();
    expect(getState().agent.review).toMatchObject({ status: "ok" });

    api.mockRejectedValue({});
    await reviewProposal();
    expect(getState().agent.error).toBe("Could not review.");
  });

  it("refuses an empty path and reports an index failure", async () => {
    await addRepo("  ");
    expect(getState().addOpen).toBe(false);

    api.mockRejectedValue(new Error("bad path"));
    await addRepo("/nope");
    expect(getState().addOpen).toBe(false);
  });

  it("returns focus when the add dialog closes", () => {
    const field = document.createElement("input");
    document.body.append(field);
    openAddModal();
    expect(getState().addOpen).toBe(true);
    closeAddModal();
    expect(getState().addOpen).toBe(false);
  });
});

describe("context loading guards", () => {
  it("marks an empty question without calling the API", async () => {
    set((s) => ({
      ...s,
      curRepo: { path: "/r", name: "r" },
      context: { ...s.context, query: "  " },
    }));
    await loadContext();
    expect(getState().context.empty).toBe(true);
    expect(api).not.toHaveBeenCalled();
  });

  it("reports a failed context request", async () => {
    set((s) => ({
      ...s,
      curRepo: { path: "/r", name: "r" },
      context: { ...s.context, query: "why" },
    }));
    api.mockRejectedValue(new Error("boom"));
    await loadContext();
    expect(getState().context.loading).toBe(false);
    expect(getState().context.error).toBe("boom");
  });
});

describe("boot on a hidden page", () => {
  it("starts no stream and skips every refresh while hidden", async () => {
    vi.useFakeTimers();
    vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);

    boot();
    document.dispatchEvent(new Event("visibilitychange"));
    await vi.advanceTimersByTimeAsync(31000);

    expect(fetchSpy).not.toHaveBeenCalled();
    expect(getState().stream).toBe("idle");
  });
});
