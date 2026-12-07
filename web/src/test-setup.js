// happy-dom implements DOM and storage but not the two blocking dialogs, and
// the dashboard genuinely uses both (token entry, repository removal).
//
// They are defined here as no-ops so `vi.spyOn(window, "prompt")` can replace
// them per test. Returning null/true is the safe default: declining a prompt
// means "no token", confirming means "the user clicked OK" only when a test
// says so.
if (typeof window !== "undefined") {
  if (typeof window.prompt !== "function") window.prompt = () => null;
  if (typeof window.confirm !== "function") window.confirm = () => true;
}

// The canvas renderer batches edges into Path2D objects. happy-dom has no
// canvas engine at all, so the *type* is shimmed with a call recorder; the
// chart tests supply their own 2D context stub and never inspect pixels.
if (typeof globalThis.Path2D === "undefined") {
  class Path2DStub {
    constructor() {
      this.calls = [];
    }
    moveTo(...args) {
      this.calls.push(["moveTo", ...args]);
    }
    lineTo(...args) {
      this.calls.push(["lineTo", ...args]);
    }
    quadraticCurveTo(...args) {
      this.calls.push(["quadraticCurveTo", ...args]);
    }
    arc(...args) {
      this.calls.push(["arc", ...args]);
    }
    rect(...args) {
      this.calls.push(["rect", ...args]);
    }
  }
  globalThis.Path2D = Path2DStub;
}
