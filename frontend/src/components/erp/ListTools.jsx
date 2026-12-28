import { useEffect, useMemo, useState } from "react";
import { useLocation } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Th, inr } from "@/components/erp/Primitives";
import { PERIODS, applyFilters, sortRows, statusCounts, toCSV } from "@/lib/listTools";
import { todayISO } from "@/lib/dates";
import { ArrowDown, ArrowUp, Download, Search, X } from "lucide-react";

const PAGE = 50;
const words = (s) => { const t = String(s).replace(/[_-]+/g, " "); return t.charAt(0).toUpperCase() + t.slice(1); };

/**
 * Search, status, period, sort, paging and export for one list page.
 *
 *   const list = useListTools("work-orders", rows, {
 *     text: (r) => `${r.code} ${r.customer_name}`,      // what the search box looks in
 *     status: (r) => r.status, date: (r) => r.due_date, // each optional
 *     sorts: { due: (r) => r.due_date }, sort: "due",   // "-due" = newest first
 *     quick: [{ key: "late", label: "Late", test }],    // extra buttons beside the statuses
 *     total: (r) => r.total,                            // summed under the list
 *     csv: [{ label: "WO", value: (r) => r.code }],
 *   });
 *
 * The view is remembered while the tab is open. A link can set it: ?q=INV-12 or ?show=late.
 */
export function useListTools(id, rows, cfg) {
  const store = `list:${id}`;
  const { search } = useLocation();
  const [view, setView] = useState(() => {
    try { return { sort: cfg.sort || "", ...JSON.parse(sessionStorage.getItem(store) || "{}") }; } catch { return { sort: cfg.sort || "" }; }
  });
  const [shown, setShown] = useState(PAGE);
  const set = (patch) => { setView((v) => ({ ...v, ...patch })); setShown(PAGE); };

  useEffect(() => {                                    // arriving from a link, the dashboard or the top search
    const p = new URLSearchParams(search);
    if (p.has("q") || p.has("show")) set({ q: p.get("q") || "", show: p.get("show") || "", period: "" });
  }, [search]);
  useEffect(() => { try { sessionStorage.setItem(store, JSON.stringify(view)); } catch { /* private window */ } }, [store, view]);

  const found = useMemo(() => sortRows(applyFilters(rows, view, cfg), view.sort, cfg.sorts), [rows, view]); // eslint-disable-line react-hooks/exhaustive-deps
  return { id, cfg, rows, view, set, found, page: found.slice(0, shown), shown, more: () => setShown((n) => n + PAGE), all: () => setShown(found.length) };
}

const chip = (on) => `h-8 px-3 rounded-full border text-[13px] whitespace-nowrap transition-colors ${on
  ? "bg-slate-900 border-slate-900 text-white" : "bg-white border-slate-300 text-slate-700 hover:border-slate-500"}`;

export function ListBar({ list, placeholder = "Search…", children }) {
  const { cfg, rows, view, set, found, id } = list;
  const counts = useMemo(() => statusCounts(rows, cfg), [rows]); // eslint-disable-line react-hooks/exhaustive-deps
  const quick = (cfg.quick || []).map((x) => [x.key, x.label, rows.filter(x.test).length]);
  const buttons = [["", "All", rows.length], ...quick, ...[...counts].map(([s, n]) => [s, words(s), n])];
  const active = view.q || view.show || view.period;
  const download = () => {
    const url = URL.createObjectURL(new Blob([toCSV(cfg.csv, found)], { type: "text/csv;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url; a.download = `${id}-${todayISO()}.csv`; a.click();
    URL.revokeObjectURL(url);
  };
  return (
    <div className="mb-3 space-y-2" data-testid={`${id}-bar`}>
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative flex-1 basis-60 max-w-md">
          <Search className="h-4 w-4 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
          <Input value={view.q || ""} onChange={(e) => set({ q: e.target.value })} placeholder={placeholder} aria-label="Search this list"
            className="rounded-sm border-slate-300 bg-white pl-8 h-9" data-testid={`${id}-search`} />
        </div>
        {cfg.date && (
          <select value={view.period || ""} onChange={(e) => set({ period: e.target.value })} aria-label="Period" data-testid={`${id}-period`}
            className="h-9 rounded-sm border border-slate-300 bg-white px-2 text-sm">
            {PERIODS.map(([v, label]) => <option key={v} value={v}>{label}</option>)}
          </select>
        )}
        {children}
        {cfg.csv && (
          <Button variant="outline" className="rounded-sm h-9" onClick={download} disabled={!found.length} data-testid={`${id}-export`}>
            <Download className="h-4 w-4" /> Export
          </Button>
        )}
        {active && (
          <button onClick={() => set({ q: "", show: "", period: "" })} className="inline-flex items-center gap-1 h-9 px-1 text-sm text-red-700 hover:underline" data-testid={`${id}-clear`}>
            <X className="h-3.5 w-3.5" /> Clear
          </button>
        )}
      </div>
      {buttons.length > 2 && (
        <div className="flex gap-1.5 overflow-x-auto pb-1" role="group" aria-label="Show">
          {buttons.map(([key, label, n]) => (
            <button key={key} onClick={() => set({ show: key })} aria-pressed={(view.show || "") === key} className={chip((view.show || "") === key)} data-testid={`${id}-show-${key || "all"}`}>
              {label} <span className="opacity-60 tabular-nums">{n}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/** Column heading that sorts: first press down the alphabet (or oldest first), second press reversed. */
export function SortTh({ list, by, children, className }) {
  const { view, set } = list;
  const up = view.sort === by, down = view.sort === `-${by}`;
  const Arrow = down ? ArrowDown : ArrowUp;
  return (
    <Th className={className}>
      <button onClick={() => set({ sort: up ? `-${by}` : by })} className="inline-flex items-center gap-1 font-semibold hover:text-slate-900" title="Sort">
        {children}<Arrow className={`h-3 w-3 ${up || down ? "text-red-600" : "text-slate-300"}`} />
      </button>
    </Th>
  );
}

/** "50 of 312, total ₹4,20,000" and the button for the next rows. */
export function ListFoot({ list }) {
  const { cfg, found, page, more, all } = list;
  if (!found.length) return null;
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2.5 text-[13px] text-slate-600 border-t border-slate-100" data-testid={`${list.id}-foot`}>
      <span className="tabular-nums">{page.length < found.length ? `${page.length} of ${found.length}` : found.length} {found.length === 1 ? "record" : "records"}</span>
      {cfg.total && <span>Total <strong className="text-slate-900 tabular-nums">{inr(found.reduce((s, r) => s + (Number(cfg.total(r)) || 0), 0))}</strong></span>}
      {page.length < found.length && (
        <span className="flex gap-3 ml-auto">
          <button onClick={more} className="text-red-700 font-medium hover:underline" data-testid={`${list.id}-more`}>Show 50 more</button>
          <button onClick={all} className="text-slate-600 hover:underline">Show all</button>
        </span>
      )}
    </div>
  );
}
