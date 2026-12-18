import { useEffect, useRef, useState } from "react";
import { Drawer as DrawerPrimitive } from "vaul";
import { Search, X, RefreshCw } from "lucide-react";

// Small shared pieces for the Koshix screens: bottom sheets, filter chips, a search box with a
// clear button, skeleton rows, pull-to-refresh and a light tap buzz. Kept here rather than in
// components/ui because they're styled for the phone app's own look (dark header, red accent,
// warm neutrals), not the desktop ERP's.

/** A short buzz on tap where the phone supports it (Android Chrome); silently nothing elsewhere. */
export function haptic(ms = 8) {
  try { if (navigator.vibrate) navigator.vibrate(ms); } catch { /* ignore */ }
}

export function fmtDate(s) {
  if (!s) return "—";
  const d = new Date(s);
  if (isNaN(d)) return String(s).slice(0, 10);
  return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "2-digit" });
}

export function timeAgo(at) {
  if (!at) return "";
  const s = Math.max(0, Math.round((Date.now() - at) / 1000));
  if (s < 45) return "just now";
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} h ago`;
  return fmtDate(at);
}

/** Re-render every `ms` so "updated 3 min ago" style labels stay true. */
export function useTick(ms = 30000) {
  const [, set] = useState(0);
  useEffect(() => {
    const t = setInterval(() => set((n) => n + 1), ms);
    return () => clearInterval(t);
  }, [ms]);
}

/** Bottom sheet that drags down to close. */
export function Sheet({ open, onOpenChange, title, subtitle, children, footer }) {
  return (
    <DrawerPrimitive.Root open={open} onOpenChange={onOpenChange} shouldScaleBackground={false}>
      <DrawerPrimitive.Portal>
        <DrawerPrimitive.Overlay className="fixed inset-0 z-50 bg-black/50" />
        <DrawerPrimitive.Content className="fixed inset-x-0 bottom-0 z-50 max-w-xl mx-auto flex flex-col rounded-t-2xl bg-[#F7F6F4] max-h-[88vh] outline-none">
          <div className="mx-auto mt-2.5 h-1.5 w-10 rounded-full bg-neutral-300 flex-shrink-0" />
          <div className="px-4 pt-3 pb-2 flex-shrink-0">
            <DrawerPrimitive.Title className="font-display font-bold text-[17px] text-neutral-900 leading-tight">{title}</DrawerPrimitive.Title>
            {subtitle
              ? <DrawerPrimitive.Description className="text-xs text-neutral-500 mt-0.5">{subtitle}</DrawerPrimitive.Description>
              : <DrawerPrimitive.Description className="sr-only">{title}</DrawerPrimitive.Description>}
          </div>
          <div className="overflow-y-auto px-4 pb-4 flex-1">{children}</div>
          {footer && <div className="px-4 pt-2 pb-[max(1rem,env(safe-area-inset-bottom))] border-t border-neutral-200 bg-white flex-shrink-0">{footer}</div>}
        </DrawerPrimitive.Content>
      </DrawerPrimitive.Portal>
    </DrawerPrimitive.Root>
  );
}

/** Horizontally scrolling filter chips. options: [{ key, label, count? }] */
export function Chips({ options, value, onChange, bleed = true }) {
  return (
    <div className={`flex gap-2 overflow-x-auto no-scrollbar pb-1 mb-2 ${bleed ? "-mx-3 px-3" : ""}`}>
      {options.map((o) => {
        const on = o.key === value;
        return (
          <button
            key={o.key}
            onClick={() => { haptic(); onChange(o.key); }}
            className={`flex-shrink-0 rounded-full px-3 py-1.5 text-xs font-semibold border transition-colors ${
              on ? "bg-[#171717] text-white border-[#171717]" : "bg-white text-neutral-600 border-neutral-200 active:bg-neutral-100"
            }`}
          >
            {o.label}
            {typeof o.count === "number" && (
              <span className={`ml-1.5 tabular-nums ${on ? "text-red-400" : "text-neutral-400"}`}>{o.count}</span>
            )}
          </button>
        );
      })}
    </div>
  );
}

/** Search field with a clear (×) button. Typing is instant; filtering runs on a short delay. */
export function SearchBox({ value, onChange, placeholder }) {
  const [text, setText] = useState(value);
  useEffect(() => { setText(value); }, [value]);
  useEffect(() => {
    const t = setTimeout(() => { if (text !== value) onChange(text); }, 150);
    return () => clearTimeout(t);
  }, [text]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="relative mb-2.5">
      <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-neutral-400" />
      <input
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder={placeholder}
        enterKeyHint="search"
        className="w-full bg-white border border-neutral-200 rounded-lg pl-9 pr-9 py-2.5 text-sm outline-none focus:border-red-500 focus:ring-1 focus:ring-red-500"
      />
      {text && (
        <button
          aria-label="Clear search"
          onClick={() => { setText(""); onChange(""); }}
          className="absolute right-2 top-1/2 -translate-y-1/2 h-6 w-6 rounded-full bg-neutral-200 text-neutral-600 flex items-center justify-center"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
}

/** Grey placeholder cards shown while the first load runs. */
export function SkeletonList({ rows = 5, tall = false }) {
  return (
    <div className="space-y-2.5" aria-hidden="true">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="bg-white rounded-lg p-3.5 border border-neutral-200 animate-pulse">
          <div className="h-3.5 w-2/5 bg-neutral-200 rounded" />
          <div className="h-3 w-1/4 bg-neutral-100 rounded mt-2" />
          {tall && <div className="h-3 w-3/5 bg-neutral-100 rounded mt-4" />}
        </div>
      ))}
    </div>
  );
}

/**
 * Pull down from the top of the page to refresh. Works on the window's own scroll, so the page
 * keeps native scrolling; the indicator only appears when already at the top and pulling down.
 */
export function PullToRefresh({ onRefresh, refreshing, children }) {
  const [pull, setPull] = useState(0);
  const start = useRef(null);
  const pullRef = useRef(0);
  const TRIGGER = 70;

  useEffect(() => {
    const onStart = (e) => {
      // Not while a bottom sheet is open: dragging a sheet down closes it, it shouldn't also reload.
      const inSheet = e.target && e.target.closest && e.target.closest('[role="dialog"]');
      start.current = !inSheet && window.scrollY <= 0 && e.touches.length === 1 ? e.touches[0].clientY : null;
    };
    const onMove = (e) => {
      if (start.current === null) return;
      const dy = e.touches[0].clientY - start.current;
      if (dy <= 0 || window.scrollY > 0) { pullRef.current = 0; setPull(0); return; }
      const eased = Math.min(110, dy * 0.5);
      pullRef.current = eased;
      setPull(eased);
    };
    const onEnd = () => {
      if (start.current === null) return;
      if (pullRef.current >= TRIGGER) { haptic(12); onRefresh(); }
      start.current = null; pullRef.current = 0; setPull(0);
    };
    window.addEventListener("touchstart", onStart, { passive: true });
    window.addEventListener("touchmove", onMove, { passive: true });
    window.addEventListener("touchend", onEnd, { passive: true });
    window.addEventListener("touchcancel", onEnd, { passive: true });
    return () => {
      window.removeEventListener("touchstart", onStart);
      window.removeEventListener("touchmove", onMove);
      window.removeEventListener("touchend", onEnd);
      window.removeEventListener("touchcancel", onEnd);
    };
  }, [onRefresh]);

  const shown = refreshing ? 44 : pull;
  const ready = pull >= TRIGGER;
  return (
    <div>
      <div
        className="flex items-end justify-center overflow-hidden transition-[height] duration-150"
        style={{ height: shown }}
      >
        {shown > 8 && (
          <div className="mb-2 flex items-center gap-1.5 text-[11px] font-medium text-neutral-500">
            <RefreshCw
              className={`h-4 w-4 ${refreshing ? "animate-spin text-red-600" : ready ? "text-red-600" : ""}`}
              style={refreshing ? undefined : { transform: `rotate(${pull * 3}deg)` }}
            />
            {refreshing ? "Refreshing…" : ready ? "Release to refresh" : "Pull to refresh"}
          </div>
        )}
      </div>
      {children}
    </div>
  );
}

/** Two-line label/value used inside sheets. */
export function Field({ label, children, tone }) {
  return (
    <div>
      <div className="text-[10px] text-neutral-400 uppercase tracking-wide">{label}</div>
      <div className={`font-semibold text-sm mt-0.5 ${tone === "red" ? "text-red-600" : tone === "green" ? "text-emerald-600" : "text-neutral-900"}`}>{children}</div>
    </div>
  );
}

/** "Show more" for long lists, so the phone draws 30 rows at a time instead of everything. */
export function useShowMore(step = 30, resetKey) {
  const [n, setN] = useState(step);
  useEffect(() => { setN(step); }, [resetKey, step]);
  return [n, () => setN((x) => x + step)];
}
