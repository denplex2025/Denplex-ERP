import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { showNewItems } from "@/components/erp/NewItemsToast";
import api from "@/lib/api";

// New-item alerts: how many leads, POs & payments and fitting tenders arrived since this person
// last opened each page. The server counts (GET /notifications/counts); this hook asks once a
// minute while the tab is open, gives the sidebar its badges, shows a short pop-up when
// something new arrives, and clears a page's count once the person has been on it a moment.

const POLL_MS = 60 * 1000;
const SEEN_AFTER_MS = 1500;
const GREETED = "erp_new_items_greeted";

const PART_LABEL = { email: "by email", indiamart: "IndiaMART", tradeindia: "TradeIndia", pos: "PO", payments: "payment" };

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

// "3 new leads", "1 PO and 2 payments from email", "2 tenders that fit".
export function describeNew(sec, item) {
  const n = item?.count || 0;
  const parts = item?.parts || {};
  if (sec === "leads") {
    const bits = Object.entries(parts).filter(([, v]) => v).map(([k, v]) => `${v} ${PART_LABEL[k] || k}`);
    return { title: plural(n, "new lead", "new leads"), detail: [bits.length > 1 ? bits.join(", ") : "", item.latest].filter(Boolean).join(" · ") };
  }
  if (sec === "email_docs") {
    const bits = [];
    if (parts.pos) bits.push(plural(parts.pos, "PO", "POs"));
    if (parts.payments) bits.push(plural(parts.payments, "payment", "payments"));
    return { title: `${bits.join(" and ") || plural(n, "item", "items")} from email`, detail: item.latest ? `From ${item.latest}` : "" };
  }
  if (sec === "tenders") return { title: plural(n, "new tender that fits", "new tenders that fit"), detail: item.latest || "" };
  return { title: plural(n, "new item", "new items"), detail: "" };
}

// Koshix (the phone app at /m) runs the hook once in its shell and hands the badges to its pages.
export const NewItemsContext = createContext({ badges: {}, total: 0, sections: {} });
export const useNewItemsBadges = () => useContext(NewItemsContext);

const onPath = (pathname, path) => pathname === path || pathname.startsWith(path + "/");

export default function useNewItems(enabled = true) {
  const [sections, setSections] = useState({});
  const prev = useRef(null);
  const { pathname } = useLocation();
  const nav = useNavigate();
  const pathRef = useRef(pathname);
  pathRef.current = pathname;

  // One card for everything new at once, a row per page, so pop-ups never stack.
  const popup = useCallback((list) => {
    showNewItems(list.map(([sec, item]) => ({ sec, path: item.path, ...describeNew(sec, item) })), nav);
  }, [nav]);

  const load = useCallback(async () => {
    if (!enabled || (typeof document !== "undefined" && document.visibilityState === "hidden")) return;
    try {
      const r = await api.get("/notifications/counts", { silent: true });
      const next = r.data?.sections || {};
      const before = prev.current;
      let greeted = true;
      try { greeted = sessionStorage.getItem(GREETED) === "1"; } catch (e) {}
      const fresh = Object.entries(next).filter(([sec, item]) => {
        if (!item?.count || onPath(pathRef.current, item.path)) return false;
        const was = before ? (before[sec]?.count || 0) : 0;
        return (before && item.count > was) || (!before && !greeted);
      });
      if (fresh.length) {
        // Show every page that has something new, the ones that just changed first.
        const rest = Object.entries(next).filter(([sec, item]) => item?.count && !fresh.some(([f]) => f === sec)
          && !onPath(pathRef.current, item.path));
        popup([...fresh, ...rest]);
      }
      if (!before) { try { sessionStorage.setItem(GREETED, "1"); } catch (e) {} }
      prev.current = next;
      setSections(next);
    } catch (e) { /* a missed check is retried on the next tick */ }
  }, [enabled, popup]);

  useEffect(() => {
    if (!enabled) return undefined;
    load();
    const t = setInterval(load, POLL_MS);
    const onShow = () => { if (document.visibilityState === "visible") load(); };
    document.addEventListener("visibilitychange", onShow);
    window.addEventListener("focus", onShow);
    return () => { clearInterval(t); document.removeEventListener("visibilitychange", onShow); window.removeEventListener("focus", onShow); };
  }, [enabled, load]);

  // Being on a page for a moment counts as having seen what is new there.
  useEffect(() => {
    const hit = Object.entries(sections).find(([, item]) => item?.count && onPath(pathname, item.path));
    if (!hit) return undefined;
    const [sec] = hit;
    const t = setTimeout(() => {
      api.post("/notifications/seen", { section: sec }, { silent: true }).catch(() => {});
      setSections((s) => ({ ...s, [sec]: { ...s[sec], count: 0, parts: {} } }));
      if (prev.current?.[sec]) prev.current = { ...prev.current, [sec]: { ...prev.current[sec], count: 0 } };
      toast.dismiss("new-items");
    }, SEEN_AFTER_MS);
    return () => clearTimeout(t);
  }, [pathname, sections]);

  const badges = {};
  let total = 0;
  Object.entries(sections).forEach(([sec, item]) => {
    if (item?.count) {
      badges[item.path] = { count: item.count, title: describeNew(sec, item).title };
      total += item.count;
    }
  });
  return { sections, badges, total, refresh: load };
}
