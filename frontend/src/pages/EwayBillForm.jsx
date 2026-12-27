import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import api from "@/lib/api";
import { fmtDate, inr } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { ArrowLeft, Save, FileCheck2, Search } from "lucide-react";
import { toast } from "sonner";

// Making an e-way bill from a sale invoice.
//
// The server decides what is sent and what is wrong with it (backend/eway.py). This page sends it
// the form as it stands on the screen, shows the result in a box, and files only after a second
// press. In test mode nothing is written on the invoice.

const Fld = ({ label, required, hint, children }) => (
  <div><Label className="text-[11px] uppercase tracking-wider text-slate-500">{label}{required ? <span className="text-red-500"> *</span> : null}</Label><div className="mt-1">{children}</div>{hint ? <p className="mt-1 text-[11px] text-slate-500">{hint}</p> : null}</div>
);
const Section = ({ title, children }) => (
  <div className="border border-slate-200 rounded-md p-4 mb-4">
    <h3 className="text-sm font-semibold text-slate-800 mb-3">{title}</h3>
    <div className="grid grid-cols-1 md:grid-cols-3 gap-3">{children}</div>
  </div>
);
const sel = "w-full h-9 text-sm border border-slate-200 rounded-sm px-2 bg-white";
const why = (e, fallback) => (typeof e?.response?.data?.detail === "string" ? e.response.data.detail : fallback);
const today = () => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });

const BLANK = {
  transaction_type: "Regular",
  dispatch_gstin: "", dispatch_name: "", dispatch_state: "Gujarat", dispatch_place: "", dispatch_pin: "", dispatch_address: "",
  ship_gstin: "", ship_name: "", ship_state: "", ship_place: "", ship_pin: "", ship_address: "",
  transporter_name: "", transporter_id: "",
  mode: "Road", vehicle_type: "Regular", vehicle_no: "", trans_doc_no: "", trans_doc_date: "", distance_km: "",
};
const filled = (o) => Object.fromEntries(Object.entries(o || {}).filter(([, v]) => v !== "" && v !== null && v !== undefined && v !== 0));

const Fact = ({ label, children }) => (
  <div className="flex justify-between gap-4 py-1.5 border-b border-slate-100 last:border-0"><span className="text-slate-500 shrink-0">{label}</span><span className="text-right text-slate-900">{children}</span></div>
);
const Notes = ({ items, tone, testid }) => (items?.length ? (
  <ul data-testid={testid} className={`text-sm border-l-2 pl-3 py-1 space-y-1 ${tone === "bad" ? "border-red-400 text-red-800" : "border-amber-400 text-amber-900"}`}>
    {items.map((x) => <li key={x}>{x}</li>)}
  </ul>
) : null);

