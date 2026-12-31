import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { useAuth } from "@/lib/auth";
import { loadMobileFinancials } from "@/lib/mobileData";

// One shared copy of the Koshix data for every tab.
//
// Before this, Home, Dashboard and Items each fetched all eleven ERP lists on every tab switch,
// so the phone showed "Loading…" every time. Now:
//   - the data loads once and every tab reads the same copy;
//   - the last copy is kept on the phone (per user), so reopening the app shows numbers at once
//     and quietly refreshes behind them;
//   - it refreshes again when the app comes back to the foreground after a minute or more, and
//     on pull-to-refresh.
const MobileDataContext = createContext(null);

const CACHE_VERSION = 2;
const STALE_MS = 60 * 1000;
const cacheKey = (user) => `koshix_cache_v${CACHE_VERSION}_${user?.id || user?.email || "anon"}`;

function readCache(user) {
  try {
    const raw = localStorage.getItem(cacheKey(user));
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    return parsed && parsed.data ? parsed : null;
  } catch { return null; }
}

function writeCache(user, data, at) {
  try {
    localStorage.setItem(cacheKey(user), JSON.stringify({ data, at }));
  } catch {
    // Storage full on a big dataset: keep working from memory, just without the instant reopen.
    try { localStorage.removeItem(cacheKey(user)); } catch { /* ignore */ }
  }
}

export function MobileDataProvider({ children }) {
  const { user } = useAuth();
  const [cached] = useState(() => readCache(user)); // read the saved copy once, not every render
  const [data, setData] = useState(cached?.data || null);
  const [updatedAt, setUpdatedAt] = useState(cached?.at || null);
  const [loading, setLoading] = useState(!cached);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState(false);
  const inFlight = useRef(null);
  const userRef = useRef(user);
  userRef.current = user;
  // Keyed on who is signed in, not the user object: the sign-in check replaces that object a
  // moment after opening, and refetching everything for that would waste the first second.
  const userKey = user?.id || user?.email || "";

  const refresh = useCallback(() => {
    if (inFlight.current) return inFlight.current;
    setRefreshing(true);
    const p = loadMobileFinancials()
      .then((d) => {
        const at = Date.now();
        setData(d); setUpdatedAt(at); setError(false);
        writeCache(userRef.current, d, at);
        return d;
      })
      .catch(() => { setError(true); })
      .finally(() => { setLoading(false); setRefreshing(false); inFlight.current = null; });
    inFlight.current = p;
    return p;
  }, [userKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // First load (or a quiet refresh behind the cached copy).
  useEffect(() => { refresh(); }, [refresh]);

  // Coming back to the app after a while: refresh behind what's on screen.
  const lastAt = useRef(updatedAt);
  lastAt.current = updatedAt;
  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState === "visible" && (!lastAt.current || Date.now() - lastAt.current > STALE_MS)) refresh();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [refresh]);

  return (
    <MobileDataContext.Provider value={{ data, loading, refreshing, error, updatedAt, refresh }}>
      {children}
    </MobileDataContext.Provider>
  );
}

export const useMobileData = () => useContext(MobileDataContext);

/** The last copy of one screen's data, for screens that load their own (Marketing). Cleared on log out with the rest. */
export function readSaved(user, name) {
  try { return JSON.parse(localStorage.getItem(`${cacheKey(user)}_${name}`)) || null; } catch { return null; }
}
export function writeSaved(user, name, value) {
  try { localStorage.setItem(`${cacheKey(user)}_${name}`, JSON.stringify(value)); } catch { /* full: just no instant reopen */ }
}

/** Forget every saved Koshix copy on this phone (used on log out, so a shared phone keeps nothing). */
export function clearMobileCache() {
  try {
    Object.keys(localStorage).filter((k) => k.startsWith("koshix_cache_")).forEach((k) => localStorage.removeItem(k));
  } catch { /* ignore */ }
}
