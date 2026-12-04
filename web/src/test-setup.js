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
