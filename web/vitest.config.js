import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  test: {
    // happy-dom instead of jsdom: these modules touch very little of the DOM,
    // and a jsdom environment costs 20-45s per worker on this checkout against
    // ~0.1s of assertions, which showed up as worker-startup timeouts rather
    // than as test failures. The two dialogs happy-dom omits are shimmed in
    // test-setup.js so they remain spy-able.
    environment: "happy-dom",
    globals: true,
    include: ["src/**/*.test.{js,jsx}"],
    setupFiles: ["src/test-setup.js"],
    // One fresh module registry per file. Sharing workers (isolate: false) made
    // suites depend on file order: a file that mocks controllers.js or chart.js
    // poisoned the next file's real modules in the same worker.
    pool: "threads",
    maxWorkers: 2,
    isolate: true,
    coverage: {
      provider: "v8",
      reporter: ["text", "html", "json-summary", "json"],
      // Every shipped module is in the denominator. Docs-level files (the
      // entry point and the test harness itself) are not product code.
      include: ["src/**/*.{js,jsx}"],
      exclude: ["**/*.test.*", "src/test-setup.js", "src/main.jsx"],
      // Floors, not targets: CI fails if any number drops below the value it
      // was at when the suite was last measured. Measured on the current suite:
      // statements 96.29, branches 86.46, functions 97.55, lines 98.44. Each
      // gate sits just under its measured value and must only ratchet up.
      thresholds: {
        statements: 96,
        branches: 86,
        functions: 97,
        lines: 98,
      },
    },
  },
});
