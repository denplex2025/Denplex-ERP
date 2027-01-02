import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import api from "@/lib/api";
import { toast } from "sonner";
import { useAuth } from "@/lib/auth";
import { PageHeader, Card, Th, Td, Empty, fmtDate } from "@/components/erp/Primitives";
import { ListBar, ListFoot, SortTh, useListTools } from "@/components/erp/ListTools";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "@/components/ui/dialog";

// Sales > PO Tracker: every customer PO of the last year, with exactly what its customer sees when
// they type the PO number on denplex.co. Until somebody updates a PO it runs on the usual times.
// The rules are in backend/po_tracking.py.

const SELECT = "h-10 w-full rounded-sm border border-slate-300 bg-white px-2 text-sm";
const Label = ({ text, hint, children }) => (
  <label className="block text-sm">
    <span className="font-medium text-slate-700">{text}</span>
    <span className="mt-1 block">{children}</span>
    {hint ? <span className="mt-1 block text-xs text-slate-500">{hint}</span> : null}
  </label>
);
const SOURCE = { estimate: "Estimate from usual times", invoice: "From the invoice", sale_order: "From the sale order", work_order: "From work orders", manual: "Set by you" };
const sourceText = (r) => (r.source === "manual" && r.manual.updated_by ? `Set by ${r.manual.updated_by}, ${fmtDate(r.manual.updated_at)}` : SOURCE[r.source]);
const when = (r) => {
  if (r.late) return "Date being confirmed";
  if (r.stage === "dispatched" && r.dispatched_on) return `Dispatched ${fmtDate(r.dispatched_on)}`;
  if (!r.expected_to) return "";
  return r.expected_from !== r.expected_to ? `${fmtDate(r.expected_from)} to ${fmtDate(r.expected_to)}` : fmtDate(r.expected_to);
};
const closed = (r) => ["dispatched", "delivered", "cancelled"].includes(r.stage);

function Sees({ r }) {
  if (r.hidden) return <span className="text-slate-500">Hidden from the website</span>;
  if (r.off_site) return <span className="text-slate-500">Not shown: an older PO with no news. Set its stage to show it.</span>;
  if (r.shared) return <span className="text-amber-700">Not shown: two customers use this number</span>;
  return (
    <div className="min-w-[11rem]">
      <div className="flex justify-between gap-3">
        <span className="text-slate-900">{r.label}</span>
        {r.percent !== null ? <span className="tabular-nums text-slate-900">{r.percent}%</span> : null}
      </div>
      {r.percent !== null ? (
        <div className="mt-1 h-1.5 rounded-full bg-slate-100 overflow-hidden">
          <div className={`h-full ${closed(r) ? "bg-emerald-600" : "bg-red-600"}`} style={{ width: `${r.percent}%` }} />
        </div>
      ) : null}
      <div className={`mt-1 text-xs ${r.late ? "text-amber-700" : "text-slate-500"}`}>{when(r)}</div>
    </div>
  );
}

