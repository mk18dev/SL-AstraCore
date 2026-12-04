export const SYMBOLS = {
  "i-plus": <path d="M12 5.5v13M5.5 12h13" />,
  "i-search": (
    <>
      <circle cx="10.5" cy="10.5" r="6.5" />
      <path d="M15.2 15.2L21 21" />
      <path d="M10.5 6.7v2.1M6.7 10.5h2.1" strokeOpacity=".55" strokeWidth="1.3" />
    </>
  ),
  "i-moon": (
    <>
      <path d="M19.6 15.2A8 8 0 1 1 10.3 4.1a8.4 8.4 0 0 0 9.3 11.1z" />
      <path d="M20 3.6v2.2M18.9 4.7h2.2" strokeOpacity=".55" strokeWidth="1.3" />
    </>
  ),
  "i-collapse": (
    <>
      <path d="M4 5.5h16M4 18.5h16" />
      <path d="M9.5 9.5L6.5 12l3 2.5M14.5 9.5l3 2.5-3 2.5" />
    </>
  ),
  "i-fit": (
    <path d="M9 4H6a2 2 0 0 0-2 2v3M15 4h3a2 2 0 0 1 2 2v3M20 15v3a2 2 0 0 1-2 2h-3M4 15v3a2 2 0 0 0 2 2h3" />
  ),
  "i-center": (
    <>
      <circle cx="12" cy="12" r="6.5" />
      <circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none" />
      <path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3" strokeOpacity=".55" strokeWidth="1.3" />
    </>
  ),
  "i-grid": (
    <>
      <rect x="3.5" y="3.5" width="6.5" height="6.5" rx="1.6" />
      <rect x="14" y="3.5" width="6.5" height="6.5" rx="1.6" />
      <rect x="3.5" y="14" width="6.5" height="6.5" rx="1.6" />
      <rect x="14" y="14" width="6.5" height="6.5" rx="1.6" />
    </>
  ),
  "i-zoom-in": (
    <>
      <circle cx="10.5" cy="10.5" r="6.5" />
      <path d="M15.2 15.2L21 21" />
      <path d="M10.5 7.5v6M7.5 10.5h6" />
    </>
  ),
  "i-zoom-out": (
    <>
      <circle cx="10.5" cy="10.5" r="6.5" />
      <path d="M15.2 15.2L21 21" />
      <path d="M7.5 10.5h6" />
    </>
  ),
  "i-copy": (
    <>
      <rect x="8.5" y="8.5" width="11" height="11" rx="2.2" />
      <path d="M15.5 8.5v-3a2.2 2.2 0 0 0-2.2-2.2H5.7A2.2 2.2 0 0 0 3.5 5.5v7.6a2.2 2.2 0 0 0 2.2 2.2h2.8" />
    </>
  ),
  "i-context": (
    <>
      <path d="M4 6.5h16M4 12h10.5M4 17.5h7" />
      <path d="M18.5 8.5v7" strokeOpacity=".55" strokeWidth="1.3" />
    </>
  ),
  "i-monitor": <path d="M3 13h3.2l2-6 3.6 11 2.3-7 1.4 2H21" />,
  "i-patch": (
    <>
      <path d="M13 3.5H7A2.5 2.5 0 0 0 4.5 6v12A2.5 2.5 0 0 0 7 20.5h10a2.5 2.5 0 0 0 2.5-2.5V9.5z" />
      <path d="M13 3.5v6h6" />
      <path d="M8.5 15.2l2.3 2.3 4.7-4.7" />
    </>
  ),
  "i-proposal": (
    <>
      <path d="M12 3l2 5.4 5.4 2-5.4 2-2 5.4-2-5.4-5.4-2 5.4-2z" />
      <circle cx="18.5" cy="18.5" r="1.2" fill="currentColor" stroke="none" />
    </>
  ),
  "i-runtime": (
    <>
      <rect x="3.5" y="5" width="17" height="5.5" rx="1.8" />
      <rect x="3.5" y="13.5" width="17" height="5.5" rx="1.8" />
      <path d="M7 7.75h3.5M7 16.25h3.5" strokeOpacity=".55" strokeWidth="1.3" />
    </>
  ),
  "i-telemetry": (
    <>
      <path d="M4 4.5v15h15.5" />
      <path d="M7.5 14.5l3-3.5 3 2.5 4.5-6" />
      <circle cx="7.5" cy="14.5" r="1.1" fill="currentColor" stroke="none" />
      <circle cx="18" cy="7.5" r="1.1" fill="currentColor" stroke="none" />
    </>
  ),
  "i-signals": (
    <>
      <circle cx="12" cy="12" r="1.7" fill="currentColor" stroke="none" />
      <path d="M8.8 8.8a4.5 4.5 0 0 0 0 6.4M15.2 8.8a4.5 4.5 0 0 1 0 6.4" />
      <path
        d="M5.8 5.8a8.8 8.8 0 0 0 0 12.4M18.2 5.8a8.8 8.8 0 0 1 0 12.4"
        strokeOpacity=".55"
        strokeWidth="1.3"
      />
    </>
  ),
  "i-close": <path d="M6.5 6.5l11 11M17.5 6.5l-11 11" />,
  "i-cube": (
    <>
      <path d="M12 3.2l7.8 4.4v8.8L12 20.8l-7.8-4.4V7.6z" />
      <path d="M4.2 7.6L12 12l7.8-4.4M12 12v8.8" />
    </>
  ),
  "i-folder": (
    <path d="M3.5 7.4A2.4 2.4 0 0 1 5.9 5h3.3l2.2 2.6h6.7a2.4 2.4 0 0 1 2.4 2.4v7.6a2.4 2.4 0 0 1-2.4 2.4H5.9a2.4 2.4 0 0 1-2.4-2.4z" />
  ),
  "i-file": (
    <>
      <path d="M6.5 3.5h7L19 9v11.5H6.5z" />
      <path d="M13.5 3.5V9H19" />
    </>
  ),
  "i-caret": <path d="M7.5 9.8l4.5 4.5 4.5-4.5" />,
  "i-alert": (
    <>
      <circle cx="12" cy="12" r="8" />
      <path d="M12 7.5v5.2" />
      <circle cx="12" cy="16.4" r="1" fill="currentColor" stroke="none" />
    </>
  ),
  "i-cube-large": (
    <>
      <path d="M16 4.5l10 5.6v11.2L16 27l-10-5.7V10.1z" />
      <path d="M6 10.1L16 16l10-5.9M16 16v11" />
      <path d="M23.2 6.4l1.4 1.4" strokeOpacity=".55" strokeWidth="1.6" />
    </>
  ),
  "i-alert-large": (
    <>
      <circle cx="16" cy="16" r="10" />
      <path d="M16 10v7" />
      <circle cx="16" cy="22" r="1.3" fill="currentColor" stroke="none" />
    </>
  ),
};

export function Icon({ name, className, size }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className={className}
      aria-hidden="true"
      focusable="false"
      style={size ? { width: size, height: size } : undefined}
    >
      <use href={"#" + name} />
    </svg>
  );
}

export function Sprite() {
  return (
    <svg
      className="icon-sprite"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
      focusable="false"
    >
      {Object.entries(SYMBOLS).map(([id, body]) => (
        <symbol
          key={id}
          id={id}
          viewBox={id === "i-cube-large" || id === "i-alert-large" ? "0 0 32 32" : "0 0 24 24"}
        >
          <g
            fill="none"
            stroke="currentColor"
            strokeWidth={id === "i-cube-large" || id === "i-alert-large" ? 2.1 : 1.7}
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            {body}
          </g>
        </symbol>
      ))}
    </svg>
  );
}

// ── Small helpers ──────────────────────────────────────────────────────

export const STREAM_LABEL = {
  live: "live",
  retrying: "retry",
  snapshot: "snapshot",
  offline: "offline",
  paused: "paused",
};
