import { useEffect, useLayoutEffect, useRef } from "react";
import { Sprite } from "./ui.jsx";
import { Stats } from "./Stats.jsx";
import { Topbar } from "./Topbar.jsx";
import { Explorer } from "./Explorer.jsx";
import { ChartPanel, Inspector } from "./Workspace.jsx";
import { Dock } from "./Dock.jsx";
import { Footer } from "./Footer.jsx";
import { AddModal, Palette, ProviderModal, Toasts } from "./Overlays.jsx";
import { useStore } from "./store.js";
import { activeElement, byId, offDocument, onDocument, setThemeAttribute } from "./dom.js";
import {
  TAB_ORDER,
  boot,
  closeAddModal,
  closePalette,
  closeProviderModal,
  openAddModal,
  openDialog,
  openPalette,
  showTab,
  trapFocus,
} from "./controllers.js";

export default function App() {
  const s = useStore();
  const booted = useRef(false);

  useEffect(() => {
    if (booted.current) return;
    booted.current = true;
    boot();
    return () => {};
  }, []);

  useLayoutEffect(() => {
    setThemeAttribute(s.theme);
  }, [s.theme]);

  useEffect(() => {
    const onKey = (e) => {
      const el = activeElement();
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(el?.tagName || "") || !!el?.isContentEditable;
      trapFocus(e, openDialog());
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        openPalette();
        return;
      }
      if (!typing && !s.palette.open && e.key === "/") {
        e.preventDefault();
        byId("explorerFilter")?.focus();
        return;
      }
      if (!typing && !s.palette.open && /^[1-7]$/.test(e.key)) {
        showTab(TAB_ORDER[Number(e.key) - 1]);
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "n") {
        e.preventDefault();
        openAddModal();
        return;
      }
      if (e.key === "Escape") {
        if (s.palette.open) closePalette();
        else if (s.addOpen) closeAddModal();
        else if (s.provider.open) closeProviderModal();
      }
    };
    onDocument("keydown", onKey);
    return () => offDocument("keydown", onKey);
  }, [s.palette.open, s.addOpen, s.provider.open]);

  return (
    <>
      <Sprite />
      <div className="wrap">
        {/* The skip link belongs to the shell: outside .wrap the splash's
            `inert` would not cover it and Tab could leave the dialog. */}
        <a className="skip-link" href="#workspace">
          Skip to workspace
        </a>
        <Topbar />
        <Stats />
        <main className="main" id="workspace">
          <Explorer />
          <ChartPanel />
          <Inspector />
        </main>
        <Dock />
        <Footer />
      </div>
      <AddModal />
      <ProviderModal />
      <Palette />
      <Toasts />
    </>
  );
}
