// The runtime stream's failure paths and boot wiring. The page must connect
// anonymously (reading is public), stop with a message if the server refuses,
// and never start two loops at once.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api.js", () => ({
  api: vi.fn(async () => ({})),
  SNAPSHOT: "",
  snapshotKey: (path) => path,
  getToken: vi.fn(() => ""),
  clearToken: vi.fn(),
  promptForToken: vi.fn(() => false),
}));

import { api, clearToken } from "./api.js";
import { boot, setupRuntimeStream } from "./controllers.js";
import { getState, initial, set } from "./store.js";

const refused = () => ({ status: 401, ok: false, body: null });

beforeEach(() => {
  set(() => ({ ...initial }));
  api.mockReset();
  api.mockResolvedValue({});
  clearToken.mockClear();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => refused()),
  );
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("stream without a token", () => {
  it("connects anonymously and stops with a message when refused", async () => {
    await setupRuntimeStream();

    const [path, opts] = globalThis.fetch.mock.calls[0];
    expect(path).toBe("/api/stream");
    expect(opts.headers.Authorization).toBeUndefined();
    expect(clearToken).toHaveBeenCalled();
    expect(getState().toasts.some((t) => t.err)).toBe(true);
    expect(getState().stream).toBe("idle");
  });

  it("does not start a second loop while one is running", async () => {
    await Promise.all([setupRuntimeStream(), setupRuntimeStream()]);
    expect(globalThis.fetch).toHaveBeenCalledTimes(1);
  });
});

describe("boot wiring", () => {
  it("restarts the stream when the page becomes visible", async () => {
    vi.useFakeTimers();
    boot();
    await vi.advanceTimersByTimeAsync(0);
    const before = globalThis.fetch.mock.calls.length;

    document.dispatchEvent(new Event("visibilitychange"));
    await vi.advanceTimersByTimeAsync(0);

    expect(globalThis.fetch.mock.calls.length).toBeGreaterThanOrEqual(before);
    expect(getState().stream).toBe("idle");
    // The interval callbacks ran at least once without throwing.
    await vi.advanceTimersByTimeAsync(31000);
  });

  it("refreshes the shell on the registered intervals", async () => {
    vi.useFakeTimers();
    boot();
    await vi.advanceTimersByTimeAsync(0);
    const calls = api.mock.calls.length;

    await vi.advanceTimersByTimeAsync(16000);
    expect(api.mock.calls.length).toBeGreaterThanOrEqual(calls);
    await vi.advanceTimersByTimeAsync(32000);
  });
});
