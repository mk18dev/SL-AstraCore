import { useCallback, useEffect, useRef, useState } from "react";
import {
  activeElement,
  byId,
  documentBody,
  fontFaceSet,
  offDocument,
  offWindow,
  onDocument,
  onWindow,
  prefersReducedMotion,
  query,
  sessionGet,
  sessionSet,
} from "./dom.js";
import { useStore } from "./store.js";

// The splash is the same brand moment as the article-finder one: a ringed
// emblem, the maker's mark set in the Paladins face, the wordmark, and a wave
// that moves while the app settles. It differs where that one was wrong for a
// tool: the clock follows real boot work (font decode + first status payload)
// instead of a fixed six seconds, the whole thing is a dialog with a 44px skip
// control, the page behind it is inert, and the wave is a CSS transform so no
// animation runtime ships with the first screen.
//
// It is mounted from main.jsx, not from App: the dashboard app must stay
// mountable and testable on its own.

const SEEN_KEY = "astra.boot.seen";

/** The two things the splash actually waits for, in order; then "آماده". */
const STAGES = ["در حال آماده‌سازی فونت", "در حال اتصال به رصدخانه"];

/** The height multiplier of each bar; the profile is a symmetric wave. */
const SHAPE = [0, 1, 2, 3, 4, 3, 2, 1, 0];

/** First visit in a session: a brand moment. Repeat visit: brief. */
const MIN_FIRST_MS = 1400;
const MIN_REPEAT_MS = 400;
/** The splash never covers the app longer than this, even on a cold server. */
const MAX_MS = 2600;
/** Reduced motion: no wave, one short beat, gone. */
const REDUCED_MS = 200;
/** A face that has not decoded by then is not worth blocking the app for. */
const FONT_WAIT_MS = 700;
/** The leave transition, matched to `.boot` in styles.css. */
const LEAVE_MS = 320;

const seenBefore = () => sessionGet(SEEN_KEY) === "1";

/** Storage is best-effort: a blocked store simply means the splash shows again. */
const markSeen = () => sessionSet(SEEN_KEY, "1");

function now() {
  return typeof performance !== "undefined" ? performance.now() : Date.now();
}

/**
 * The first screen. It is dismissed by the button, a pointer press, or
 * Escape/Enter/Space, and it names the work it waits for instead of a made-up
 * percentage.
 */
