// The legend model: which type filters are on, which stars that leaves, and
// the sorted keys the React legend draws from. The drawing lives in JSX; this
// keeps the filtering rule in one place instead of spread through the engine.

/** @param {{ typeName: (type: unknown) => string }} deps */
export function createTypeLegend({ typeName }) {
  /** Filtered-out type names; empty means every star is shown. */
  const hidden = new Set();

  return {
    /** The live set, for callers that only read it. */
    hidden,

    /** Replace the filter set with `types`. */
    apply(types) {
      hidden.clear();
      for (const type of types || []) hidden.add(String(type));
    },

    /** Show everything again (a new graph starts unfiltered). */
    clear() {
      hidden.clear();
    },

    /**
     * Writes 1/0 into `vis` per node and returns how many stars survive the
     * filter, which is the number the stats line reports.
     */
    visible(nodes, vis) {
      let shown = 0;
      for (let i = 0; i < nodes.length; i++) {
        const on = hidden.has(typeName(nodes[i].type)) ? 0 : 1;
        vis[i] = on;
        shown += on;
      }
      return shown;
    },

    /** Sorted type names among the nodes that are currently shown. */
    names(nodes, vis) {
      const types = new Set();
      for (let i = 0; i < nodes.length; i++) if (vis[i]) types.add(typeName(nodes[i].type));
      return [...types].sort();
    },
  };
}
