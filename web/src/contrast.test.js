// Contrast is a number, not an opinion, so the gate computes it from
// styles.css rather than from a screenshot: relative luminance per WCAG 2.x,
// the light-theme surfaces each caption can land on, and the splash's own gold
// wash composited over the page colour. If a token or a surface moves, this
// fails before a browser audit has to catch it.
//
// The dark theme is pinned to its exact values: the light fix must not repaint
// the night watch.
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const here = dirname(fileURLToPath(import.meta.url));
const css = readFileSync(resolve(here, "styles.css"), "utf8");

/** The declaration text of one rule, matched by its selector. */
function rule(selector) {
  const start = css.indexOf(`${selector} {`);
  expect(start, `styles.css has no ${selector} rule`).toBeGreaterThan(-1);
  let depth = 0;
  for (let i = css.indexOf("{", start); i < css.length; i++) {
    if (css[i] === "{") depth++;
    if (css[i] === "}") depth--;
    if (depth === 0) return css.slice(start, i + 1);
  }
  throw new Error(`unbalanced rule ${selector}`);
}

/** Custom properties declared in a rule, as raw strings. Comments are dropped
 * first: a token name mentioned in prose is not a declaration. */
function tokens(text) {
  const out = {};
  const declarations = text.replace(/\/\*[\s\S]*?\*\//g, "");
  for (const match of declarations.matchAll(/--([\w-]+)\s*:\s*([^;]+);/g)) {
    out[`--${match[1]}`] = match[2].trim();
  }
  return out;
}

/** An alpha channel as a number: `0.1`, `10%` or absent. */
function alphaOf(raw) {
  if (raw === undefined) return 1;
  const text = String(raw);
  return text.endsWith("%") ? Number(text.slice(0, -1)) / 100 : Number(text);
}

/**
 * `#rgb`, `#rrggbb`, `rgb(...)` or `rgb(r g b / a)` into { r, g, b, a }.
 * Anything unreadable throws: a silent fallback would hide a broken token.
 */
function color(value) {
  const text = String(value).trim();
  if (text.startsWith("#")) {
    const hex = text.slice(1);
    const full = hex.length === 3 ? [...hex].map((ch) => ch + ch).join("") : hex;
    if (full.length !== 6) throw new Error(`bad hex ${value}`);
    return {
      r: parseInt(full.slice(0, 2), 16),
      g: parseInt(full.slice(2, 4), 16),
      b: parseInt(full.slice(4, 6), 16),
      a: 1,
    };
  }
  const match = text.match(/rgba?\(([^)]+)\)/);
  if (!match) throw new Error(`bad colour ${value}`);
  const parts = match[1]
    .split(/[\s,/]+/)
    .filter(Boolean)
    .map(Number);
  return {
    r: parts[0],
    g: parts[1],
    b: parts[2],
    a: alphaOf(match[1].includes(" / ") ? match[1].split("/")[1] : parts[3]),
  };
}

/** WCAG relative luminance of an sRGB colour. */
function luminance({ r, g, b }) {
  const channel = (c) => {
    const v = c / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
}

function contrast(one, two) {
  const a = luminance(one);
  const b = luminance(two);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

/** Paint a translucent layer over an opaque surface. */
function over(layer, surface) {
  const a = layer.a ?? 1;
  return {
    r: layer.r * a + surface.r * (1 - a),
    g: layer.g * a + surface.g * (1 - a),
    b: layer.b * a + surface.b * (1 - a),
    a: 1,
  };
}

const dark = tokens(rule(":root"));
const light = { ...dark, ...tokens(rule('[data-theme="light"]')) };

const round = (value) => Math.round(value * 100) / 100;

describe("theme contrast", () => {
  it("keeps every light surface a caption can land on above 4.5:1", () => {
    // --panel and --bg-deep are the same white; --raise and --hover are the
    // darkest papers, so they are the worst case for dark ink.
    const surfaces = ["--bg", "--panel", "--panel-2", "--raise", "--hover"].map((name) => [
      name,
      color(light[name]),
    ]);
    for (const token of ["--mute", "--dim"]) {
      const ink = color(light[token]);
      const ratios = surfaces.map(([name, surface]) => {
        const ratio = round(contrast(ink, surface));
        expect(ratio, `${token} on ${name}`).toBeGreaterThanOrEqual(4.5);
        return ratio;
      });
      // A caption token that only just clears the floor is one shade away from
      // failing; keep a real margin over the whole surface set.
      expect(Math.min(...ratios)).toBeGreaterThanOrEqual(4.5);
    }
    // Body text is pinned well above AA so a future tint of --text is caught.
    for (const [name, surface] of surfaces) {
      expect(round(contrast(color(light["--text"]), surface)), `--text on ${name}`).toBeGreaterThan(
        7,
      );
    }
  });

  it("keeps the splash credit line above 4.5:1 on the gold wash it sits on", () => {
    // The credit line is 11px normal weight, so the AA floor is 4.5:1. Its
    // backdrop is not plain --bg: .boot::before lays two translucent radials
    // over it, which is why the audit could not resolve the colour before the
    // aura became a pseudo-element. Both stops are read from the stylesheet.
    const aura = rule(".boot::before");
    expect(aura).toContain("radial-gradient");
    expect(aura).not.toContain(".boot-aura");

    const layers = [...aura.matchAll(/rgba?\(([^)]+)\)/g)].map((m) => color(m[0]));
    const washes = layers.filter((layer) => layer.a > 0 && layer.a < 1);
    // gold-soft from the token plus the literal cyan stop.
    washes.push(color(light["--gold-soft"]));
    expect(washes.length).toBeGreaterThanOrEqual(2);

    const paper = color(light["--bg"]);
    const credit = color(light["--mute"]);
    const ratios = washes.map((wash) => round(contrast(credit, over(wash, paper))));
    expect(Math.min(...ratios)).toBeGreaterThanOrEqual(4.5);

    // The credit line must actually use the muted token at 11px, or the maths
    // above is about a colour the splash never paints.
    const label = rule(".boot-maker-label");
    expect(label).toContain("color: var(--mute)");
    expect(label).toContain("font-size: 11px");
  });

  it("leaves the dark theme exactly as it was", () => {
    // "Do not change the dark theme's look" as an assertion, not a promise.
    expect(dark["--bg"]).toBe("#080b16");
    expect(dark["--bg-deep"]).toBe("#05070f");
    expect(dark["--panel"]).toBe("#0f1326");
    expect(dark["--text"]).toBe("#eef1fb");
    expect(dark["--dim"]).toBe("#b6bddf");
    expect(dark["--mute"]).toBe("#8b93ba");
    expect(dark["--gold"]).toBe("#e2b569");

    const surfaces = ["--bg", "--panel", "--raise", "--hover"].map((name) => color(dark[name]));
    for (const token of ["--mute", "--dim"]) {
      for (const surface of surfaces) {
        expect(round(contrast(color(dark[token]), surface))).toBeGreaterThanOrEqual(4.5);
      }
    }
  });
});
