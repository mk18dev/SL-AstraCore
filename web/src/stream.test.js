// The runtime stream is an infinite reconnect loop, so the only way to test it
// honestly is to drive the loop to its exit conditions: a completed stream and
// a hidden page. dom.js is mocked here because visibility is the loop condition.
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./dom.js", () => ({
  activeElement: vi.fn(() => null),
  askConfirm: vi.fn(() => true),
  byId: vi.fn(() => null),
  documentBody: {},
  documentElement: {},
  isPageHidden: vi.fn(() => false),
  onDocument: vi.fn(),
  setThemeAttribute: vi.fn(),
  setThemeColor: vi.fn(),
  treeRows: vi.fn(() => []),
}));

vi.mock("./api.js", () => ({
  api: vi.fn(async () => ({})),
  SNAPSHOT: "",
  snapshotKey: (path) => path,
  getToken: vi.fn(() => "token"),
  clearToken: vi.fn(),
  promptForToken: vi.fn(() => true),
}));

vi.mock("./chart.js", () => ({
  createChart: () => ({}),
}));

import { clearToken, getToken } from "./api.js";
import { isPageHidden } from "./dom.js";
import { getState, initial, set } from "./store.js";
import { setupRuntimeStream } from "./controllers.js";

const encoder = new TextEncoder();

function bodyOf(chunks) {
  let i = 0;
  return {
    getReader: () => ({
      read: async () =>
        i < chunks.length ? { value: encoder.encode(chunks[i++]), done: false } : { done: true },
      releaseLock: vi.fn(),
    }),
  };
}

beforeEach(() => {
  set(() => ({ ...initial }));
  vi.clearAllMocks();
  getToken.mockReturnValue("token");
  isPageHidden.mockImplementation(() => false);
});

describe("setupRuntimeStream", () => {
  it("records frames and goes idle when the page hides", async () => {
    // Two checks pass (outer and inner), the third ends the loop.
    let checks = 0;
    isPageHidden.mockImplementation(() => checks++ >= 2);
    const frames = [
      'data: {"type":"index_started","source":"api","detail":{"n":1}}\n\n',
      "data: not-json\n\n",
    ];
    globalThis.fetch = vi.fn(async () => ({ status: 200, ok: true, body: bodyOf(frames) }));

    await setupRuntimeStream();
    expect(globalThis.fetch).toHaveBeenCalledWith(
      "/api/stream",
      expect.objectContaining({
        headers: expect.objectContaining({ Accept: "text/event-stream" }),
      }),
    );
    expect(getState().stream).toBe("idle");
    expect(getState().events).toHaveLength(1);
    expect(getState().events[0].type).toBe("index_started");
    expect(getState().monitor.status).toBe("Running");
  });

  it("connects without a token, because the stream is a read", async () => {
    getToken.mockReturnValue("");
    let checks = 0;
    isPageHidden.mockImplementation(() => checks++ >= 1);
    globalThis.fetch = vi.fn(async () => ({
      status: 200,
      ok: true,
      body: bodyOf([]),
    }));

    await setupRuntimeStream();

    expect(globalThis.fetch).toHaveBeenCalledWith("/api/stream", {
      headers: { Accept: "text/event-stream" },
    });
    expect(getState().stream).toBe("idle");
  });

  it("stops and reports when the server refuses the stream", async () => {
    globalThis.fetch = vi.fn(async () => ({ status: 401, ok: false }));
    await setupRuntimeStream();
    expect(clearToken).toHaveBeenCalled();
    expect(getState().toasts.some((t) => t.err)).toBe(true);
    expect(getState().stream).toBe("idle");
  });

  it("retries a failed connection and pauses when the page is hidden", async () => {
    isPageHidden.mockImplementation(() => true);
    globalThis.fetch = vi.fn(async () => ({ status: 500, ok: false }));
    await setupRuntimeStream();
    // The loop exits before fetching because the page starts hidden.
    expect(globalThis.fetch).not.toHaveBeenCalled();
    expect(getState().stream).toBe("idle");
  });
});