function UpdateDialog({ row, kinds, stages, onClose, onSaved }) {
  const m = row.manual;
  const [f, setF] = useState({
    kind: m.kind || "", kind_for_customer: false, stage: m.stage || "", percent: m.percent ?? "",
    expected_date: m.expected_date || "", hidden: row.hidden,
  });
  const [busy, setBusy] = useState(false);
  const set = (k, v) => setF((p) => ({ ...p, [k]: v }));
  const stage = stages.find((s) => s.key === f.stage);
  const takesPercent = stage && stage.percent !== null && stage.percent !== 100;
  const save = async () => {
    setBusy(true);
    try {
      await api.put("/po-tracker", {
        po_number: row.po_number, customer_id: row.customer_id, ...f,
        percent: takesPercent && f.percent !== "" ? Number(f.percent) : null,
      });
      toast.success(`PO ${row.po_number} updated`);
      onSaved(); onClose();
    } catch (e) {
      const d = e?.response?.data?.detail;
      toast.error(typeof d === "string" ? d : "Could not save. Check the percentage and the date.");
    } finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-lg rounded-sm">
        <DialogHeader><DialogTitle>PO {row.po_number}, {row.customer_name}</DialogTitle></DialogHeader>
        <div className="space-y-4">
          <Label text="Stage" hint="Your customer sees this stage on the website. An invoice for the whole PO still moves it to Dispatched.">
            <select className={SELECT} value={f.stage} onChange={(e) => setF((p) => ({ ...p, stage: e.target.value, percent: "" }))} data-testid="pt-stage">
              <option value="">Automatic</option>
              {stages.map((s) => <option key={s.key} value={s.key}>{s.label}{s.percent !== null ? ` (${s.percent}%)` : ""}</option>)}
            </select>
          </Label>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <Label text="Percentage" hint={takesPercent ? "Blank uses the stage's own." : "Pick a stage first."}>
              <Input type="number" min="0" max="99" className="rounded-sm" disabled={!takesPercent} value={f.percent}
                placeholder={takesPercent ? String(stage.percent) : ""} onChange={(e) => set("percent", e.target.value)} data-testid="pt-percent" />
            </Label>
            <Label text="Delivery date" hint="Blank uses the sale order's date, or the usual time.">
              <Input type="date" className="rounded-sm" value={f.expected_date} onChange={(e) => set("expected_date", e.target.value)} data-testid="pt-date" />
            </Label>
          </div>
          <Label text="Kind of work" hint="Sets the usual time while nobody has given a date.">
            <select className={SELECT} value={f.kind} onChange={(e) => set("kind", e.target.value)} data-testid="pt-kind">
              <option value="">Automatic ({kinds.find((k) => k.key === row.kind)?.label})</option>
              {kinds.map((k) => <option key={k.key} value={k.key}>{k.label}, {k.days} days</option>)}
            </select>
          </Label>
          {f.kind ? (
            <label className="flex items-start gap-2 text-sm text-slate-700">
              <input type="checkbox" className="mt-0.5" checked={f.kind_for_customer} onChange={(e) => set("kind_for_customer", e.target.checked)} data-testid="pt-kind-customer" />
              Use this for all POs from {row.customer_name}
            </label>
          ) : null}
          <label className="flex items-start gap-2 text-sm text-slate-700">
            <input type="checkbox" className="mt-0.5" checked={f.hidden} onChange={(e) => set("hidden", e.target.checked)} data-testid="pt-hidden" />
            Hide this PO from the website
          </label>
        </div>
        <DialogFooter>
          <Button variant="outline" className="rounded-sm" onClick={onClose}>Cancel</Button>
          <Button className="rounded-sm bg-red-600 hover:bg-red-700" onClick={save} disabled={busy} data-testid="pt-save">{busy ? "Saving…" : "Save"}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function SiteSettings({ value, onSaved }) {
  const save = async (patch) => {
    try { await api.put("/po-tracker/settings", { ...value, ...patch }); toast.success("Saved"); onSaved(); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not save"); }
  };
  return (
    <Card className="p-4 mb-4 flex flex-wrap items-center gap-x-6 gap-y-3 text-sm text-slate-700">
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={value.enabled} onChange={(e) => save({ enabled: e.target.checked })} data-testid="pt-enabled" />
        Customers can check POs on the website
      </label>
      <label className="flex flex-wrap items-center gap-2">
        Besides the PO number, ask for
        <select className="h-8 rounded-sm border border-slate-300 bg-white px-2" value={value.second_detail} onChange={(e) => save({ second_detail: e.target.value })} data-testid="pt-second">
          <option value="none">nothing else</option>
          <option value="company">the company name</option>
          <option value="phone">the last 4 digits of their phone</option>
          <option value="value">the PO value</option>
        </select>
      </label>
    </Card>
  );
}

export default function POTracker() {
  const { user } = useAuth();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(null);
  const load = () => api.get("/po-tracker").then((r) => { setData(r.data); setError(""); })
    .catch((e) => setError(e?.response?.data?.detail || "Could not load"));
  useEffect(() => { load(); }, []);
  const rows = data?.rows || [];
  const kindLabel = (r) => data.kinds.find((k) => k.key === r.kind)?.label;
  const list = useListTools("po-tracker", rows, {
    text: (r) => `${r.po_number} ${r.customer_name} ${r.sale_order_code} ${r.items.join(" ")}`,
    date: (r) => r.ordered, sort: "-ordered",
    quick: [
      { key: "late", label: "Needs a date", test: (r) => r.late && !r.hidden && !r.off_site },
      { key: "open", label: "Open", test: (r) => !closed(r) && !r.off_site },
      { key: "closed", label: "Dispatched or closed", test: closed },
      { key: "older", label: "Older, no news", test: (r) => r.off_site },
    ],
    sorts: { ordered: (r) => r.ordered, customer: (r) => r.customer_name, po: (r) => r.po_number, expected: (r) => r.expected_to },
    csv: [
      { label: "PO", value: (r) => r.po_number }, { label: "PO date", value: (r) => r.ordered }, { label: "Customer", value: (r) => r.customer_name },
      { label: "Kind", value: (r) => r.kind }, { label: "Status", value: (r) => r.label }, { label: "Percent", value: (r) => r.percent ?? "" },
      { label: "Expected by", value: (r) => r.expected_to }, { label: "Source", value: (r) => r.source },
    ],
  });
  return (
    <div data-testid="po-tracker-page">
      <PageHeader overline="Sales" title="PO Tracker"
        subtitle="What each customer sees when they type their PO number on your website. A PO runs on your usual times until you update it here." />
      {data && user?.role === "admin" ? <SiteSettings value={data.settings} onSaved={load} /> : null}
      {rows.length ? <ListBar list={list} placeholder="Search PO, customer or item…" /> : null}
      <Card className="overflow-x-auto">
        {error ? <Empty label={error} /> : !data ? <Empty label="Loading…" /> : !rows.length ? (
          <Empty label={<>No customer POs yet. They come from <Link className="underline" to="/app/email-docs">POs &amp; Payments Email</Link> and from sale orders with a customer PO number.</>} />
        ) : !list.found.length ? <Empty label="Nothing matches. Clear the search or pick another button." /> : (
          <table className="erp-stack w-full">
            <thead><tr>
              <SortTh list={list} by="po">PO</SortTh><SortTh list={list} by="customer">Customer</SortTh><Th>Kind of work</Th>
              <SortTh list={list} by="expected">Customer sees</SortTh><Th>Where it comes from</Th><Th></Th>
            </tr></thead>
            <tbody>
              {list.page.map((r) => (
                <tr key={`${r.customer_id}-${r.po_number}`} className="align-top">
                  <Td><div className="text-slate-900">{r.po_number}</div><div className="text-xs text-slate-500">{fmtDate(r.ordered)}</div></Td>
                  <Td><div className="text-slate-900">{r.customer_name}</div><div className="text-xs text-slate-500 truncate max-w-[16rem]" title={r.items.join(", ")}>{r.items.join(", ")}</div></Td>
                  <Td>{kindLabel(r)}{r.kind_from === "guess" ? <div className="text-xs text-slate-500">Guessed from the items</div> : null}</Td>
                  <Td><Sees r={r} /></Td>
                  <Td className="text-xs text-slate-500">{sourceText(r)}</Td>
                  <Td><Button size="sm" variant="outline" className="rounded-sm" onClick={() => setEditing(r)} data-testid="pt-update">Update</Button></Td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      {rows.length ? <ListFoot list={list} /> : null}
      {editing ? <UpdateDialog row={editing} kinds={data.kinds} stages={data.stages} onClose={() => setEditing(null)} onSaved={load} /> : null}
    </div>
  );
}
