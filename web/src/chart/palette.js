// The chart's own colour roles. The chart keeps a dark sky in both themes, so
// it cannot follow the shell's ink tokens; these read the --chart-* custom
// properties instead, with the dark defaults as a fallback for a bare canvas.

export const GOLD = "#e2b569";

/**
 * Reads `#rgb`, `#rrggbb` or `rgb()/rgba()` into an [r, g, b] tuple. Anything
 * else falls back to a neutral ink so a broken custom property cannot blank the
 * chart.
 */
export function rgbTriple(value) {
  const text = String(value || "").trim();
  if (text.charAt(0) === "#") {
    const hex = text.slice(1);
    const full =
      hex.length === 3
        ? hex
            .split("")
            .map((ch) => ch + ch)
            .join("")
        : hex;
    if (full.length >= 6) {
      const int = parseInt(full, 16);
      if (Number.isFinite(int)) return [(int >> 16) & 255, (int >> 8) & 255, int & 255];
    }
  }
  const match = text.match(/rgba?\(([^)]+)\)/i);
  if (match) {
    const parts = match[1]
      .split(/[\s,/]+/)
      .filter(Boolean)
      .map(Number);
    if (parts.length >= 3 && parts.slice(0, 3).every((x) => Number.isFinite(x))) {
      return [parts[0], parts[1], parts[2]];
    }
  }
  return [206, 214, 242];
}

export const rgba = (rgb, alpha) => `rgba(${rgb[0]},${rgb[1]},${rgb[2]},${alpha})`;

/**
 * The palette for one theme, read off the document element. Called on mount and
 * again whenever `data-theme` changes.
 */
export function readPalette(root = document.documentElement) {
  const cs = getComputedStyle(root);
  const pick = (name, fallback) => cs.getPropertyValue(name) || fallback;
  return {
    bg: rgbTriple(pick("--chart-bg", "#05070f")),
    line: rgbTriple(pick("--chart-line", "#252d55")),
    mute: rgbTriple(pick("--chart-mute", "#8b93ba")),
    dim: rgbTriple(pick("--chart-dim", "#b6bddf")),
    ink: rgbTriple(pick("--chart-ink", "#eef1fb")),
    strong: rgbTriple(pick("--chart-strong", "#d8def5")),
    edge: rgbTriple(pick("--chart-edge", "#4a445f")),
    gold: rgbTriple(pick("--chart-gold", GOLD)),
    cyan: rgbTriple(pick("--cyan", "#6ad6ee")),
    violet: rgbTriple(pick("--violet", "#a68bff")),
  };
}
