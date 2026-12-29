import { useEffect, useState } from "react";
import { subscribeToRequests } from "@/lib/api";

/**
 * Thin moving line along the top edge. It covers nothing. Shows whenever any API request is in flight.
 * Auto-mounts once in AppLayout. Uses a small delay so fast requests don't flash.
 */
export default function GlobalSpinner() {
  const [count, setCount] = useState(0);
  const [show, setShow] = useState(false);

  useEffect(() => subscribeToRequests(setCount), []);

  useEffect(() => {
    if (count > 0) {
      // Delay showing slightly so very fast requests don't flash
      const t = setTimeout(() => setShow(true), 180);
      return () => clearTimeout(t);
    }
    setShow(false);
  }, [count]);

  if (!show || count === 0) return null;

  return (
    <div className="erp-progress" data-testid="global-spinner" aria-live="polite" role="status">
      <span className="sr-only">Loading…</span>
    </div>
  );
}
