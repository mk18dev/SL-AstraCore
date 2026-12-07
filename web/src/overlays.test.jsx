// The dialogs and the palette are pure view code: every action they call is
// replaced by a spy, so these tests assert the DOM contract (ids, labels,
// disabled states, aria) and that each control is wired to the right action.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./controllers.js", () => ({
  addRepo: vi.fn(async () => {}),
  applyProviderDefaults: vi.fn(),
  closeAddModal: vi.fn(),
  closePalette: vi.fn(),
  closeProviderModal: vi.fn(),
  dismissToast: vi.fn(),
  movePalette: vi.fn(),
  paletteItems: vi.fn(() => []),
  runPaletteItem: vi.fn(),
  saveProviderConfig: vi.fn(async () => true),
  setPaletteIndex: vi.fn(),
  setPaletteQuery: vi.fn(),
  setProviderField: vi.fn(),
  testProviderConnection: vi.fn(async () => true),
}));

vi.mock("./api.js", () => ({
  promptForToken: vi.fn(() => false),
}));

import { promptForToken } from "./api.js";
import {
  addRepo,
  applyProviderDefaults,
  closeAddModal,
  closePalette,
  closeProviderModal,
  dismissToast,
  movePalette,
  paletteItems,
  runPaletteItem,
  saveProviderConfig,
  setPaletteIndex,
  setPaletteQuery,
  setProviderField,
  testProviderConnection,
} from "./controllers.js";
import { AddModal, Palette, ProviderModal, Toasts, TokenExpired } from "./Overlays.jsx";
import { initial, set } from "./store.js";

let host;
let root;

async function mount(overrides = {}) {
  set(() => ({ ...initial, ...overrides }));
  if (root) await act(async () => root.unmount());
  document.body.innerHTML = "";
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  await act(async () => {
    root.render(
      <>
        <AddModal />
        <ProviderModal />
        <Palette />
        <Toasts />
        <TokenExpired />
      </>,
    );
  });
  return host;
}

function fire(el, type, init = {}) {
  act(() => {
    el.dispatchEvent(new Event(type, { bubbles: true, ...init }));
  });
}

function click(el) {
  act(() => {
    el.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  });
}

