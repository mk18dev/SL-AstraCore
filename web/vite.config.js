import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The shell stays tiny and the JS/CSS live under static/assets with content
// hashes, so the edge can cache them for a year and the shell can paint before
// the module script is parsed. Paths stay relative ("./static/assets/...") so
// the same build works at the domain root, under the Pages sub-path and inside
// the exported snapshot.
export default defineConfig({
  base: "./",
  plugins: [react()],
  build: {
    outDir: "dist",
    emptyOutDir: true,
    target: "es2020",
    cssCodeSplit: false,
    assetsDir: "static/assets",
    assetsInlineLimit: 4096,
  },
});
