// The splash contract, asserted rather than eyeballed.
//
// The screen it replaces had three defects worth naming: a made-up progress
// number, a skip control a thumb could not hit, and an animation runtime that
// competed with the boot it was decorating. Each one is a test here. The
// source guards at the bottom hold the build honest, because the interesting
// part of a splash is what it *stops* shipping.
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { BootScreen } from "./BootScreen.jsx";
import { initial, set } from "./store.js";

const here = dirname(fileURLToPath(import.meta.url));
const read = (name) => readFileSync(resolve(here, name), "utf8");

const STAGES = ["در حال آماده‌سازی فونت", "در حال اتصال به رصدخانه"];

let host;
let root;

async function mount(overrides = {}) {
  set(() => ({ ...initial, ...overrides }));
  document.body.innerHTML =
    '<div class="wrap"><select id="repoSelect"></select></div><div id="host"></div>';
  host = document.getElementById("host");
  root = createRoot(host);
  await act(async () => {
    root.render(<BootScreen />);
  });
  return host;
}

const boot = () => document.querySelector('[data-testid="boot"]');
const stage = () => document.querySelector('[data-testid="boot-stage"]');

function key(name) {
  act(() => {
    window.dispatchEvent(
      new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true }),
    );
  });
}

async function leave() {
  await act(async () => {
    vi.advanceTimersByTime(400);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(async () => {
  if (root) await act(async () => root.unmount());
  root = null;
  vi.useRealTimers();
  vi.restoreAllMocks();
  sessionStorage.clear();
  document.body.innerHTML = "";
});

describe("boot screen", () => {
  it("is a modal dialog with the emblem, the maker's mark and nine wave bars", async () => {
    const el = await mount();
    expect(el.querySelector('[data-testid="boot"]')?.getAttribute("role")).toBe("dialog");
    expect(boot()?.getAttribute("aria-modal")).toBe("true");
    expect(boot()?.getAttribute("aria-label")).toBeTruthy();
    expect(el.querySelectorAll(".boot-wave-bar")).toHaveLength(9);
    expect(el.querySelector(".boot-maker-name")?.textContent).toBe("MK18.DEV");
    expect(el.querySelector(".boot-word")?.textContent).toBe("ASTRACORE");
  });

  it("names the real wait and never a made-up percentage", async () => {
    const el = await mount();
    // No progressbar role, no "NN%" string, no step counter: the stage text is
    // one of the two waits the boot actually performs.
    expect(el.querySelector('[role="progressbar"]')).toBeNull();
    expect(el.textContent).not.toMatch(/\d\s*%/);
    expect(STAGES).toContain(stage()?.textContent);
    expect(stage()?.getAttribute("data-step")).toBe("1");
  });

  it("advances to «آماده» only when the first status payload has arrived", async () => {
    await mount({ booted: false });
    expect(stage()?.textContent).not.toBe("آماده");
    await act(async () => {
      set({ booted: true });
    });
    expect(stage()?.textContent).toBe("آماده");
  });

  it("ships one skip control with a Persian name, focused on arrival", async () => {
    const el = await mount();
    const controls = el.querySelectorAll('[data-testid="boot"] button');
    expect(controls).toHaveLength(1);
    expect(controls[0].getAttribute("aria-label")).toBe("رد کردن");
    expect(document.activeElement).toBe(controls[0]);
  });

  it("makes the console inert while it is up, and live again after", async () => {
    const shell = () => document.querySelector(".wrap")?.hasAttribute("inert") ?? null;
    await mount();
    expect(shell()).toBe(true);
    await act(async () => {
      document.querySelector('[data-testid="boot-skip"]').click();
    });
    await leave();
    expect(boot()).toBeNull();
    expect(shell()).toBe(false);
  });

  it("marks the session seen and hands focus to the console on the way out", async () => {
    await mount();
    await act(async () => {
      document.querySelector('[data-testid="boot-skip"]').click();
    });
    expect(sessionStorage.getItem("astra.boot.seen")).toBe("1");
    await leave();
    expect(boot()).toBeNull();
    expect(document.activeElement).toBe(document.getElementById("repoSelect"));
  });

  it.each([["Escape"], ["Enter"], [" "]])("dismisses on %s", async (name) => {
    await mount();
    key(name);
    expect(boot()?.getAttribute("data-phase")).toBe("leaving");
    await leave();
    expect(boot()).toBeNull();
  });

  it("does not treat Tab as a dismissal", async () => {
    await mount();
    key("Tab");
    expect(boot()?.getAttribute("data-phase")).toBe("loading");
  });

  it("names the step in progress, never the one it is waiting on next", async () => {
    // A face that never resolves holds the splash on its first step; the live
    // region must describe the font work that is actually running.
    Object.defineProperty(document, "fonts", {
      configurable: true,
      value: { load: () => new Promise(() => {}) },
    });
    await mount({ booted: false });
    expect(stage()?.textContent).toBe("در حال آماده‌سازی فونت");
    expect(stage()?.getAttribute("data-step")).toBe("0");
    await act(async () => {
      vi.advanceTimersByTime(700);
    });
    // The face gave up; now the status payload is what is pending.
    expect(stage()?.textContent).toBe("در حال اتصال به رصدخانه");
    expect(stage()?.getAttribute("data-step")).toBe("1");
    await act(async () => {
      set({ booted: true });
    });
    expect(stage()?.textContent).toBe("آماده");
    delete document.fonts;
  });

  it("keeps Tab and Shift+Tab inside the dialog", async () => {
    // The skip link lives in the shell and the skip button is the only control
    // in the dialog, so a Tab that escaped would land on the page behind.
    await mount();
    const skip = document.querySelector('[data-testid="boot-skip"]');
    for (const shift of [false, true]) {
      const event = new KeyboardEvent("keydown", {
        key: "Tab",
        shiftKey: shift,
        bubbles: true,
        cancelable: true,
      });
      act(() => {
        document.activeElement.dispatchEvent(event);
      });
      // The move is cancelled, not followed: focus never leaves the dialog.
      expect(event.defaultPrevented).toBe(true);
      expect(document.activeElement).toBe(skip);
      expect(boot()?.getAttribute("data-phase")).toBe("loading");
    }
  });

  it("pulls focus back when something focuses the page behind", async () => {
    await mount();
    const behind = document.getElementById("repoSelect");
    act(() => {
      behind.dispatchEvent(new FocusEvent("focusin", { bubbles: true }));
    });
    expect(document.activeElement).toBe(document.querySelector('[data-testid="boot-skip"]'));
  });

  it("dismisses on a pointer press anywhere", async () => {
    await mount();
    await act(async () => {
      window.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
    });
    expect(boot()?.getAttribute("data-phase")).toBe("leaving");
    await leave();
    expect(boot()).toBeNull();
  });

  it("leaves within one beat when motion is reduced", async () => {
    vi.spyOn(window, "matchMedia").mockReturnValue({
      matches: true,
      media: "(prefers-reduced-motion: reduce)",
      addEventListener() {},
      removeEventListener() {},
      addListener() {},
      removeListener() {},
      onchange: null,
      dispatchEvent: () => false,
    });
    await mount();
    // Still up just before the beat ends, gone right after: no fade to wait on.
    await act(async () => {
      vi.advanceTimersByTime(150);
    });
    expect(boot()?.getAttribute("data-phase")).toBe("loading");
    await act(async () => {
      vi.advanceTimersByTime(60);
    });
    expect(boot()).toBeNull();
    expect(document.querySelector(".wrap")?.hasAttribute("inert")).toBe(false);
    expect(sessionStorage.getItem("astra.boot.seen")).toBe("1");
  });

  it("settles the font step when the face resolves", async () => {
    const load = vi.fn(() => Promise.resolve([]));
    Object.defineProperty(document, "fonts", { configurable: true, value: { load } });
    await mount();
    expect(load).toHaveBeenCalledWith("16px Paladins");
    expect(stage()?.getAttribute("data-step")).toBe("1");
    delete document.fonts;
  });

  it("settles the font step even when the face fails or cannot be asked for", async () => {
    Object.defineProperty(document, "fonts", {
      configurable: true,
      value: { load: () => Promise.reject(new Error("no face")) },
    });
    await mount();
    expect(stage()?.getAttribute("data-step")).toBe("1");

    // A browser that exposes only `ready` (no `load`) is still not waited on.
    Object.defineProperty(document, "fonts", {
      configurable: true,
      value: { ready: Promise.resolve() },
    });
    await mount();
    expect(stage()?.getAttribute("data-step")).toBe("1");
    delete document.fonts;
  });

  it("stops waiting for a face that never answers", async () => {
    Object.defineProperty(document, "fonts", {
      configurable: true,
      value: { load: () => new Promise(() => {}) },
    });
    await mount();
    expect(stage()?.getAttribute("data-step")).toBe("0");
    await act(async () => {
      vi.advanceTimersByTime(700);
    });
    expect(stage()?.getAttribute("data-step")).toBe("1");
    delete document.fonts;
  });

  it("survives storage that throws, and still closes", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    await mount();
    expect(boot()).not.toBeNull();
    await act(async () => {
      document.querySelector('[data-testid="boot-skip"]').click();
    });
    await leave();
    expect(boot()).toBeNull();
  });

  it("falls back when storage access and the media query both throw", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(window, "matchMedia").mockImplementation(() => {
      throw new Error("no media query list");
    });
    await mount({ booted: true });
    expect(boot()?.getAttribute("data-phase")).toBe("loading");
    await act(async () => {
      vi.advanceTimersByTime(1500);
    });
    expect(boot()?.getAttribute("data-phase")).toBe("leaving");
  });

  it("never covers the console for longer than its cap", async () => {
    await mount({ booted: false });
    await act(async () => {
      vi.advanceTimersByTime(2600);
    });
    expect(boot()?.getAttribute("data-phase")).toBe("leaving");
    await leave();
    expect(boot()).toBeNull();
  });

  it("closes early once the boot has settled and the beat is spent", async () => {
    await mount({ booted: false });
    await act(async () => {
      set({ booted: true });
    });
    // First visit: the minimum is 1400ms; nothing before that closes it.
    await act(async () => {
      vi.advanceTimersByTime(1000);
    });
    expect(boot()?.getAttribute("data-phase")).toBe("loading");
    await act(async () => {
      vi.advanceTimersByTime(500);
    });
    expect(boot()?.getAttribute("data-phase")).toBe("leaving");
  });

  it("is shorter on a repeat visit in the same session", async () => {
    sessionStorage.setItem("astra.boot.seen", "1");
    await mount({ booted: true });
    await act(async () => {
      vi.advanceTimersByTime(500);
    });
    expect(boot()?.getAttribute("data-phase")).toBe("leaving");
  });
});

describe("splash source guards", () => {
  it("mounts from the shell, so App stays independently mountable", () => {
    expect(read("main.jsx")).toContain("<BootScreen />");
    expect(read("App.jsx")).not.toContain("BootScreen");
  });

  it("ships the Paladins face from its own file, not a CDN", () => {
    const css = read("styles.css");
    expect(css).toMatch(/@font-face\s*{[^}]*font-family:\s*"?Paladins"?/);
    expect(css).toMatch(/url\("\.\/fonts\/paladins-mark\.woff2"\)/);
    expect(css).not.toMatch(/fonts\.googleapis|fonts\.gstatic/);
  });

  it("gives the skip control a 44px target", () => {
    const css = read("styles.css");
    const block = css.slice(css.indexOf(".boot-skip {"), css.indexOf(".boot-skip svg"));
    expect(block).toContain("width: 44px");
    expect(block).toContain("height: 44px");
  });

  it("paints the aura behind the words, so a contrast audit can resolve them", () => {
    // As a child div the aura overlapped the credit line and axe reported it
    // "incomplete" for ever; as a ::before the .boot paper colour is the
    // computed backdrop and the ratio is actually verified.
    const css = read("styles.css");
    expect(css).toContain(".boot::before");
    expect(css).not.toContain(".boot-aura");
    expect(read("BootScreen.jsx")).not.toContain("boot-aura");
  });

  it("animates the wave with keyframes, not an animation runtime", () => {
    const pkg = JSON.parse(read("../package.json"));
    const deps = { ...pkg.dependencies, ...pkg.devDependencies };
    expect(deps["framer-motion"]).toBeUndefined();
    expect(read("styles.css")).toContain("@keyframes boot-wave");
    expect(read("BootScreen.jsx")).not.toContain("framer-motion");
  });
});