export function BootScreen() {
  const s = useStore();
  const [phase, setPhase] = useState("loading");
  // 0: the Paladins face is decoding; 1: it settled and the first status
  // payload is still pending; 2: the payload arrived, so the console is ready.
  const [step, setStep] = useState(0);
  const finished = useRef(false);
  const started = useRef(0);
  const reduce = useRef(false);
  const timers = useRef([]);
  const readyTimer = useRef(0);

  const arm = useCallback((fn, ms) => {
    const id = setTimeout(fn, ms);
    timers.current.push(id);
    return id;
  }, []);

  const close = useCallback(() => {
    if (finished.current) return;
    finished.current = true;
    markSeen();
    setStep(STAGES.length);
    setPhase("leaving");
    arm(() => setPhase("done"), reduce.current ? 0 : LEAVE_MS);
  }, [arm]);

  // The brand beat and the hard cap: whichever is due first ends the splash.
  useEffect(() => {
    started.current = now();
    reduce.current = prefersReducedMotion();
    arm(close, reduce.current ? REDUCED_MS : MAX_MS);
    return () => {
      for (const id of timers.current) clearTimeout(id);
      timers.current = [];
      // A component that goes away mid-splash must not leave the console inert.
      query(".wrap")?.removeAttribute("inert");
    };
  }, [arm, close]);

  // The same `now()` clock, minus the hard timers around it: arm one close for
  // the remaining minimum dwell once the real work is done. If the app settles
  // later than the minimum, this fires at once.
  useEffect(() => {
    const settled = step >= 2;
    if (!s.booted || !settled) return undefined;
    const minimum = reduce.current ? 0 : seenBefore() ? MIN_REPEAT_MS : MIN_FIRST_MS;
    const wait = Math.max(0, minimum - (now() - started.current));
    readyTimer.current = arm(close, wait);
    return () => clearTimeout(readyTimer.current);
  }, [arm, close, s.booted, step]);

  // The two real steps besides the emblem itself. The face is asked for at the
  // size the maker's mark uses; a browser that cannot report fonts still counts
  // the step as done rather than hanging on it.
  useEffect(() => {
    const fonts = fontFaceSet();
    let alive = true;
    const settle = () => {
      if (alive) setStep((current) => Math.max(current, 1));
    };
    if (!fonts) {
      settle();
      return undefined;
    }
    const wait = arm(settle, FONT_WAIT_MS);
    const load = typeof fonts.load === "function" ? fonts.load("16px Paladins") : fonts.ready;
    Promise.resolve(load)
      .catch(() => undefined)
      .then(() => {
        clearTimeout(wait);
        settle();
      });
    return () => {
      alive = false;
      clearTimeout(wait);
    };
  }, [arm]);

  // `booted` is a store flag, not a timer: the controller sets it when the first
  // overview request settles, successfully or not.
  useEffect(() => {
    if (s.booted) setStep((current) => Math.max(current, 2));
  }, [s.booted]);

  // Any deliberate gesture dismisses it. The skip button is the discoverable
  // one; the gestures are why a mouse user never has to go looking for it.
  useEffect(() => {
    if (phase !== "loading") return undefined;
    const onKey = (event) => {
      // Tab is a focus move, not a dismissal. The dialog holds one control, so
      // Tab and Shift+Tab both wrap onto it instead of walking into the page
      // behind (which is inert, but the skip link lives outside .wrap).
      if (event.key === "Tab") {
        event.preventDefault();
        byId("bootSkip")?.focus?.();
        return;
      }
      if (event.key === "Escape" || event.key === "Enter" || event.key === " ") close();
    };
    const onPointer = () => close();
    onWindow("keydown", onKey);
    onWindow("pointerdown", onPointer);
    return () => {
      offWindow("keydown", onKey);
      offWindow("pointerdown", onPointer);
    };
  }, [close, phase]);

  // Backstop for focus that arrives from anywhere but the keyboard walk: if it
  // lands outside the dialog while the splash is up, it is pulled back to the
  // only control the dialog owns.
  useEffect(() => {
    if (phase !== "loading") return undefined;
    const onFocusIn = (event) => {
      const target = event.target;
      if (target?.closest?.(".boot")) return;
      byId("bootSkip")?.focus?.();
    };
    onDocument("focusin", onFocusIn);
    return () => offDocument("focusin", onFocusIn);
  }, [phase]);

  // Focus and inertness: the console is not a tab stop while the splash is up.
  // The class is used rather than the element, because the shell mounts after
  // the splash in the same commit.
  useEffect(() => {
    if (phase === "loading") byId("bootSkip")?.focus?.();
    const shell = query(".wrap");
    if (phase === "loading") shell?.setAttribute("inert", "");
    else shell?.removeAttribute("inert");
  }, [phase]);

  // Focus has to land somewhere real when the splash leaves: the skip control
  // is gone, and leaving focus on <body> drops keyboard users at the top.
  useEffect(() => {
    if (phase !== "done") return;
    const active = activeElement();
    if (!active || active === documentBody() || active.closest?.(".boot")) {
      byId("repoSelect")?.focus?.();
    }
  }, [phase]);

  if (phase === "done") return null;

  const leaving = phase === "leaving";
  const ready = step >= STAGES.length;
  const label = ready ? "آماده" : STAGES[Math.min(step, STAGES.length - 1)];

  return (
    <div
      className={leaving ? "boot boot--leaving" : "boot"}
      role="dialog"
      aria-modal="true"
      aria-label="در حال آماده‌سازی رصدخانه"
      data-testid="boot"
      data-phase={phase}
    >
      <div className="boot-inner">
        <div className="boot-mark">
          <span className="boot-halo" aria-hidden="true" />
          <svg className="boot-ring" viewBox="0 0 120 120" aria-hidden="true" focusable="false">
            <circle cx="60" cy="60" r="57" />
          </svg>
          <svg className="boot-emblem" viewBox="0 0 120 120" aria-hidden="true" focusable="false">
            <circle className="boot-emblem-rim" cx="60" cy="60" r="57" />
            <circle className="boot-emblem-ticks" cx="60" cy="60" r="46" />
            <path
              className="boot-emblem-star"
              d="M60 20 L67.4 52.6 L100 60 L67.4 67.4 L60 100 L52.6 67.4 L20 60 L52.6 52.6 Z"
            />
            <circle className="boot-emblem-core" cx="60" cy="60" r="3.2" />
          </svg>
        </div>

        <p className="boot-maker" dir="ltr" lang="en">
          <span className="boot-maker-label">CRAFTED BY</span>
          <span className="boot-maker-name">MK18.DEV</span>
        </p>

        <div className="boot-title">
          <p className="boot-word" dir="ltr" lang="en">
            ASTRA<span>CORE</span>
          </p>
          <p className="boot-sub" lang="fa" dir="rtl">
            رصدخانهٔ مخزن کد
          </p>
        </div>

        <div className="boot-waves" aria-hidden="true" data-testid="boot-wave">
          {SHAPE.map((height, index) => (
            <span
              key={index}
              className="boot-wave-bar"
              style={{
                "--boot-delay": `${(height * 0.09).toFixed(2)}s`,
                "--boot-rest": String((8 + height * 4) / 24),
              }}
            />
          ))}
        </div>

        <p
          className="boot-stage"
          role="status"
          aria-live="polite"
          data-testid="boot-stage"
          data-step={ready ? STAGES.length : step}
        >
          {label}
        </p>

        <button
          type="button"
          className="boot-skip"
          id="bootSkip"
          data-testid="boot-skip"
          aria-label="رد کردن"
          title="رد کردن"
          onClick={close}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            <path d="M6.5 6.5l11 11M17.5 6.5l-11 11" />
          </svg>
        </button>
      </div>
    </div>
  );
}
