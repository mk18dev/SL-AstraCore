import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import { ErrorBoundary } from "./ErrorBoundary.jsx";
import { adoptTokenFromLocation } from "./api.js";
import { byId } from "./dom.js";
import "./styles.css";

// `?token=…` is how a server that mints its token at startup hands out a link;
// adopt it before the first fetch so the page opens authenticated.
adoptTokenFromLocation();

createRoot(byId("root")).render(
  <ErrorBoundary>
    <App />
  </ErrorBoundary>,
);
