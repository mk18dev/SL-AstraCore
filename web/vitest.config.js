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
    // Reuse workers across the four files instead of one fresh environment per
    // file; the modules share globals, so this is also the fairer model.
    pool: "threads",
    maxWorkers: 2,
    isolate: false,
    coverage: {
      provider: "v8",
      reporter: ["text", "html", "json-summary"],
      include: ["src/store.js", "src/format.js", "src/api.js"],
      thresholds: {
        statements: 80,
        branches: 75,
        functions: 80,
        lines: 80,
      },
    },
  },
});
