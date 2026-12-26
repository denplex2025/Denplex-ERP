import { toast } from "sonner";
import { UserPlus, MailCheck, FileSearch, Bell, X, ChevronRight } from "lucide-react";

// The pop-up for new leads, POs & payments and tenders (useNewItems.js). One card, however many
// pages have something new: a row per page with its icon, what came in, the newest name and the
// count, and the whole row opens that page. Archivo and the ERP's red, like the rest of the app.

const ICONS = { leads: UserPlus, email_docs: MailCheck, tenders: FileSearch };

function Row({ row, onOpen }) {
  const Icon = ICONS[row.sec] || Bell;
  return (
    <button type="button" onClick={onOpen} data-testid={`new-items-row-${row.sec}`}
      className="group w-full flex items-center gap-3 px-3 py-2.5 text-left rounded-md hover:bg-slate-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-red-600">
      <span className="h-9 w-9 shrink-0 rounded-full flex items-center justify-center"
        style={{ background: "var(--erp-accent-soft, #FBE6E9)", color: "var(--erp-accent, #D1001C)" }}>
        <Icon className="h-[18px] w-[18px]" strokeWidth={2.1} />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block text-[14px] font-semibold text-slate-900 leading-tight">{row.title}</span>
        {row.detail ? <span className="block text-[12.5px] text-slate-500 truncate mt-0.5">{row.detail}</span> : null}
      </span>
      <ChevronRight className="h-4 w-4 shrink-0 text-slate-400 transition-transform group-hover:translate-x-0.5" />
    </button>
  );
}

function Card({ id, rows, onOpen }) {
  const single = rows.length === 1;
  return (
    <div role="status" aria-live="polite" data-testid="new-items-toast"
      className="w-[min(380px,calc(100vw-24px))] bg-white border border-slate-200 rounded-lg shadow-[0_12px_32px_rgba(15,23,42,0.14)] overflow-hidden"
      style={{ fontFamily: "inherit" }}>
      <div className="flex items-center justify-between gap-2 pl-4 pr-1.5 pt-2.5 pb-1">
        <span className="flex items-center gap-1.5 text-[12px] font-medium text-slate-500">
          <span className="h-1.5 w-1.5 rounded-full" style={{ background: "var(--erp-accent, #D1001C)" }} aria-hidden="true" />
          {single ? "Just in" : "Waiting for you"}
        </span>
        <button type="button" onClick={() => toast.dismiss(id)} aria-label="Close"
          className="h-7 w-7 flex items-center justify-center rounded-md text-slate-400 hover:text-slate-700 hover:bg-slate-100">
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="px-1 pb-1.5">
        {rows.map((r) => <Row key={r.sec} row={r} onOpen={() => { toast.dismiss(id); onOpen(r.path); }} />)}
      </div>
    </div>
  );
}

// rows: [{ sec, path, title, detail }]
export function showNewItems(rows, onOpen) {
  if (!rows.length) return;
  toast.custom((id) => <Card id={id} rows={rows} onOpen={onOpen} />, { id: "new-items", duration: 10000 });
}
