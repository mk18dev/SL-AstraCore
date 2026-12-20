import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  adoptTokenFromLocation,
  api,
  clearToken,
  getToken,
  promptForToken,
  SNAPSHOT,
  setToken,
  snapshotKey,
} from "./api.js";

const jsonResponse = (body, status = 200) => ({
  status,
  ok: status >= 200 && status < 300,
  json: async () => body,
  text: async () => JSON.stringify(body),
});

describe("token storage", () => {
  beforeEach(() => {
    clearToken();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("starts with no token and an empty snapshot", () => {
    expect(getToken()).toBe("");
    expect(SNAPSHOT).toBe("");
  });

  it("stores and clears the token in sessionStorage", () => {
    setToken("secret-token");
    expect(getToken()).toBe("secret-token");
    expect(sessionStorage.getItem("astra.token")).toBe("secret-token");

    clearToken();
    expect(getToken()).toBe("");
    expect(sessionStorage.getItem("astra.token")).toBeNull();
  });

  it("trims a prompted token and reports success", () => {
    vi.spyOn(window, "prompt").mockReturnValue("  typed-token  ");
    expect(promptForToken()).toBe(true);
    expect(getToken()).toBe("typed-token");
    expect(sessionStorage.getItem("astra.token")).toBe("typed-token");
  });

  it("refuses a blank prompted token", () => {
    vi.spyOn(window, "prompt").mockReturnValue("   ");
    expect(promptForToken()).toBe(false);
    expect(getToken()).toBe("");
  });

  it("refuses a cancelled prompt", () => {
    vi.spyOn(window, "prompt").mockReturnValue(null);
    expect(promptForToken()).toBe(false);
    expect(getToken()).toBe("");
  });
});

describe("api", () => {
  beforeEach(() => {
    clearToken();
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("sends the held token when there is one and parses JSON", async () => {
    setToken("abc123");
    const fetchMock = vi.fn(async () => jsonResponse({ repos: 2 }));
    vi.stubGlobal("fetch", fetchMock);

    const data = await api("GET", "/api/repos");

    expect(data).toEqual({ repos: 2 });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [path, opts] = fetchMock.mock.calls[0];
    expect(path).toBe("/api/repos");
    expect(opts.headers.Authorization).toBe("Bearer abc123");
    expect(opts.headers.Accept).toBe("application/json");
    expect(opts.method).toBeUndefined();
    expect(opts.body).toBeUndefined();
  });

  it("posts a JSON body with the right content type", async () => {
    setToken("abc123");
    const fetchMock = vi.fn(async () => jsonResponse({ ok: true }));
    vi.stubGlobal("fetch", fetchMock);

    const body = { repo: "F:\\work" };
    await api("POST", "/api/repos", body);

    const [, opts] = fetchMock.mock.calls[0];
    expect(opts.method).toBe("POST");
    expect(opts.body).toBe(JSON.stringify(body));
    expect(opts.headers["Content-Type"]).toBe("application/json");
  });

  it("reads without a token and never prompts", async () => {
    const prompt = vi.spyOn(window, "prompt");
    const fetchMock = vi.fn(async () => jsonResponse({ repos: 2 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(api("GET", "/api/context?path=x")).resolves.toEqual({ repos: 2 });

    expect(prompt).not.toHaveBeenCalled();
    const [, opts] = fetchMock.mock.calls[0];
    expect(opts.headers.Authorization).toBeUndefined();
  });

  it("asks for the write token on a 401 and retries once", async () => {
    const prompt = vi.spyOn(window, "prompt").mockReturnValue("fresh");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ status: 401, ok: false, text: async () => "no token" })
      .mockResolvedValueOnce(jsonResponse({ ok: true }, 201));
    vi.stubGlobal("fetch", fetchMock);

    await expect(api("POST", "/api/repos/add", { path: "x" })).resolves.toEqual({ ok: true });

    expect(prompt).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls[1][1].headers.Authorization).toBe("Bearer fresh");
    expect(sessionStorage.getItem("astra.token")).toBe("fresh");
  });

  it("clears the token and rejects when the retry is refused too", async () => {
    vi.spyOn(window, "prompt").mockReturnValue("wrong");
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({ status: 401, ok: false, text: async () => "nope" })),
    );

    await expect(api("POST", "/api/repos/add", {})).rejects.toThrow("rejected");
    expect(getToken()).toBe("");
    expect(sessionStorage.getItem("astra.token")).toBeNull();
  });

  it("rejects with the body text on a non-2xx response", async () => {
    setToken("abc123");
    const long = "x".repeat(500);
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({ status: 500, ok: false, text: async () => long })),
    );

    await expect(api("GET", "/api/repos")).rejects.toThrow("x".repeat(180));
  });

  it("honours Retry-After on a 429 and returns the data from the retry", async () => {
    // A busy tab used to turn one 429 into a visible error and keep polling
    // inside the same window, so the page stayed broken for the rest of it.
    vi.useFakeTimers();
    const limited = {
      status: 429,
      ok: false,
      headers: { get: (name) => (name === "Retry-After" ? "2" : null) },
      text: async () => "rate limit exceeded",
    };
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(limited)
      .mockResolvedValueOnce(jsonResponse({ repos: 1 }));
    vi.stubGlobal("fetch", fetchMock);

    const pending = api("GET", "/api/repos");
    await vi.advanceTimersByTimeAsync(2_000);

    await expect(pending).resolves.toEqual({ repos: 1 });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    vi.useRealTimers();
  });

  it("gives up after one retry and names the wait when still limited", async () => {
    vi.useFakeTimers();
    const limited = {
      status: 429,
      ok: false,
      headers: { get: (name) => (name === "Retry-After" ? "3" : null) },
      text: async () => "rate limit exceeded",
    };
    const fetchMock = vi.fn(async () => limited);
    vi.stubGlobal("fetch", fetchMock);

    const pending = api("GET", "/api/repos");
    const assertion = expect(pending).rejects.toThrow("rate limited");
    await vi.advanceTimersByTimeAsync(3_000);
    await assertion;

    expect(fetchMock).toHaveBeenCalledTimes(2);
    vi.useRealTimers();
  });

  it("still retries immediately when a 429 carries no usable Retry-After", async () => {
    vi.useFakeTimers();
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({
        status: 429,
        ok: false,
        headers: { get: () => null },
        text: async () => "",
      })
      .mockResolvedValueOnce(jsonResponse({ repos: 3 }));
    vi.stubGlobal("fetch", fetchMock);

    const pending = api("GET", "/api/repos");
    await vi.advanceTimersByTimeAsync(1_000);

    await expect(pending).resolves.toEqual({ repos: 3 });
    vi.useRealTimers();
  });

  it("propagates a network failure", async () => {
    setToken("abc123");
    const failure = new TypeError("Failed to fetch");
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw failure;
      }),
    );

    await expect(api("GET", "/api/repos")).rejects.toBe(failure);
  });

  it("does not retry when the write-token prompt is dismissed", async () => {
    vi.spyOn(window, "prompt").mockReturnValue(null);
    const fetchMock = vi.fn(async () => ({ status: 401, ok: false, text: async () => "no" }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(api("POST", "/api/repos/add", {})).rejects.toThrow(
      "needs the dashboard access token",
    );
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("sorts query parameters into a stable snapshot key", () => {
    expect(snapshotKey("/api/context?b=2&a=1")).toBe("/api/context?a=1&b=2");
    expect(snapshotKey("/api/health")).toBe("/api/health");
  });
});

describe("adopting a token from a shared link", () => {
  beforeEach(() => {
    clearToken();
    window.history.replaceState(null, "", "/");
  });

  it("takes the token and strips it from the address bar", () => {
    const href = `${location.origin}/?token=link-token&view=graph#chart`;
    expect(adoptTokenFromLocation(href)).toBe(true);
    expect(getToken()).toBe("link-token");
    expect(location.search).toBe("?view=graph");
    expect(location.hash).toBe("#chart");
  });

  it("does nothing when the link carries no token", () => {
    window.history.replaceState(null, "", "/?view=graph");
    expect(adoptTokenFromLocation(`${location.origin}/?view=graph`)).toBe(false);
    expect(getToken()).toBe("");
    expect(location.search).toBe("?view=graph");
  });

  it("ignores a blank token", () => {
    expect(adoptTokenFromLocation(`${location.origin}/?token=%20%20`)).toBe(false);
    expect(getToken()).toBe("");
  });
});

describe("api in snapshot mode", () => {
  afterEach(() => {
    delete window.ASTRA_SNAPSHOT;
    delete window.ASTRA_SNAPSHOT_FILES;
    vi.unstubAllGlobals();
    vi.resetModules();
  });

  async function loadSnapshotModule(files) {
    vi.resetModules();
    window.ASTRA_SNAPSHOT = "https://snap.example";
    window.ASTRA_SNAPSHOT_FILES = files;
    return import("./api.js");
  }

  it("loads a captured file for a GET", async () => {
    const mod = await loadSnapshotModule({ "/api/health": "health.json" });
    const fetchMock = vi.fn(async () => jsonResponse({ status: "ok" }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(mod.api("GET", "/api/health")).resolves.toEqual({ status: "ok" });
    const [url, opts] = fetchMock.mock.calls[0];
    expect(url).toBe("https://snap.example/health.json");
    expect(opts.headers.Accept).toBe("application/json");
  });

  it("refuses a write", async () => {
    const mod = await loadSnapshotModule({});
    await expect(mod.api("POST", "/api/repos", {})).rejects.toThrow("static snapshot");
  });

  it("reports a view that was not captured", async () => {
    const mod = await loadSnapshotModule({});
    await expect(mod.api("GET", "/api/missing")).rejects.toThrow("Not captured");
  });

  it("reports a missing snapshot payload", async () => {
    const mod = await loadSnapshotModule({ "/api/health": "health.json" });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({ status: 404, ok: false, json: async () => ({}) })),
    );
    await expect(mod.api("GET", "/api/health")).rejects.toThrow("Snapshot data is missing");
  });
});