function type(el, value) {
  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
  act(() => {
    setter.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

function key(el, name, extra = {}) {
  act(() => {
    el.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, ...extra }));
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  paletteItems.mockReturnValue([]);
});

afterEach(async () => {
  if (root) await act(async () => root.unmount());
  root = null;
  document.body.innerHTML = "";
});

describe("Add repository dialog", () => {
  it("indexes on Enter and on the primary button, clearing the field", async () => {
    await mount({ addOpen: true });
    const input = host.querySelector("#repoPathInput");
    type(input, "F:/projects/new");
    key(input, "Enter");
    await act(async () => {});
    expect(addRepo).toHaveBeenCalledWith("F:/projects/new");
    expect(input.value).toBe("");
    type(input, "F:/projects/two");
    click(host.querySelector(".btn-primary"));
    await act(async () => {});
    expect(addRepo).toHaveBeenLastCalledWith("F:/projects/two");
  });

  it("closes from the header and from Cancel", async () => {
    await mount({ addOpen: true });
    click(host.querySelector("#mAdd .icon-btn"));
    expect(closeAddModal).toHaveBeenCalledTimes(1);
    click(host.querySelector(".btn-ghost"));
    expect(closeAddModal).toHaveBeenCalledTimes(2);
  });
});

describe("Provider dialog", () => {
  const provider = {
    ...initial.provider,
    open: true,
    busy: false,
    message: "Saved",
    keyState: "key stored",
    config: { provider: "anthropic", base_url: "https://api.anthropic.com", model: "claude" },
  };

  it("edits every field and applies protocol defaults on a provider change", async () => {
    await mount({ provider });
    const select = host.querySelector("#providerKind");
    act(() => {
      select.value = "google";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    expect(setProviderField).toHaveBeenCalledWith("provider", "google");
    expect(applyProviderDefaults).toHaveBeenCalledWith(false);

    type(host.querySelector("#providerBaseUrl"), "https://example.test");
    expect(setProviderField).toHaveBeenCalledWith("base_url", "https://example.test");
    type(host.querySelector("#providerModel"), "gemini-pro");
    expect(setProviderField).toHaveBeenCalledWith("model", "gemini-pro");
    type(host.querySelector("#providerApiKey"), "sk-live");
    const clear = host.querySelector("#providerClearKey");
    act(() => {
      clear.checked = true;
      clear.dispatchEvent(new Event("change", { bubbles: true }));
    });
    // The API key never reaches the store through setProviderField.
    expect(setProviderField).not.toHaveBeenCalledWith("api_key", expect.anything());
  });

  it("saves, tests and closes with the typed key and the clear flag", async () => {
    await mount({ provider });
    type(host.querySelector("#providerApiKey"), "sk-typed");
    click(host.querySelectorAll("#mProvider .modal-actions .btn-ghost")[1]);
    expect(saveProviderConfig).toHaveBeenCalledWith("sk-typed", false);
    click(host.querySelector("#mProvider .btn-primary"));
    expect(testProviderConnection).toHaveBeenCalledWith("sk-typed", false);
    click(host.querySelectorAll("#mProvider .modal-actions .btn-ghost")[0]);
    expect(closeProviderModal).toHaveBeenCalled();
  });

  it("disables every control while busy and shows the saved key state", async () => {
    await mount({ provider: { ...provider, busy: true } });
    expect(host.querySelector("#mProvider .modal-box").getAttribute("aria-busy")).toBe("true");
    expect(host.querySelector("#providerKind").disabled).toBe(true);
    expect(host.querySelector("#providerApiKey").disabled).toBe(true);
    expect(host.querySelector("#providerMessage").textContent).toBe("Saved");
    expect(host.querySelector("#providerKeyState").textContent).toBe("key stored");
  });

  it("uses the placeholder that matches the protocol", async () => {
    await mount({ provider });
    expect(host.querySelector("#providerApiKey").placeholder).toBe("Required for this protocol");
    await mount({
      provider: {
        ...provider,
        config: { ...provider.config, provider: "openai-compatible" },
      },
    });
    expect(host.querySelector("#providerApiKey").placeholder).toBe(
      "Leave blank to keep the saved key",
    );
  });
});

describe("command palette", () => {
  const items = [
    { kind: "action", label: "Add repository.", hint: "Ctrl N" },
    { kind: "file", label: "astra/cli.py", hint: "" },
    { kind: "ask", label: 'Build context for "cli"', hint: "" },
  ];

  it("filters on typing and navigates with the arrow keys", async () => {
    paletteItems.mockReturnValue(items);
    await mount({ palette: { open: true, query: "", index: 0 } });
    const input = host.querySelector("#paletteInput");
    type(input, "cli");
    expect(setPaletteQuery).toHaveBeenCalledWith("cli");
    key(input, "ArrowDown");
    expect(movePalette).toHaveBeenCalledWith(1);
    key(input, "ArrowUp");
    expect(movePalette).toHaveBeenCalledWith(-1);
    key(input, "Enter");
    expect(runPaletteItem).toHaveBeenCalledWith(0);
    key(input, "Escape");
    expect(closePalette).toHaveBeenCalled();
  });

  it("labels every kind of result and runs the clicked one", async () => {
    paletteItems.mockReturnValue(items);
    await mount({ palette: { open: true, query: "cli", index: 1 } });
    const rows = host.querySelectorAll(".palette-item");
    expect(rows).toHaveLength(3);
    expect(rows[0].querySelector(".pi-kind").textContent).toBe("action");
    expect(rows[1].querySelector(".pi-kind").textContent).toBe("file");
    expect(rows[2].querySelector(".pi-kind").textContent).toBe("ask");
    expect(rows[2].querySelector(".pi-hint")).toBeNull();
    expect(rows[1].getAttribute("aria-selected")).toBe("true");
    act(() => {
      rows[2].dispatchEvent(new MouseEvent("mousemove", { bubbles: true }));
    });
    expect(setPaletteIndex).toHaveBeenCalledWith(2);
    click(rows[0]);
    expect(runPaletteItem).toHaveBeenCalledWith(0);
    key(rows[2], " ");
    expect(runPaletteItem).toHaveBeenCalledWith(2);
  });

  it("closes from the backdrop", async () => {
    await mount({ palette: { open: true, query: "", index: 0 } });
    click(host.querySelector(".palette-backdrop"));
    expect(closePalette).toHaveBeenCalled();
  });
});

describe("toasts and the token gate", () => {
  it("shows both tones and dismisses each one once", async () => {
    await mount({
      toasts: [
        { id: "a", msg: "saved" },
        { id: "b", msg: "failed", err: true },
        { id: "c", msg: "space" },
      ],
    });
    const rows = host.querySelectorAll(".toast-item");
    expect(rows).toHaveLength(3);
    expect(rows[1].className).toContain("error");
    click(rows[0]);
    key(rows[1], "Enter");
    key(rows[2], " ");
    expect(dismissToast.mock.calls.map((c) => c[0])).toEqual(["a", "b", "c"]);
  });

  it("asks for a token and only reloads when it was accepted", async () => {
    const reload = vi.fn();
    const original = window.location;
    Object.defineProperty(window, "location", {
      configurable: true,
      value: { ...original, reload },
    });
    await mount({ tokenExpired: true });
    click(host.querySelector("#tokenExpired .btn-primary"));
    expect(promptForToken).toHaveBeenCalled();
    expect(reload).not.toHaveBeenCalled();
    promptForToken.mockReturnValue(true);
    click(host.querySelector("#tokenExpired .btn-primary"));
    expect(reload).toHaveBeenCalled();
    Object.defineProperty(window, "location", { configurable: true, value: original });
  });

  it("renders nothing when the token is still valid", async () => {
    await mount({ tokenExpired: false });
    expect(host.querySelector("#tokenExpired")).toBeNull();
  });
});

void fire;
