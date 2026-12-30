import { createRoot } from "react-dom/client";

// A tiny stand-in for a testing library: runs a hook in a real component and hands back its latest value.
export function renderHook(hook) {
  let value;
  const Probe = () => { value = hook(); return null; };
  const root = createRoot(document.createElement("div"));
  root.render(<Probe />);
  return { now: () => value ?? [], unmount: () => root.unmount() };
}
