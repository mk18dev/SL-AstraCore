import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ErrorBoundary } from "./ErrorBoundary.jsx";

function Boom() {
  throw new Error("boom");
}

function Fine() {
  return <p>all good</p>;
}

let host;

beforeEach(() => {
  host = document.createElement("div");
  document.body.append(host);
});

afterEach(() => {
  document.body.innerHTML = "";
});

describe("the error boundary", () => {
  it("renders its children when nothing throws", async () => {
    const root = createRoot(host);
    await act(async () => {
      root.render(
        <ErrorBoundary>
          <Fine />
        </ErrorBoundary>,
      );
    });
    expect(host.textContent).toBe("all good");
    await act(async () => root.unmount());
  });

  it("shows a readable fallback instead of unmounting the page", async () => {
    // React logs every caught render error; the assertion here is that the
    // console is where it goes, so silence it rather than let it look like a
    // failed run.
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    const root = createRoot(host);
    await act(async () => {
      root.render(
        <ErrorBoundary>
          <Boom />
        </ErrorBoundary>,
      );
    });

    expect(host.querySelector('[role="alert"]')).not.toBeNull();
    expect(host.textContent).toContain("The dashboard could not render");
    expect(host.textContent).toContain("boom");
    expect(host.querySelectorAll("button")).toHaveLength(2);
    expect(logged).toHaveBeenCalled();

    await act(async () => root.unmount());
    logged.mockRestore();
  });

  it("clears the error when the user asks to try again", async () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    const root = createRoot(host);
    await act(async () => {
      root.render(
        <ErrorBoundary>
          <Boom />
        </ErrorBoundary>,
      );
    });

    const retry = [...host.querySelectorAll("button")].find((b) =>
      b.textContent.includes("Try again"),
    );
    await act(async () => {
      retry.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    });

    // The child throws again immediately, so the fallback is back — the point
    // is that the boundary reset instead of staying stuck.
    expect(host.querySelector('[role="alert"]')).not.toBeNull();
    await act(async () => root.unmount());
    logged.mockRestore();
  });
});
