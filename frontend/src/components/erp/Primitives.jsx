// Reusable page primitives
import { cn } from "@/lib/utils";
import { money } from "@/lib/currency";

// Page header, after Fiori's dynamic page header and Odoo's control panel: a small line of
// context above the title, the title, one line of description, and the page's actions on the
// right. On a phone (Koshix portrait) the actions drop under the title and wrap, so no button is
// pushed off the screen.
export const PageHeader = ({ overline, title, subtitle, actions }) => (
  <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between mb-5" data-testid="page-header">
    <div className="min-w-0">
      {overline && <div className="text-[13px] font-medium text-slate-500">{overline}</div>}
      <h1 className="font-display text-[22px] sm:text-[26px] font-bold leading-tight tracking-tight text-slate-900 mt-0.5">{title}</h1>
      {subtitle && <p className="text-sm text-slate-600 mt-1 max-w-3xl">{subtitle}</p>}
    </div>
    {actions && <div className="flex flex-wrap items-center gap-2 sm:justify-end shrink-0">{actions}</div>}
  </div>
);

export const Card = ({ className, children, ...props }) => (
  <div className={cn("bg-white border border-[color:var(--erp-line,#E2E5E9)] rounded-md", className)} {...props}>{children}</div>
);

// KPI tile (Fiori "numeric header" / Zoho summary card): label, figure, one line of context.
export const Stat = ({ label, value, hint, accent, testid }) => (
  <div className="bg-white border border-[color:var(--erp-line,#E2E5E9)] rounded-md px-4 py-3.5" data-testid={testid}>
    <div className="text-[13px] font-medium text-slate-500 truncate">{label}</div>
    <div className={cn("font-display text-2xl sm:text-[28px] font-bold leading-tight mt-1 tabular-nums break-words", accent || "text-slate-900")}>{value}</div>
    {hint && <div className="text-xs text-slate-500 mt-1">{hint}</div>}
  </div>
);

export const Empty = ({ label }) => (
  <div className="text-center py-12 px-4 text-sm text-slate-500">
    <div className="mx-auto mb-2 h-9 w-9 rounded-full bg-slate-100 flex items-center justify-center" aria-hidden="true">
      <svg viewBox="0 0 24 24" className="h-4 w-4 text-slate-400" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 7h18M3 12h18M3 17h10" strokeLinecap="round" /></svg>
    </div>
    {label || "No data yet."}
  </div>
);

// Column headings in sentence case, on a light band that stays put while the rows scroll.
export const Th = ({ children, className }) => (
  <th className={cn("text-left text-[12.5px] font-semibold text-slate-600 px-4 py-2.5 border-b border-[color:var(--erp-line,#E2E5E9)] bg-[color:var(--erp-head,#F7F8F9)] whitespace-nowrap", className)}>{children}</th>
);

export const Td = ({ children, className }) => (
  <td className={cn("px-4 py-2.5 text-sm text-slate-700 border-b border-slate-100 align-middle", className)}>{children}</td>
);

// Kept under the old name so the pages importing it do not all have to change at once, but the
// symbol and grouping now come from the company currency setting rather than being hardcoded.
// New code should import { money } from "@/lib/currency" directly.
export function inr(n) {
  return money(n);
}

export function fmtDate(s) {
  if (!s) return "—";
  try { return new Date(s).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }); }
  catch { return s; }
}
