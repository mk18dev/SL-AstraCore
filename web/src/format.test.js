import { afterEach, describe, expect, it, vi } from "vitest";
import { ago, fileName, fmt, keyAtRestLabel, typeColor, typeName, TYPE_COLOR } from "./format.js";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("typeName", () => {
  it("maps a numeric node type to its name", () => {
    expect(typeName(1)).toBe("File");
    expect(typeName(2)).toBe("Function");
    expect(typeName(8)).toBe("Vault Concept");
  });

  it("maps a numeric string to its name", () => {
    expect(typeName("3")).toBe("Class");
  });

  it("capitalises an unknown string type", () => {
    expect(typeName("widget")).toBe("Widget");
  });

  it("falls back to Node for an unmapped number", () => {
    expect(typeName(999)).toBe("Node");
  });

  it("stringifies an undefined type", () => {
    expect(typeName(undefined)).toBe("Undefined");
  });
});

describe("typeColor", () => {
  it("returns the palette colour for a known type", () => {
    expect(typeColor("File")).toBe(TYPE_COLOR.File);
    expect(typeColor(2)).toBe(TYPE_COLOR.Function);
  });

  it("falls back to the muted colour for an unknown type", () => {
    expect(typeColor("sprocket")).toBe("#8891b8");
  });
});

describe("fmt", () => {
  it("formats a number with the current locale", () => {
    expect(fmt(1234)).toBe((1234).toLocaleString());
    expect(fmt(0)).toBe("0");
  });

  it("treats null and undefined as zero", () => {
    expect(fmt(null)).toBe("0");
    expect(fmt(undefined)).toBe("0");
  });
});

describe("ago", () => {
  const NOW = Date.parse("2026-01-01T12:00:00Z");

  const at = (ms) => new Date(NOW - ms).toISOString();

  it("renders an em dash when there is no timestamp", () => {
    expect(ago("")).toBe("\u2014");
    expect(ago(null)).toBe("\u2014");
  });

  it("renders seconds, minutes, hours and days", () => {
    vi.spyOn(Date, "now").mockReturnValue(NOW);
    expect(ago(at(30 * 1000))).toBe("30s ago");
    expect(ago(at(5 * 60 * 1000))).toBe("5m ago");
    expect(ago(at(2 * 60 * 60 * 1000))).toBe("2h ago");
    expect(ago(at(3 * 24 * 60 * 60 * 1000))).toBe("3d ago");
  });

  it("rounds to the nearest whole unit", () => {
    vi.spyOn(Date, "now").mockReturnValue(NOW);
    expect(ago(at(90 * 1000))).toBe("2m ago");
    expect(ago(at(59 * 1000))).toBe("59s ago");
  });
});

describe("fileName", () => {
  it("takes the last POSIX segment", () => {
    expect(fileName("/home/me/project/main.py")).toBe("main.py");
  });

  it("takes the last Windows segment", () => {
    expect(fileName("C:\\work\\project\\main.py")).toBe("main.py");
  });

  it("handles empty input", () => {
    expect(fileName("")).toBe("");
    expect(fileName(null)).toBe("");
  });
});

describe("keyAtRestLabel", () => {
  it("describes every storage scheme", () => {
    expect(keyAtRestLabel("keyring")).toContain("credential store");
    expect(keyAtRestLabel("dpapi")).toContain("DPAPI");
    expect(keyAtRestLabel("environment")).toContain("ASTRA_API_KEY");
    expect(keyAtRestLabel("plain")).toContain("owner-only file");
  });

  it("falls back for an unknown scheme", () => {
    expect(keyAtRestLabel("something-else")).toBe("saved");
    expect(keyAtRestLabel(undefined)).toBe("saved");
  });
});
