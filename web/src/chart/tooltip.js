// The hover tooltip's DOM: a bold name, a muted detail line, and a position
// clamped inside the chart box. The engine decides *what* to say; this decides
// how the two parts are built and where they sit.

/**
 * @param {HTMLElement | null} tip the positioned container inside the chart
 */
export function createTooltip(tip) {
  /** @type {HTMLElement | null} */
  let nameEl = null;
  /** @type {HTMLElement | null} */
  let metaEl = null;

  const ready = () => {
    if (!tip) return false;
    if (nameEl && metaEl && tip.contains(nameEl)) return true;
    tip.textContent = "";
    nameEl = document.createElement("b");
    metaEl = document.createElement("span");
    tip.append(nameEl, metaEl);
    return true;
  };

  return {
    /**
     * @param {{ name: string, meta: string, clientX: number, clientY: number,
     *           box: DOMRect }} at
     */
    show({ name, meta, clientX, clientY, box }) {
      if (!ready()) return;
      nameEl.textContent = name;
      metaEl.textContent = meta;
      tip.style.display = "block";
      tip.style.left = Math.min(box.width - 70, Math.max(70, clientX - box.left)) + "px";
      tip.style.top = Math.max(34, clientY - box.top) + "px";
    },

    hide() {
      if (tip) tip.style.display = "none";
    },
  };
}
