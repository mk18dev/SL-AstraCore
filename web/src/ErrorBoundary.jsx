import { Component } from "react";
import { reloadPage } from "./dom.js";

// React unmounts the whole tree when a render throws. For a local dashboard
// that means a blank page with no hint that the backend is still fine; for the
// exported snapshot it means a dead file. Catch it, keep the shell readable and
// offer the one action that usually helps.
//
// The fallback is plain DOM-free JSX: if the boundary itself needs a hook or a
// context, the recovery path would be part of the thing that broke.
export class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    // No telemetry endpoint exists, and a dashboard that phones home would be
    // a privacy surprise. The console is the honest place for this.
    console.error("dashboard render failed", error, info?.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="crash" role="alert">
        <h1>The dashboard could not render</h1>
        <p>
          This is a rendering fault, not a backend one: the API and the local runtime are
          unaffected.
        </p>
        <pre>{String(this.state.error?.message || this.state.error)}</pre>
        <div className="crash-actions">
          <button type="button" className="btn" onClick={reloadPage}>
            Reload the page
          </button>
          <button
            type="button"
            className="btn ghost"
            onClick={() => this.setState({ error: null })}
          >
            Try again
          </button>
        </div>
      </div>
    );
  }
}
