import { useEffect } from "react";
import { useLocation } from "react-router-dom";

/** Runs `apply(params)` when the page is reached through a link that carries ?q=, ?show= or ?party=
 * (the top search, the dashboard tiles), including when the page is already open. */
export function useUrlSearch(apply) {
  const { search } = useLocation();
  useEffect(() => {
    const p = new URLSearchParams(search);
    if (p.has("q") || p.has("show") || p.has("party")) apply({ q: p.get("q") || "", show: p.get("show") || "", party: p.get("party") || "" });
  }, [search]); // eslint-disable-line react-hooks/exhaustive-deps
}
