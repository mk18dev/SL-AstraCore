// App owns the global keyboard contract and the boot handshake. The views have
// their own suites, so every controller is replaced with a spy here: what is
// asserted is which shortcut calls which action, and that boot runs exactly
// once even when the store updates.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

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
  }),
}));

// Only the App-level actions are spied on; the rest of the module stays real so
// the dock panes and the toolbar keep their genuine handlers.
vi.mock("./controllers.js", async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    boot: vi.fn(),
    closeAddModal: vi.fn(),
    closePalette: vi.fn(),
    closeProviderModal: vi.fn(),
    openAddModal: vi.fn(),
    openDialog: vi.fn(() => null),
    openPalette: vi.fn(),
    showTab: vi.fn(),
    trapFocus: vi.fn(),
  };
});

import App from "./App.jsx";
import { initial, set } from "./store.js";
import {
  boot,
  closeAddModal,
  closePalette,
  closeProviderModal,
  openAddModal,
  openPalette,
  showTab,
} from "./controllers.js";

let host;
let root;

async function mount(overrides = {}) {
  set(() => ({ ...initial, ...overrides }));
  document.body.innerHTML = "";
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  await act(async () => {
    root.render(<App />);
  });
  return host;
}

function key(target, key, extra = {}) {
  act(() => {
    target.dispatchEvent(
      new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...extra }),
    );
  });
}

beforeEach(() => {
  HTMLCanvasElement.prototype.getContext = () => ({
    setTransform: () => {},
    clearRect: () => {},
    beginPath: () => {},
    closePath: () => {},
    moveTo: () => {},
    lineTo: () => {},
    quadraticCurveTo: () => {},
    arc: () => {},
    rect: () => {},
    fill: () => {},
    stroke: () => {},
    fillRect: () => {},
    fillText: () => {},
    save: () => {},
    restore: () => {},
    measureText: () => ({ width: 8 }),
  });
  document.documentElement.dataset.theme = "";
  vi.clearAllMocks();
});

afterEach(async () => {
  if (root) await act(async () => root.unmount());
  root = null;
  document.body.innerHTML = "";
});

describe("App", () => {
  it("renders every panel and boots once", async () => {
    await mount({ repos: [] });
    expect(boot).toHaveBeenCalledTimes(1);
    expect(host.querySelector("#workspace")).not.toBeNull();
    expect(host.querySelector("#mAdd")).not.toBeNull();
    expect(host.querySelector("#mProvider")).not.toBeNull();
    expect(host.querySelector("#palette")).not.toBeNull();
    expect(host.querySelector(".skip-link")).not.toBeNull();
  });

  it("reflects the store theme on the document", async () => {
    await mount({ theme: "light" });
    expect(document.documentElement.dataset.theme).toBe("light");
  });

  it("opens the palette with Ctrl K and the add dialog with Ctrl N", async () => {
    await mount();
    key(document, "k", { ctrlKey: true });
    expect(openPalette).toHaveBeenCalled();
    key(document, "N", { metaKey: true });
    expect(openAddModal).toHaveBeenCalled();
  });

  it("focuses the explorer filter when / is pressed outside a field", async () => {
    await mount();
    const field = host.querySelector("#explorerFilter");
    key(document, "/");
    expect(document.activeElement).toBe(field);
  });

  it("switches to a dock panel with the number keys", async () => {
    await mount();
    key(document, "3");
    expect(showTab).toHaveBeenCalledWith("patch");
  });

  it("ignores shortcuts while the user types in a field", async () => {
    await mount();
    const input = host.querySelector("#explorerFilter");
    act(() => input.focus());
    key(input, "/");
    key(input, "4");
    expect(showTab).not.toHaveBeenCalled();
  });

  it("ignores the single-key shortcuts while the palette is open", async () => {
    await mount({ palette: { open: true, query: "", index: 0 } });
    key(document, "5");
    expect(showTab).not.toHaveBeenCalled();
  });

  it("closes the topmost overlay with Escape", async () => {
    await mount({ palette: { open: true, query: "", index: 0 } });
    key(document, "Escape");
    expect(closePalette).toHaveBeenCalled();
    expect(closeAddModal).not.toHaveBeenCalled();

    await mount({ addOpen: true });
    key(document, "Escape");
    expect(closeAddModal).toHaveBeenCalled();

    await mount({ provider: { ...initial.provider, open: true } });
    key(document, "Escape");
    expect(closeProviderModal).toHaveBeenCalled();
  });

  it("sends every key press through the focus trap", async () => {
    await mount();
    key(document, "Tab");
    const { trapFocus } = await import("./controllers.js");
    expect(trapFocus).toHaveBeenCalled();
  });
});
