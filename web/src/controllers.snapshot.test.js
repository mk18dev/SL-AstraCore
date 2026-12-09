// The recorded-snapshot build has no server to stream from. `setupRuntimeStream`
// must say so and return, instead of opening a fetch against a static file.
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api.js", () => ({
  api: vi.fn(async () => ({})),
  SNAPSHOT: "snapshot",
  snapshotKey: (path) => path,
  getToken: () => "token",
  clearToken: vi.fn(),
  promptForToken: () => true,
}));

import { setupRuntimeStream } from "./controllers.js";
import { getState, initial, set } from "./store.js";

beforeEach(() => {
  set(() => ({ ...initial }));
});

describe("snapshot build", () => {
  it("marks the stream as a snapshot and never fetches", async () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);

    await setupRuntimeStream();

    expect(getState().stream).toBe("snapshot");
    expect(fetchSpy).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
  });
});
