import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import { BootScreen } from "./BootScreen.jsx";
import { ErrorBoundary } from "./ErrorBoundary.jsx";
import { adoptTokenFromLocation } from "./api.js";
import { byId, hasQueryParam } from "./dom.js";
import "./styles.css";

// `?token=.` is how a server that mints its token at startup hands out a link;
// adopt it before the first fetch so the page opens authenticated.
adoptTokenFromLocation();

// `?nosplash=1` is the splash's deliberate off switch: screenshot tooling, the
// browser suite and anyone who dislikes a brand beat can open the console
// directly. Without it the splash is part of the first screen.
const splash = hasQueryParam("nosplash") ? null : <BootScreen />;

// The splash is a shell concern: it covers the console and watches the store,
// but App never depends on it, so the app's own suites mount a bare dashboard.
createRoot(byId("root")).render(
  <ErrorBoundary>
    <App />
    {splash}
  </ErrorBoundary>,
);
