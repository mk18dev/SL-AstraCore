import { afterEach, describe, expect, it, vi } from "vitest";

import {
  activeElement,
  byId,
  documentBody,
  isPageHidden,
  onDocument,
  setThemeAttribute,
  setThemeColor,
  treeRows,
} from "./dom.js";

afterEach(() => {
  document.documentElement.removeAttribute("data-theme");
  document.body.innerHTML = "";
});

describe("the DOM adapter", () => {
  it("finds an element by id and returns null when it is absent", () => {
    document.body.innerHTML = '<div id="hit"></div>';
    expect(byId("hit")).toBe(document.getElementById("hit"));
    expect(byId("missing")).toBeNull();
  });

  it("writes the theme onto the document element", () => {
    setThemeAttribute("light");
    expect(document.documentElement.dataset.theme).toBe("light");
  });

  it("updates the theme-color meta tag when the document has one", () => {
    document.head.insertAdjacentHTML("beforeend", '<meta name="theme-color" content="#000000">');
    setThemeColor("light");
    expect(document.querySelector('meta[name="theme-color"]').getAttribute("content")).toBe(
      "#f2f4fb",
    );
    setThemeColor("dark");
    expect(document.querySelector('meta[name="theme-color"]').getAttribute("content")).toBe(
      "#080b16",
    );
    document.head.querySelector('meta[name="theme-color"]').remove();
    expect(() => setThemeColor("dark")).not.toThrow();
  });

  it("lists tree rows as a real array", () => {
    document.body.innerHTML =
      '<div class="tree-item"></div><div class="tree-item"></div><div class="other"></div>';
    const rows = treeRows();
    expect(Array.isArray(rows)).toBe(true);
    expect(rows).toHaveLength(2);
  });

  it("reports the focused element and whether the page is hidden", () => {
    document.body.innerHTML = "<button id='go'>go</button>";
    document.getElementById("go").focus();
    expect(activeElement()).toBe(document.getElementById("go"));
    expect(isPageHidden()).toBe(false);
  });

  it("registers document listeners with the same options", () => {
    const handler = vi.fn();
    onDocument("visibilitychange", handler, { capture: true });
    document.dispatchEvent(new Event("visibilitychange"));
    expect(handler).toHaveBeenCalledTimes(1);
  });

  it("exposes the body for containment checks", () => {
    expect(documentBody()).toBe(document.body);
  });
});
