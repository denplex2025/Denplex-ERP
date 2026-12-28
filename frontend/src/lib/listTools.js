/** Search, filter, sort and export logic behind <ListBar> (components/erp/ListTools.jsx). No React
 * here, so it can be tested on its own: see listTools.test.js. */
import { fyLabelFor, fyToRange } from "@/lib/fiscalYear";
import { todayISO } from "@/lib/dates";

const str = (v) => (v === null || v === undefined ? "" : String(v));

export const PERIODS = [
  ["", "Any date"], ["month", "This month"], ["last-month", "Last month"], ["fy", "This FY"], ["last-fy", "Last FY"],
];

export function periodRange(period, today = todayISO()) {
  const [y, m] = today.split("-").map(Number);
  const month = (yy, mm) => {
    const d = new Date(Date.UTC(yy, mm, 0));
    const p = `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
    return { from: `${p}-01`, to: `${p}-${d.getUTCDate()}` };
  };
  if (period === "month") return month(y, m);
  if (period === "last-month") return month(y, m - 1);
  const at = new Date(y - (period === "last-fy" ? 1 : 0), m - 1, 1);
  return period === "fy" || period === "last-fy" ? fyToRange(fyLabelFor(at)) : null;
}

/** Every word typed must appear somewhere in the row, in any order: "apex ball" finds Apex, Hub ball. */
export function matchesSearch(text, q) {
  const hay = str(text).toLowerCase();
  return str(q).toLowerCase().split(/\s+/).every((w) => hay.includes(w));
}

export function applyFilters(rows, view, cfg) {
  const range = view.period && cfg.date ? periodRange(view.period) : null;
  const quick = (cfg.quick || []).find((x) => x.key === view.show);
  return rows.filter((r) => {
    if (view.q && !matchesSearch(cfg.text(r), view.q)) return false;
    if (quick ? !quick.test(r) : view.show && cfg.status && str(cfg.status(r)) !== view.show) return false;
    if (range) {
      const d = str(cfg.date(r)).slice(0, 10);
      if (!d || d < range.from || d > range.to) return false;
    }
    return true;
  });
}

/** sort is "key" or "-key" (descending). Empty values always go last. */
export function sortRows(rows, sort, sorts) {
  const desc = str(sort).startsWith("-");
  const get = sorts?.[desc ? sort.slice(1) : sort];
  if (!get) return rows;
  const blank = (v) => v === null || v === undefined || v === "";
  return [...rows].sort((a, b) => {
    const x = get(a), y = get(b);
    if (blank(x) || blank(y)) return blank(x) - blank(y);
    const c = typeof x === "number" && typeof y === "number" ? x - y : str(x).localeCompare(str(y), "en", { numeric: true });
    return desc ? -c : c;
  });
}

export function statusCounts(rows, cfg) {
  const out = new Map();
  if (cfg.status) for (const r of rows) { const s = str(cfg.status(r)); if (s) out.set(s, (out.get(s) || 0) + 1); }
  return out;
}

/** CSV that Excel opens with ₹ and names intact. A leading = + - @ is quoted so it stays text. */
export function toCSV(columns, rows) {
  const cell = (v) => {
    let s = str(v);
    if (typeof v !== "number" && /^[=+\-@\t]/.test(s)) s = `'${s}`;
    return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return "\uFEFF" + [columns.map((c) => cell(c.label)), ...rows.map((r) => columns.map((c) => cell(c.value(r))))].map((l) => l.join(",")).join("\r\n");
}
