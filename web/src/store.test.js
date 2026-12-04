import { beforeEach, describe, expect, it, vi } from "vitest";
import { getState, initial, patchSlice, set, subscribe } from "./store.js";

describe("store", () => {
  beforeEach(() => {
    set(initial);
  });

  it("exposes the initial state shape", () => {
    const s = getState();
    expect(Object.keys(s).sort()).toEqual(Object.keys(initial).sort());
    expect(s.repos).toEqual([]);
    expect(s.curRepo).toBeNull();
    expect(s.booted).toBe(false);
    expect(s.error).toBe("");
    expect(s.activeTab).toBe("context");
    expect(s.metrics).toEqual({
      repos: 0,
      files: 0,
      nodes: 0,
      edges: 0,
      active: 0,
      last: null,
      warnings: [],
      failed: 0,
    });
    expect(s.patch.applyDisabled).toBe(true);
    expect(s.context.empty).toBe(true);
    expect(s.palette).toEqual({ open: false, query: "", index: 0 });
    expect(s.theme).toBe("dark");
    expect(s.stream).toBe("idle");
  });

  it("merges a patch and notifies subscribers exactly once", () => {
    const spy = vi.fn();
    const off = subscribe(spy);
    const next = set({ error: "boom", booted: true });
    expect(next.error).toBe("boom");
    expect(next.booted).toBe(true);
    expect(next.activeTab).toBe("context");
    expect(spy).toHaveBeenCalledTimes(1);
    expect(getState()).toBe(next);
    off();
  });

  it("accepts an updater function for set", () => {
    set((s) => ({ error: s.error + "!" }));
    expect(getState().error).toBe("!");
  });

  it("is a no-op when the updater returns a falsy value", () => {
    const before = getState();
    const spy = vi.fn();
    const off = subscribe(spy);
    expect(set(() => null)).toBe(before);
    expect(getState()).toBe(before);
    expect(spy).not.toHaveBeenCalled();
    off();
  });

  it("patchSlice merges one slice and keeps its siblings", () => {
    patchSlice("patch", { error: "bad file", loading: true });
    expect(getState().patch.error).toBe("bad file");
    expect(getState().patch.loading).toBe(true);
    expect(getState().patch.applyDisabled).toBe(true);
    expect(getState().activeTab).toBe("context");
  });

  it("patchSlice accepts an updater over the current slice", () => {
    patchSlice("palette", (p) => ({ index: p.index + 3 }));
    expect(getState().palette.index).toBe(3);
    expect(getState().palette.query).toBe("");
  });

  it("subscribe returns an unsubscribe that stops notifications", () => {
    const spy = vi.fn();
    const off = subscribe(spy);
    set({ error: "one" });
    expect(spy).toHaveBeenCalledTimes(1);
    off();
    set({ error: "two" });
    expect(spy).toHaveBeenCalledTimes(1);
  });

  it("keeps one stable snapshot identity between writes", () => {
    const first = getState();
    expect(getState()).toBe(first);
    const second = set({ error: "changed" });
    expect(getState()).toBe(second);
    expect(getState()).toBe(second);
    expect(second).not.toBe(first);
  });

  it("falls back to defaults when storage is unavailable", async () => {
    vi.resetModules();
    const getItem = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("storage disabled");
    });
    const fresh = await import("./store.js");
    expect(fresh.initial.theme).toBe("dark");
    getItem.mockRestore();
    vi.resetModules();
  });

  it("treats a missing matchMedia as reduced-motion off", async () => {
    vi.resetModules();
    vi.stubGlobal("matchMedia", undefined);
    const fresh = await import("./store.js");
    expect(fresh.initial.reduced).toBe(false);
    vi.unstubAllGlobals();
    vi.resetModules();
  });

  it("honours a reduced-motion preference", async () => {
    vi.resetModules();
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    const fresh = await import("./store.js");
    expect(fresh.initial.reduced).toBe(true);
    vi.unstubAllGlobals();
    vi.resetModules();
  });
});
