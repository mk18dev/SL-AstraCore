// The dashboard ships one stylesheet, inlined into the single HTML file, so it
// is worth linting like source rather than treating as generated output.
export default {
  extends: ["stylelint-config-standard"],
  rules: {
    // The sheet is organised by component, not by selector specificity; the
    // ordering rule reports every later section that reuses a base selector.
    "no-descending-specificity": null,
    // The design tokens and a handful of state classes predate this lint pass;
    // shape is enforced by review, not by a name regex.
    "selector-class-pattern": null,
    "custom-property-pattern": null,
    "keyframes-name-pattern": null,
    // Component sections repeat longhands deliberately for readability.
    "declaration-block-no-redundant-longhand-properties": null,
    "shorthand-property-no-redundant-values": null,
    // The ids are the browser suite's DOM contract (#gCanvas, #themeToggle,
    // #paletteBtn); renaming them to satisfy a casing rule would break it.
    "selector-id-pattern": null,
    // The sheet layers component rules and then a trailing "overrides" block on
    // purpose; merging them would reorder the cascade and change the design.
    "no-duplicate-selectors": null,
  },
};
