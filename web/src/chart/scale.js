// Camera maths: fitting the settled cloud into the canvas, and the two ways a
// factor turns into a new scale plus a new pan (centred zoom for the buttons
// and the keyboard, anchored zoom for a wheel or a pinch).

export const MIN_SCALE = 0.25;
export const MAX_SCALE = 5;

/** Keep a scale inside the range the wheel and the buttons share. */
export const clampScale = (value) => Math.max(MIN_SCALE, Math.min(MAX_SCALE, value));

/**
 * The transform that frames every visible star inside `w`x`h` with a pad,
 * capped so a single star cannot be blown up to a wall of pixels.
 *
 * @param {{ w: number, h: number, n: number, vis: Uint8Array, px: Float32Array,
 *           py: Float32Array }} view
 * @returns {{ sc: number, vx: number, vy: number } | null} null when there is
 *          nothing visible to frame.
 */
export function fitTransform({ w, h, n, vis, px, py }) {
  if (!w || !h || !n) return null;
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (let i = 0; i < n; i++) {
    if (!vis[i]) continue;
    if (px[i] < minX) minX = px[i];
    if (py[i] < minY) minY = py[i];
    if (px[i] > maxX) maxX = px[i];
    if (py[i] > maxY) maxY = py[i];
  }
  if (!isFinite(minX)) return null;
  const pad = Math.max(26, Math.min(64, Math.min(w, h) * 0.14));
  const bw = Math.max(24, maxX - minX);
  const bh = Math.max(24, maxY - minY);
  const sc = Math.max(0.28, Math.min(3, Math.min((w - pad * 2) / bw, (h - pad * 2) / bh))) * 0.94;
  return { sc, vx: w / 2 - sc * ((minX + maxX) / 2), vy: h / 2 - sc * ((minY + maxY) / 2) };
}

/**
 * Zoom about a fixed screen point: the star under the cursor stays under it.
 * Returns null when the scale is already clamped at the requested end.
 */
export function zoomAbout({ sc, vx, vy }, factor, cx, cy) {
  const next = clampScale(sc * factor);
  if (next === sc) return null;
  return {
    sc: next,
    vx: cx - (cx - vx) * (next / sc),
    vy: cy - (cy - vy) * (next / sc),
  };
}
