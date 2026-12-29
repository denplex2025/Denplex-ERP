import { CrudPage, StatusBadge } from "@/components/erp/CrudPage";
import { fmtDate } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import { RefreshCw } from "lucide-react";
import api from "@/lib/api";
import { toast } from "sonner";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "@/components/ui/dialog";

const SOURCE_OPTIONS = [
  { value: "manual", label: "Manual" },
  { value: "indiamart", label: "IndiaMART" },
  { value: "tradeindia", label: "TradeIndia" },
  { value: "email", label: "Email" },
  { value: "b2b", label: "B2B Site" },
  { value: "website", label: "Website" },
  { value: "referral", label: "Referral" },
  { value: "meta_ads", label: "Facebook / Instagram ad" },
];
const SOURCE_LABEL = Object.fromEntries(SOURCE_OPTIONS.map((o) => [o.value, o.label]));
// Set by the WhatsApp welcome (Settings, IndiaMART & TradeIndia). Skipped leads show nothing.
const WA_LABEL = { sent: "WhatsApp sent", sending: "WhatsApp sending", failed: "WhatsApp not sent" };

const fields = [
  { name: "name", label: "Name", required: true },
  { name: "company", label: "Company" },
  { name: "phone", label: "Phone (with country code)" },
  { name: "email", label: "Email" },
  { name: "source", label: "Source", type: "select", options: SOURCE_OPTIONS },
  { name: "status", label: "Status", type: "select", options: [
      {value:"new",label:"New"},{value:"to_check",label:"To check"},{value:"contacted",label:"Contacted"},{value:"qualified",label:"Qualified"},
      {value:"converted",label:"Converted"},{value:"lost",label:"Lost"}] },
  { name: "product", label: "Product" },
  { name: "quantity", label: "Quantity" },
  { name: "city", label: "City" },
  { name: "state", label: "State" },
  { name: "requirement", label: "Requirement", type: "textarea", full: true },
  { name: "notes", label: "Notes", type: "textarea", full: true },
];

const cols = [
  { key: "created_at", label: "Date", sort: (r) => r.enquiry_at || r.created_at, render: (r) => <span className="whitespace-nowrap">{fmtDate(r.enquiry_at || r.created_at)}</span> },
  { key: "source", label: "Source", render: (r) => SOURCE_LABEL[r.source] || r.source || "—" },
  { key: "name", label: "Buyer", render: (r) => (
      <div className="min-w-[9rem]">
        <div className="text-slate-900">{r.name || "—"}</div>
        {r.company ? <div className="text-xs text-slate-500">{r.company}</div> : null}
      </div>
    ) },
  { key: "product", label: "Product", render: (r) => <span className="line-clamp-2 max-w-[16rem]">{r.product || r.requirement || "—"}</span> },
  { key: "quantity", label: "Qty", render: (r) => r.quantity || "—" },
  { key: "city", label: "City", render: (r) => r.city || r.location || "—" },
  { key: "phone", label: "Phone", render: (r) => (
      <div className="whitespace-nowrap">
        <div>{r.phone || "—"}</div>
        {WA_LABEL[r.whatsapp_welcome?.status] ? (
          <div className={`text-xs ${r.whatsapp_welcome.status === "failed" ? "text-amber-700" : "text-slate-500"}`}
               title={r.whatsapp_welcome.error || ""}>
            {WA_LABEL[r.whatsapp_welcome.status]}
          </div>
        ) : null}
      </div>
    ) },
  { key: "status", label: "Status", render: (r) => <StatusBadge status={r.status} /> },
];

const ago = (iso) => {
  if (!iso) return "";
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (Number.isNaN(mins)) return "";
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const h = Math.round(mins / 60);
  return h < 24 ? `${h} hr ago` : new Date(iso).toLocaleDateString("en-IN", { day: "2-digit", month: "short" });
};

function MarketplaceLine({ st }) {
  if (!st) return null;
  const on = ["indiamart", "indiamart_email", "tradeindia", "email_enquiry"].filter((k) => st[k]?.connected);
  if (!on.length) {
    return (
      <p className="text-xs text-slate-500 mb-3" data-testid="ml-status">
        IndiaMART, TradeIndia and enquiry emails aren't connected yet. <Link to="/app/settings?tab=marketplaces" className="text-slate-700 underline">Connect them in Settings</Link> and new enquiries come in here on their own.
      </p>
    );
  }
  return (
    <p className="text-xs text-slate-500 mb-3" data-testid="ml-status">
      {on.map((k, i) => {
        const m = st[k];
        const txt = m.last_error ? "needs attention in Settings" : m.last_ok_at ? `checked ${ago(m.last_ok_at)}` : "waiting for the first check";
        return (
          <span key={k}>
            {i ? " · " : ""}{m.label} <span className={m.last_error ? "text-amber-700" : ""}>{txt}</span>
          </span>
        );
      })}
    </p>
  );
}