export default function EwayBillForm() {
  const { id } = useParams();
  const navg = useNavigate();
  const [inv, setInv] = useState(null);
  const [st, setSt] = useState(null);                  // the bill, the mode, past tries
  const [f, setF] = useState(BLANK);
  const [typed, setTyped] = useState({ no: "", on: today() });
  const [ei, setEi] = useState({ irn: "", ack_no: "", ack_date: "", signed_qr: "" });
  const [busy, setBusy] = useState("");
  const [review, setReview] = useState(null);          // the check result shown before filing
  const [cancelling, setCancelling] = useState(null);  // {test_run_id?, no, reason_code, reason_remark}
  const set = (k, v) => setF((p) => ({ ...p, [k]: v }));

  const load = useCallback(async (keepForm) => {
    const [i, e] = await Promise.all([api.get(`/invoices/${id}`), api.get(`/invoices/${id}/eway-bill`)]);
    setInv(i.data); setSt(e.data);
    setTyped({ no: e.data.eway_bill_no || "", on: e.data.eway_generated_at || today() });
    setEi({ irn: i.data.irn || "", ack_no: i.data.ack_no || "", ack_date: i.data.ack_date || "", signed_qr: i.data.signed_qr || "" });
    if (!keepForm) setF({ ...BLANK, ...filled(e.data.defaults), ...filled(e.data.details) });
  }, [id]);
  useEffect(() => { load().catch((e) => { toast.error(why(e, "Could not load this invoice")); }); }, [load]);

  const run = async (name, fn, fallback) => {
    setBusy(name);
    try { await fn(); } catch (e) { toast.error(why(e, fallback), { duration: 9000 }); } finally { setBusy(""); }
  };

  const live = st?.mode === "live";
  const details = () => ({ ...f, distance_km: Number(f.distance_km || 0) });
  const odc = f.vehicle_type === "Over Dimensional Cargo";
  const filed = !!st?.eway_filed_via && !!st?.eway_bill_no;
  const checking = st?.state === "checking";

  const save = () => run("save", async () => {
    await api.post(`/invoices/${id}/eway-bill`, {
      eway_bill_no: typed.no, generated_at: typed.on, distance_km: Number(f.distance_km || 0), over_dimensional: odc, details: details(),
    });
    toast.success("Saved"); await load();
  }, "Could not save");

  const check = () => run("check", async () => {
    const r = await api.post(`/invoices/${id}/eway-bill/check`, { details: details() });
    setReview(r.data);
  }, "Could not check it");

  const file = () => run("file", async () => {
    try {
      const r = await api.post(`/invoices/${id}/eway-bill/file`, { details: details(), mode: review.mode, confirm: true });
      toast.success(r.data.mode === "test" ? `Test bill ${r.data.test.eway_bill_no} made. The invoice is unchanged.` : `E-way bill ${r.data.eway_bill_no} made`);
    } finally { setReview(null); await load(true).catch(() => {}); }
  }, "No clear answer came back. Press Look it up before trying again.");

  const lookup = () => run("lookup", async () => {
    const r = await api.post(`/invoices/${id}/eway-bill/lookup`);
    if (r.data.found) toast.success(`Found: e-way bill ${r.data.eway_bill_no}`);
    else toast.success("No e-way bill was made. You can send it again.");
    await load(true);
  }, "Could not look it up");

  const cancelBill = () => run("cancel", async () => {
    const { no, ...body } = cancelling;
    await api.post(`/invoices/${id}/eway-bill/cancel`, body);
    toast.success(`${body.test_run_id ? "Test bill" : "E-way bill"} ${no} cancelled`);
    setCancelling(null); await load(true);
  }, "It wasn't cancelled");

  const saveEinv = () => run("einv", async () => { await api.post(`/invoices/${id}/e-invoice/record`, ei); toast.success("e-Invoice details saved"); await load(true); }, "Could not save");
  const fileEinv = () => {
    if (!window.confirm("Make a real e-invoice for this invoice? It can be cancelled only within 24 hours.")) return;
    run("einv", async () => { const r = await api.post(`/invoices/${id}/e-invoice/file`); toast.success(`e-Invoice generated, IRN ${(r.data?.irn || "").slice(0, 16)}…`); await load(true); }, "e-Invoice filing failed");
  };
  const cancelEinv = () => {
    const remark = window.prompt("Reason for cancelling this IRN?", "Data entry mistake");
    if (remark === null || !window.confirm("Cancel this IRN? This can only be done within 24 hours of making it and can't be undone.")) return;
    run("einv", async () => { await api.post(`/invoices/${id}/e-invoice/cancel`, { reason_code: "2", reason_remark: remark }); toast.success("e-Invoice cancelled"); await load(true); }, "Cancel failed");
  };

  if (!inv || !st) return <p className="text-sm text-slate-500">Loading…</p>;
  const text = (k, props) => <Input value={f[k] || ""} onChange={(e) => set(k, e.target.value)} {...props} />;
  const pick = (k, options) => (
    <select value={f[k]} onChange={(e) => set(k, e.target.value)} className={sel}>{options.map((o) => <option key={o}>{o}</option>)}</select>
  );
  const s = review?.summary;

  return (
    <div data-testid="eway-form-page" className="pb-24 max-w-5xl">
      <div className="flex items-center gap-2 mb-3 flex-wrap">
        <Button variant="ghost" size="icon" className="h-8 w-8" onClick={() => navg("/app/invoices")} aria-label="Back to invoices"><ArrowLeft className="h-4 w-4" /></Button>
        <h1 className="text-xl font-bold font-display">E-Way Bill & e-Invoice</h1>
        <span className="text-sm text-slate-500">Invoice {inv.code} · {inv.customer_name}</span>
      </div>

      <div data-testid="eway-mode" className={`text-sm border rounded-md px-3 py-2.5 mb-4 ${live ? "bg-white border-slate-300 text-slate-800" : "bg-amber-50 border-amber-200 text-amber-900"}`}>
        {live ? <><strong>Live mode.</strong> A bill made here is a real e-way bill.</>
          : <><strong>Test mode.</strong> Bills made here go to Adaequare's test system. They aren't real, and nothing is written on the invoice.</>}
        {!st.configured ? <> The {st.mode} login isn't complete yet: an admin can add it in <Link to="/app/settings?tab=eway" className="underline">Settings, E-way bills</Link>. You can also make the bill on the government portal and type its number below.</> : null}
      </div>

      {checking ? (
        <div data-testid="eway-checking" className="border border-red-200 bg-red-50 rounded-md p-4 mb-4 flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-red-900 max-w-2xl"><strong>An e-way bill was sent, but the answer didn't come back.</strong> It may exist. Look it up before sending it again.</p>
          <Button onClick={lookup} disabled={!!busy} className="rounded-sm bg-red-600 hover:bg-red-700"><Search className="h-4 w-4 mr-1" /> {busy === "lookup" ? "Looking…" : "Look it up"}</Button>
        </div>
      ) : null}

      {st.eway_bill_no ? (
        <div data-testid="eway-current" className="border border-slate-200 rounded-md p-4 mb-4 flex flex-wrap items-start justify-between gap-3">
          <div className="text-sm text-slate-700">
            <p className="text-base font-semibold text-slate-900">E-way bill {st.eway_bill_no}</p>
            <p>{filed ? "Made from the ERP" : "Typed in by hand"}{st.eway_generated_at ? ` on ${fmtDate(st.eway_generated_at)}` : ""}. {st.state === "expired" ? "Its validity has ended, so the invoice is locked." : st.eway_valid_until ? `Valid until ${fmtDate(st.eway_valid_until)}, midnight.` : "No vehicle yet, so the goods can't leave."}</p>
            {st.eway_alert ? <p className="text-slate-500">{st.eway_alert}</p> : null}
          </div>
          {st.can_file && st.state === "active" && live ? <Button variant="outline" disabled={!!busy} className="rounded-sm border-red-300 text-red-700 hover:bg-red-50" onClick={() => setCancelling({ no: st.eway_bill_no, reason_code: "", reason_remark: "" })}>Cancel e-way bill</Button> : null}
        </div>
      ) : null}

      {st.tests?.length ? (
        <div data-testid="eway-tests" className="border border-amber-200 rounded-md p-4 mb-4">
          <h3 className="text-sm font-semibold text-slate-800 mb-1">Test bills for this invoice</h3>
          {st.tests.map((t) => (
            <div key={t.id} className="flex flex-wrap items-center justify-between gap-2 py-2 border-b border-slate-100 last:border-0 text-sm">
              <span>{t.eway_bill_no ? <>Test number <strong>{t.eway_bill_no}</strong>{t.eway_valid_until ? `, valid until ${fmtDate(t.eway_valid_until)}` : ""}</> : (t.message || "No clear answer")}
                <span className="text-slate-500"> · {fmtDate(t.created_at)} · {t.status}</span></span>
              {t.status === "made" && st.can_file ? <Button size="sm" variant="outline" className="rounded-sm" disabled={!!busy} onClick={() => setCancelling({ test_run_id: t.id, no: t.eway_bill_no, reason_code: "", reason_remark: "" })}>Try cancelling</Button> : null}
            </div>
          ))}
        </div>
      ) : null}

      <Section title="Transaction">
        <Fld label="Transaction type" hint={f.transaction_type === "Regular" ? "Goods go to the customer's own address." : null}>{pick("transaction_type", ["Regular", "Bill To - Ship To", "Bill From - Dispatch From", "Combination of 2 & 3"])}</Fld>
      </Section>

      <Section title="Goods leave from">
        <Fld label="Name">{text("dispatch_name")}</Fld>
        <Fld label="City" required>{text("dispatch_place", { placeholder: "Santej" })}</Fld>
        <Fld label="State" required>{text("dispatch_state")}</Fld>
        <Fld label="PIN code" required>{text("dispatch_pin", { inputMode: "numeric", placeholder: "382721" })}</Fld>
        <div className="md:col-span-2"><Fld label="Address" required><Textarea rows={2} value={f.dispatch_address} onChange={(e) => set("dispatch_address", e.target.value)} /></Fld></div>
      </Section>

      <Section title="Goods go to">
        <Fld label="Name">{text("ship_name")}</Fld>
        <Fld label="City" required>{text("ship_place")}</Fld>
        <Fld label="State" required>{text("ship_state")}</Fld>
        <Fld label="PIN code" required>{text("ship_pin", { inputMode: "numeric" })}</Fld>
        <div className="md:col-span-2"><Fld label="Address" required><Textarea rows={2} value={f.ship_address} onChange={(e) => set("ship_address", e.target.value)} /></Fld></div>
      </Section>

      <Section title="Transport">
        <Fld label="Mode">{pick("mode", ["Road", "Rail", "Air", "Ship"])}</Fld>
        <Fld label="Vehicle no" required={f.mode === "Road"} hint={f.mode === "Road" ? "Or give the transporter ID, and the transporter adds the vehicle." : null}>{text("vehicle_no", { placeholder: "GJ01AB1234" })}</Fld>
        <Fld label="Vehicle type">{pick("vehicle_type", ["Regular", "Over Dimensional Cargo"])}</Fld>
        <Fld label="Transporter name">{text("transporter_name")}</Fld>
        <Fld label="Transporter ID">{text("transporter_id", { placeholder: "15 letters and digits" })}</Fld>
        <Fld label="Distance (km)" hint="Leave blank to let the government system work it out.">{text("distance_km", { type: "number", min: 0 })}</Fld>
        <Fld label="Transport document no" required={f.mode !== "Road"}>{text("trans_doc_no")}</Fld>
        <Fld label="Transport document date" required={f.mode !== "Road"}>{text("trans_doc_date", { type: "date" })}</Fld>
      </Section>

      {!filed ? (
        <Section title="Made it on the government portal?">
          <Fld label="E-way bill no"><Input value={typed.no} inputMode="numeric" onChange={(e) => setTyped((p) => ({ ...p, no: e.target.value }))} placeholder="type its number here" /></Fld>
          <Fld label="Made on"><Input type="date" value={typed.on} onChange={(e) => setTyped((p) => ({ ...p, on: e.target.value }))} /></Fld>
          <p className="text-xs text-slate-500 self-end pb-2">Press Save details to keep it on the invoice.</p>
        </Section>
      ) : null}

      {st.history?.length ? <p className="text-xs text-slate-500 mb-4">Cancelled earlier: {st.history.map((h) => `${h.eway_bill_no} (${h.reason.toLowerCase()})`).join(", ")}</p> : null}

      <div className="border border-slate-200 rounded-md p-4 mb-4">
        <div className="flex items-center justify-between mb-3 flex-wrap gap-2">
          <h3 className="text-sm font-semibold text-slate-800">e-Invoice (IRN + signed QR)</h3>
          <div className="flex gap-2">
            <Button size="sm" variant="outline" className="rounded-sm" onClick={saveEinv} disabled={!!busy}>Save e-Invoice details</Button>
            {live && st.configured && st.can_file && inv.irn ? <Button size="sm" variant="outline" onClick={cancelEinv} disabled={!!busy} className="rounded-sm border-red-300 text-red-700 hover:bg-red-50">Cancel IRN</Button> : null}
            {live && st.configured && st.can_file && !inv.irn ? <Button size="sm" onClick={fileEinv} disabled={!!busy} className="rounded-sm bg-red-600 hover:bg-red-700">Generate e-Invoice</Button> : null}
          </div>
        </div>
        <p className="text-[11px] text-slate-500 mb-3">e-Invoicing (IRN) applies once your annual turnover crosses ₹5 crore, or if you've enabled it yourself. {live ? "" : "It can be made from here only in live mode."}</p>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <Fld label="IRN"><Input value={ei.irn} onChange={(e) => setEi((p) => ({ ...p, irn: e.target.value }))} /></Fld>
          <Fld label="Ack no"><Input value={ei.ack_no} onChange={(e) => setEi((p) => ({ ...p, ack_no: e.target.value }))} /></Fld>
          <Fld label="Ack date"><Input value={ei.ack_date} onChange={(e) => setEi((p) => ({ ...p, ack_date: e.target.value }))} /></Fld>
          <div className="md:col-span-3"><Fld label="Signed QR (from IRP)"><Textarea rows={2} value={ei.signed_qr} onChange={(e) => setEi((p) => ({ ...p, signed_qr: e.target.value }))} placeholder="paste the signed QR text; it prints as a QR code on the invoice" /></Fld></div>
        </div>
      </div>

      <div className="fixed bottom-0 right-0 left-0 bg-white border-t border-slate-200 px-3 sm:px-6 py-2.5 sm:py-3 flex flex-wrap items-center justify-end gap-2 sm:gap-3 z-20 erp-safe-bottom erp-savebar shadow-[0_-2px_8px_rgba(15,23,42,0.06)]" style={{ left: "var(--erp-rail-w, 0px)" }}>
        <Button variant="outline" className="rounded-sm" onClick={() => navg("/app/invoices")}>Back</Button>
        <Button onClick={save} disabled={!!busy} variant="outline" className="rounded-sm"><Save className="h-4 w-4 mr-1" /> {busy === "save" ? "Saving…" : "Save details"}</Button>
        {st.can_file && !checking && (!live || !st.eway_bill_no)
          ? <Button onClick={check} disabled={!!busy} data-testid="eway-check" className="rounded-sm bg-red-600 hover:bg-red-700"><FileCheck2 className="h-4 w-4 mr-1" /> {busy === "check" ? "Checking…" : live ? "Check and make e-way bill" : "Check and make test bill"}</Button>
          : null}
      </div>

      <Dialog open={!!review} onOpenChange={(o) => { if (!o && !busy) setReview(null); }}>
        <DialogContent className="max-w-lg max-h-[90vh] overflow-y-auto" data-testid="eway-review">
          <DialogHeader>
            <DialogTitle>{review?.problems?.length ? "Fix these first" : review?.mode === "live" ? "Make this e-way bill?" : "Make this test bill?"}</DialogTitle>
            <DialogDescription>{review?.problems?.length ? "Nothing was sent." : review?.mode === "live" ? "This makes a real e-way bill with the government. It can be cancelled for 24 hours." : "This goes to the test system only. The invoice stays as it is."}</DialogDescription>
          </DialogHeader>
          <Notes items={review?.problems} tone="bad" testid="eway-problems" />
          {s && !review.problems.length ? (
            <div className="text-sm">
              <Fact label="Invoice">{s.invoice}</Fact>
              <Fact label="Customer">{s.customer}<br /><span className="text-slate-500">{s.customer_gstin}</span></Fact>
              <Fact label="From">{s.from}</Fact>
              <Fact label="To">{s.to}</Fact>
              <Fact label="Goods, after discount">{inr(s.taxable)}</Fact>
              <Fact label="GST">{inr(s.tax)}</Fact>
              {s.other ? <Fact label="Freight, round-off and other">{inr(s.other)}</Fact> : null}
              <Fact label="Invoice value"><strong>{inr(s.total)}</strong></Fact>
              <Fact label={s.mode}>{s.transport}</Fact>
              <Fact label="Distance">{s.distance_km ? `${s.distance_km} km${s.days ? `, valid ${s.days} ${s.days === 1 ? "day" : "days"}` : ""}` : "Worked out by the government system"}</Fact>
            </div>
          ) : null}
          <Notes items={review?.warnings} testid="eway-warnings" />
          {review && !review.configured && !review.problems.length ? <p className="text-sm text-slate-600">The {review.mode} login isn't complete, so it can't be sent yet. An admin can add it in Settings, E-way bills.</p> : null}
          <DialogFooter className="gap-2">
            <Button variant="outline" className="rounded-sm" onClick={() => setReview(null)} disabled={!!busy}>{review?.problems?.length ? "Close" : "Not yet"}</Button>
            {review && !review.problems.length && review.configured ? <Button data-testid="eway-confirm" onClick={file} disabled={!!busy} className="rounded-sm bg-red-600 hover:bg-red-700">{busy === "file" ? "Sending…" : review.mode === "live" ? "Make real e-way bill" : "Make test bill"}</Button> : null}
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={!!cancelling} onOpenChange={(o) => { if (!o && !busy) setCancelling(null); }}>
        <DialogContent className="max-w-md" data-testid="eway-cancel">
          <DialogHeader>
            <DialogTitle>Cancel {cancelling?.test_run_id ? "test bill" : "e-way bill"} {cancelling?.no}?</DialogTitle>
            <DialogDescription>{cancelling?.test_run_id ? "Only the test system is told." : "This can't be undone. The government allows it for 24 hours after the bill is made."}</DialogDescription>
          </DialogHeader>
          <Fld label="Reason" required>
            <select className={sel} value={cancelling?.reason_code || ""} onChange={(e) => setCancelling((p) => ({ ...p, reason_code: e.target.value }))}>
              <option value="">Pick a reason</option>
              {Object.entries(st.cancel_reasons).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Fld>
          <Fld label="Remark"><Input maxLength={50} value={cancelling?.reason_remark || ""} onChange={(e) => setCancelling((p) => ({ ...p, reason_remark: e.target.value }))} /></Fld>
          <DialogFooter className="gap-2">
            <Button variant="outline" className="rounded-sm" onClick={() => setCancelling(null)} disabled={!!busy}>Keep it</Button>
            <Button onClick={cancelBill} disabled={!!busy || !cancelling?.reason_code} className="rounded-sm bg-red-600 hover:bg-red-700">{busy === "cancel" ? "Cancelling…" : "Cancel the bill"}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
