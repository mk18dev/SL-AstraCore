import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import { ErrorBoundary } from "./ErrorBoundary.jsx";
import { byId } from "./dom.js";
import "./styles.css";

createRoot(byId("root")).render(
  <ErrorBoundary>
    <App />
  </ErrorBoundary>,
);
