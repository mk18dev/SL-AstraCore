// Flat config for the dashboard source. The build output (dist) and the
// committed single-file bundle are generated artefacts, so they are ignored.
import js from "@eslint/js";
import react from "eslint-plugin-react";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";

export default [
  {
    ignores: ["dist/**", "node_modules/**", "coverage/**"],
  },
  {
    files: ["src/**/*.{js,jsx}"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      globals: { ...globals.browser, ...globals.node },
      parserOptions: { ecmaFeatures: { jsx: true } },
    },
    plugins: {
      react,
      "react-hooks": reactHooks,
    },
    settings: {
      react: { version: "detect" },
    },
    rules: {
      ...js.configs.recommended.rules,
      ...react.configs.flat.recommended.rules,
      ...react.configs.flat["jsx-runtime"].rules,
      ...reactHooks.configs["recommended-latest"].rules,
      // React 19 uses the automatic JSX runtime: React is never in scope.
      "react/react-in-jsx-scope": "off",
      // The app is plain JSX with no runtime prop-type validation and no
      // `prop-types` dependency. Typing is added incrementally through the
      // checked modules (see tsconfig.json), so prop validation is not the
      // mechanism this codebase relies on.
      "react/prop-types": "off",
    },
  },
  {
    // Build scripts and Node-side config run outside the browser.
    files: ["*.config.js", "build.mjs"],
    languageOptions: {
      ecmaVersion: "latest",
      sourceType: "module",
      globals: { ...globals.node },
    },
    rules: { ...js.configs.recommended.rules },
  },
  {
    files: ["src/**/*.test.js"],
    languageOptions: {
      globals: { ...globals.vitest },
    },
  },
];
