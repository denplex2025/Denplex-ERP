
/**
 * M.9 — Centralized status badge with consistent color coding across the app.
 *
 * Standard semantic colors:
 *   - Red:     Delayed / Overdue / Rejected / Cancelled / Critical
 *   - Blue:    Running / In Progress / Sent / Active
 *   - Amber:   QC Hold / Pending Review / Partial / Waiting
 *   - Emerald: Completed / Paid / Approved / Issued / Ready
 *   - Slate:   Planned / Draft / Unused / Inactive (neutral)
 */

// Fiori "object status" style: a soft fill, a coloured dot and the status in sentence case.
// Colour carries the meaning (red = needs action, amber = waiting, green = done, blue = moving,
// grey = not started), so the brand red is never used for a status that is fine.
const COLOR_PALETTE = {
  red:     { chip: "bg-rose-50 text-rose-800 ring-rose-200",       dot: "bg-rose-600" },
  blue:    { chip: "bg-sky-50 text-sky-800 ring-sky-200",          dot: "bg-sky-600" },
  amber:   { chip: "bg-amber-50 text-amber-800 ring-amber-200",    dot: "bg-amber-500" },
  emerald: { chip: "bg-emerald-50 text-emerald-800 ring-emerald-200", dot: "bg-emerald-600" },
  slate:   { chip: "bg-slate-100 text-slate-700 ring-slate-200",   dot: "bg-slate-400" },
  purple:  { chip: "bg-violet-50 text-violet-800 ring-violet-200", dot: "bg-violet-600" },
};

export const STATUS_COLOR = {
  planned: "slate", draft: "slate", pending: "slate", new: "blue", one_time: "slate",
  in_progress: "blue", running: "blue", contacted: "blue", qualified: "purple", repeat: "purple",
  qc: "amber", qc_hold: "amber", inspection_hold: "amber",
  on_hold: "amber", paused: "amber",
  completed: "emerald", done: "emerald", ready: "emerald", received: "emerald",
  cancelled: "slate", canceled: "slate", lost: "red",
  paid: "emerald", partial: "amber", partially_used: "amber",
  unpaid: "red", sent: "blue", overdue: "red",
  used: "emerald", unused: "slate",
  pass: "emerald", fail: "red", rework: "amber",
  accepted: "emerald", rejected: "red", converted: "emerald",
  issued: "emerald", settled: "slate",
  active: "emerald", inactive: "slate", delayed: "red",
  manufactured: "slate", bought_out: "blue", ready_made: "purple",
};

const formatLabel = (s) => {
  const t = (s || "—").toString().replace(/[_-]+/g, " ").trim().toLowerCase();
  return t.charAt(0).toUpperCase() + t.slice(1);
};

export default function StatusBadge({ status, color, label, className = "" }) {
  const key = (status || "").toString().trim().toLowerCase();
  const c = color || STATUS_COLOR[key] || "slate";
  const tone = COLOR_PALETTE[c] || COLOR_PALETTE.slate;
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap ring-1 ring-inset ${tone.chip} ${className}`}
      data-testid={`status-badge-${key}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${tone.dot}`} aria-hidden="true" />
      {label || formatLabel(status)}
    </span>
  );
}