// Until Dec 23 2026 "Fetch leads from email" added the newest inbox mails as leads, OTPs, bills,
// promotions and tender alerts included. This note lists those leads (the server knows them by how
// they were stored) so a person can tick and clear them. Cleared leads go to the Recycle Bin.
function OldEmailLeadsNote({ onCleared }) {
  const [data, setData] = useState(null);
  const [open, setOpen] = useState(false);
  const [pick, setPick] = useState(new Set());
  const [busy, setBusy] = useState(false);
  const load = () => api.get("/leads/email-cleanup", { silent: true }).then((r) => setData(r.data)).catch(() => setData(null));
  useEffect(() => { load(); }, []);
  if (!data?.count) return null;
  const openList = () => {
    // Leads someone already worked on (status changed from New) start unticked.
    setPick(new Set(data.rows.filter((r) => (r.status || "new") === "new").map((r) => r.id)));
    setOpen(true);
  };
  const flip = (id) => setPick((p) => { const n = new Set(p); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const clear = async () => {
    setBusy(true);
    try {
      const r = await api.post("/leads/email-cleanup", { ids: [...pick] });
      toast.success(`${r.data.moved} ${r.data.moved === 1 ? "lead" : "leads"} moved to the Recycle Bin`);
      setOpen(false); load(); onCleared && onCleared();
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not clear"); }
    finally { setBusy(false); }
  };
  return (
    <>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3 border-l-2 border-amber-400 bg-amber-50 px-3 py-2.5" data-testid="old-email-leads">
        <p className="text-sm text-slate-700 max-w-3xl">
          {data.count} {data.count === 1 ? "lead was" : "leads were"} added by the old "Fetch leads from email" button, which took every recent
          inbox mail, including OTPs, bills and promotions.
        </p>
        <Button size="sm" variant="outline" className="rounded-sm bg-white" onClick={openList} data-testid="old-email-leads-open">Review and clear</Button>
      </div>
      <Dialog open={open} onOpenChange={(v) => { if (!v) setOpen(false); }}>
        <DialogContent className="rounded-sm max-w-2xl" data-testid="old-email-leads-dialog">
          <DialogHeader><DialogTitle className="font-display">Leads from the old email button</DialogTitle></DialogHeader>
          <p className="text-sm text-slate-600">Untick any real enquiry you want to keep. The rest go to the Recycle Bin, where you can restore them.</p>
          <div className="max-h-[50vh] overflow-y-auto border border-slate-200 divide-y divide-slate-100">
            {data.rows.map((r) => (
              <label key={r.id} className="flex items-start gap-3 px-3 py-2 text-sm cursor-pointer hover:bg-slate-50">
                <input type="checkbox" className="mt-1" checked={pick.has(r.id)} onChange={() => flip(r.id)} disabled={busy} />
                <span className="min-w-0">
                  <span className="block text-slate-900 truncate">{r.requirement || "(no subject)"}</span>
                  <span className="block text-xs text-slate-500 truncate">{r.name}{r.email ? ` · ${r.email}` : ""}{r.status && r.status !== "new" ? ` · ${r.status}` : ""}</span>
                </span>
              </label>
            ))}
          </div>
          <DialogFooter>
            <Button variant="outline" className="rounded-sm" onClick={() => setOpen(false)}>Cancel</Button>
            <Button onClick={clear} disabled={busy || pick.size === 0} className="rounded-sm bg-red-600 hover:bg-red-700" data-testid="old-email-leads-clear">
              {busy ? "Clearing…" : `Move ${pick.size} to Recycle Bin`}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

export default function Leads() {
  const [syncing, setSyncing] = useState(false);
  const [tick, setTick] = useState(0);
  const [ml, setMl] = useState(null);
  const loadMl = () => api.get("/leads/marketplaces").then((r) => setMl(r.data)).catch(() => setMl(null));
  useEffect(() => { loadMl(); }, []);
  const sync = async () => {
    setSyncing(true);
    try {
      const r = await api.post("/leads/marketplaces/sync?source=all");
      const res = (r.data.results || []).filter((x) => x.skipped !== "not_connected");
      if (!res.length) toast.message("Connect IndiaMART, TradeIndia or enquiry emails in Settings first");
      else {
        const bad = res.filter((x) => !x.ok && x.skipped !== "too_soon");
        if (r.data.added) toast.success(`${r.data.added} new ${r.data.added === 1 ? "enquiry" : "enquiries"} added`);
        else if (!bad.length) toast.message("No new enquiries");
        bad.forEach((x) => toast.error(x.message || "Check failed"));
      }
      setTick((t) => t + 1); loadMl();
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not check"); }
    finally { setSyncing(false); }
  };
  return (
    <CrudPage
      key={tick}
      list={{ date: (r) => r.enquiry_at || r.created_at, sort: "-created_at" }}
      testid="leads-page"
      overline="Sales"
      title="Leads"
      subtitle="Buyer enquiries from IndiaMART, TradeIndia, your mailboxes and website forms, in one list. Reach any of them on WhatsApp."
      endpoint="/leads"
      fields={fields}
      columns={cols}
      defaults={{ status: "new", source: "manual" }}
      whatsappField="phone"
      emptyLabel="No leads yet. Click 'New' to add your first."
      aboveTable={<><OldEmailLeadsNote onCleared={() => setTick((t) => t + 1)} /><MarketplaceLine st={ml} /></>}
      extraTopActions={
        <>
          <Button onClick={sync} disabled={syncing} variant="outline" className="rounded-sm border-slate-300" data-testid="marketplace-sync">
            <RefreshCw className={`h-4 w-4 mr-1 ${syncing ? "animate-spin" : ""}`} /> Check for new enquiries
          </Button>
        </>
      }
    />
  );
}
