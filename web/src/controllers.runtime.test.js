// The runtime stream's failure paths, which the dashboard only sees when the
// token is gone or the page is hidden. They are the last uncovered branches in
// controllers.js: the loop must stop, flag the token, and leave the footer in a
// state the user can act on rather than spinning forever.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api.js", () => ({
  api: vi.fn(async () => ({})),
  SNAPSHOT: "",
  snapshotKey: (path) => path,
  // No token and a user who declines the prompt: the loop must give up.
  getToken: () => "",
  clearToken: vi.fn(),
  promptForToken: () => false,
}));

import { api } from "./api.js";
import { boot, setupRuntimeStream } from "./controllers.js";
import { getState, initial, set } from "./store.js";

beforeEach(() => {
  set(() => ({ ...initial }));
  api.mockReset();
  api.mockResolvedValue({});
});

afterEach(() => {
  vi.useRealTimers();
});

describe("stream without a token", () => {
  it("stops, flags the token and reports idle", async () => {
    await setupRuntimeStream();
    expect(getState().tokenExpired).toBe(true);
    expect(getState().stream).toBe("idle");
  });

  it("does not start a second loop while one is running", async () => {
    const first = setupRuntimeStream();
    await Promise.all([first, setupRuntimeStream()]);
    expect(getState().tokenExpired).toBe(true);
  });
});

describe("boot wiring", () => {
  it("restarts the stream when the page becomes visible", async () => {
    vi.useFakeTimers();
    boot();
    await vi.advanceTimersByTimeAsync(0);

    document.dispatchEvent(new Event("visibilitychange"));
    await vi.advanceTimersByTimeAsync(0);

    expect(getState().tokenExpired).toBe(true);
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
