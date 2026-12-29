import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import api from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Plus, Trash2, Save, ArrowLeft } from "lucide-react";
import { toast } from "sonner";
import { ChargesEditor } from "@/components/erp/DocumentForm";
import { isInterstate, partyState } from "@/lib/gstState";
import { todayISO } from "@/lib/dates";

const inr = (n) => "₹" + Number(n || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const blankLine = () => ({ item_code: "", description: "", hsn: "", qty: 1, unit: "Nos", rate: 0, discount_pct: 0, discount_amount: 0, gst_rate: 18 });
const Fld = ({ label, children }) => (<div><Label className="text-[11px] uppercase tracking-wider text-slate-500">{label}</Label><div className="mt-1">{children}</div></div>);

export default function PurchaseBillCreate() {
  const navg = useNavigate();
  const today = todayISO();
  const [suppliers, setSuppliers] = useState([]);
  const [items, setItems] = useState([]);
  const [pos, setPos] = useState([]);
  const [saving, setSaving] = useState(false);
  const [f, setF] = useState({
    code: "", date: today, due_date: "", reference: "", po_id: "",
    supplier_id: "", supplier_name: "", supplier_gstin: "", place_of_supply: "", is_interstate: false, reverse_charge: false,
    terms_text: "", round_off: 0, tds: 0, tds_rate: 0, tds_section: "", tcs: 0, tcs_rate: 0, extra_charges: [], notes: "",
  });
  const [lines, setLines] = useState([blankLine()]);
  const [tdsSections, setTdsSections] = useState([]);
  const [company, setCompany] = useState({});
  const set = (k, v) => setF(p => ({ ...p, [k]: v }));

  useEffect(() => {
    (async () => {
      try {
        const [s, it, p] = await Promise.all([api.get("/suppliers"), api.get("/inventory/items"), api.get("/purchase-orders")]);
        setSuppliers(s.data || []); setItems(it.data || []); setPos((p.data || []).filter(po => po.status !== "cancelled"));
      } catch (e) { /* ignore */ }
    })();
    api.get("/settings/company-gst", { silent: true }).then(r => setCompany(r.data || {})).catch(() => {});
    api.get("/masters").then(r => {
      setTdsSections(r.data?.tds_sections || []);
      const t = r.data?.doc_terms?.["Purchase Bill"];
      if (t) setF(p => (p.terms_text ? p : { ...p, terms_text: t }));
    }).catch(() => {});
  }, []);

  const pickSupplier = (id) => {
    const s = suppliers.find(x => x.id === id);
    // Goods we buy are delivered to us, so the place of supply is our state, not the supplier's.
    // It's the supplier's state being another one that makes the tax IGST.
    const inter = isInterstate(company.state, partyState(s));
    setF(p => ({ ...p, supplier_id: id, supplier_name: s?.name || "", supplier_gstin: s?.gstin || "", po_id: "",
      place_of_supply: company.state || p.place_of_supply, is_interstate: inter === null ? p.is_interstate : inter }));
  };

  const supplierPos = useMemo(() => pos.filter(po => po.supplier_id === f.supplier_id), [pos, f.supplier_id]);

  const pickPo = (poId) => {
    set("po_id", poId);
    const po = pos.find(x => x.id === poId);
    if (!po) return;
    // Prefill line items from the linked PO so the bill mirrors what was ordered — user can still edit
    // qty/rate to match what actually arrived/was invoiced (real quantities won't always match the PO).
    setLines((po.lines || []).map(l => ({
      item_code: l.item_code || "", description: l.description || "", hsn: l.hsn || "",
      qty: l.qty || 1, unit: l.unit || "Nos", rate: l.rate || 0,
      discount_pct: l.discount_pct || 0, discount_amount: l.discount_amount || 0, gst_rate: l.gst_rate ?? 18,
    })));
    if (po.reference && !f.reference) set("reference", po.reference);
    if (!f.due_date && po.delivery_date) set("due_date", po.delivery_date);
  };

  const setLine = (i, k, v) => setLines(ls => ls.map((l, idx) => idx === i ? { ...l, [k]: v } : l));
  const pickItem = (i, name) => {
    const it = items.find(x => x.name === name);
    setLines(ls => ls.map((l, idx) => idx === i ? { ...l, description: name, item_code: it?.sku || l.item_code, hsn: it?.hsn || l.hsn, gst_rate: it?.gst_rate ?? l.gst_rate, rate: it?.unit_cost || l.rate } : l));
  };
  const addLine = () => setLines(ls => [...ls, blankLine()]);
  const delLine = (i) => setLines(ls => ls.length > 1 ? ls.filter((_, idx) => idx !== i) : ls);

  const pickTds = (sec) => {
    const s = tdsSections.find(x => `${x.section}|${x.name}` === sec);
    const rate = s ? Number(s.rate) : 0;
    setF(p => ({ ...p, tds_section: sec, tds_rate: rate, tds: Math.round((totals.subtotal * rate / 100) * 100) / 100 }));
  };
  const setTdsRate = (r) => setF(p => ({ ...p, tds_rate: r, tds_section: "", tds: Math.round((totals.subtotal * Number(r || 0) / 100) * 100) / 100 }));
  const setTcsRate = (r) => setF(p => ({ ...p, tcs_rate: r, tcs: Math.round(((totals.subtotal + totals.gst) * Number(r || 0) / 100) * 100) / 100 }));

  const lineAmount = (l) => {
    let amt = Number(l.qty || 0) * Number(l.rate || 0);
    amt -= amt * Number(l.discount_pct || 0) / 100;
    amt -= Number(l.discount_amount || 0);
    return amt < 0 ? 0 : amt;
  };
  const totals = useMemo(() => {
    let subtotal = 0, gst = 0;
    for (const l of lines) { const a = lineAmount(l); subtotal += a; gst += a * Number(l.gst_rate || 0) / 100; }
    // Mirrors the backend's _resolve_charges — pct on the pre-tax subtotal, charge GST into the tax.
    let chargesTotal = 0, chargesGst = 0;
    for (const c of (f.extra_charges || [])) {
      const pct = Number(c.pct || 0);
      const amt = pct ? (subtotal * pct) / 100 : Number(c.amount || 0);
      chargesTotal += amt;
      chargesGst += (amt * Number(c.gst_rate || 0)) / 100;
    }
    gst += chargesGst;
    // Reverse charge: the supplier bills no GST and we pay it to the government ourselves.
    const grand = subtotal + (f.reverse_charge ? 0 : gst) + chargesTotal + Number(f.round_off || 0) - Number(f.tds || 0) + Number(f.tcs || 0);
    return { subtotal, gst, chargesTotal, chargesGst, cgst: f.is_interstate ? 0 : gst / 2, sgst: f.is_interstate ? 0 : gst / 2, igst: f.is_interstate ? gst : 0, grand };
  }, [lines, f.round_off, f.tds, f.tcs, f.extra_charges, f.is_interstate, f.reverse_charge]);

  const save = async () => {
    if (!f.supplier_id) { toast.error("Select a supplier"); return; }
    if (!lines.some(l => (l.description || "").trim())) { toast.error("Add at least one item"); return; }
    setSaving(true);
    try {
      const payload = {
        ...f, round_off: Number(f.round_off || 0), status: "unpaid", po_id: f.po_id || "",
        tds: Number(f.tds || 0), tds_rate: Number(f.tds_rate || 0), tds_section: f.tds_section || "",
        tcs: Number(f.tcs || 0), tcs_rate: Number(f.tcs_rate || 0),
        // pct and gst_rate must survive a save — see the same note in InvoiceCreate.
        extra_charges: (f.extra_charges || [])
          .filter(c => (c.name || "").trim() || Number(c.amount || 0) || Number(c.pct || 0))
          .map(c => ({
            name: c.name || "Charge",
            amount: Number(c.amount || 0),
            pct: Number(c.pct || 0),
            gst_rate: Number(c.gst_rate || 0),
          })),
        lines: lines.filter(l => (l.description || "").trim()).map(l => ({
          description: l.description, item_code: l.item_code, hsn: l.hsn,
          qty: Number(l.qty || 0), unit: l.unit, rate: Number(l.rate || 0),
          discount_pct: Number(l.discount_pct || 0), discount_amount: Number(l.discount_amount || 0),
          gst_rate: Number(l.gst_rate || 0),
        })),
      };
      const r = await api.post("/vendor-bills", payload);
      toast.success(`Purchase Bill ${r.data?.code || ""} saved`);
      navg("/app/purchase-bills");
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not save purchase bill"); }
    setSaving(false);
  };

  return (
    <div data-testid="pb-create-page" className="pb-24">
      <div className="flex items-center gap-2 mb-4">
        <Button variant="ghost" size="icon" className="h-8 w-8" onClick={() => navg("/app/purchase-bills")}><ArrowLeft className="h-4 w-4" /></Button>
        <h1 className="text-xl font-bold font-display">New Purchase Bill</h1>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-4 gap-3 mb-4 bg-slate-50 border border-slate-200 rounded-md p-3">
        <Fld label="Supplier *">
          <select value={f.supplier_id} onChange={e => pickSupplier(e.target.value)} className="w-full h-9 text-sm border border-slate-200 rounded-sm px-2 bg-white">
            <option value="">Select supplier…</option>{suppliers.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </Fld>
        <Fld label="Supplier GSTIN"><Input value={f.supplier_gstin} onChange={e => set("supplier_gstin", e.target.value)} /></Fld>
        <Fld label="Bill No (supplier's)"><Input value={f.code} onChange={e => set("code", e.target.value)} placeholder="bill no / auto" /></Fld>
        <Fld label="Bill Date"><Input type="date" value={f.date} onChange={e => set("date", e.target.value)} /></Fld>

        <Fld label="Link Purchase Order (optional)">
          <select
            value={f.po_id}
            onChange={e => pickPo(e.target.value)}
            disabled={!f.supplier_id}
            className="w-full h-9 text-sm border border-slate-200 rounded-sm px-2 bg-white disabled:bg-slate-100 disabled:text-slate-400"
            data-testid="pb-link-po"
          >
            <option value="">{f.supplier_id ? "None — enter manually" : "Select supplier first"}</option>
            {supplierPos.map(po => <option key={po.id} value={po.id}>{po.code} — {inr(po.total)}</option>)}
          </select>
        </Fld>
        <Fld label="Due Date"><Input type="date" value={f.due_date} onChange={e => set("due_date", e.target.value)} /></Fld>
        <Fld label="Reference / PO No"><Input value={f.reference} onChange={e => set("reference", e.target.value)} /></Fld>
        <Fld label="Place of Supply"><Input value={f.place_of_supply} onChange={e => set("place_of_supply", e.target.value)} placeholder="e.g. Gujarat" /></Fld>
        <Fld label="GST Type">
          <select value={f.is_interstate ? "inter" : "intra"} onChange={e => set("is_interstate", e.target.value === "inter")} className="w-full h-9 text-sm border border-slate-200 rounded-sm px-2 bg-white">
            <option value="intra">Intra-state (CGST+SGST)</option><option value="inter">Inter-state (IGST)</option>
          </select>
        </Fld>
        <Fld label="Reverse Charge">
          <select value={f.reverse_charge ? "yes" : "no"} onChange={e => set("reverse_charge", e.target.value === "yes")} data-testid="pb-reverse-charge" className="w-full h-9 text-sm border border-slate-200 rounded-sm px-2 bg-white">
            <option value="no">No</option><option value="yes">Yes, we pay the GST</option>
          </select>
        </Fld>
      </div>
      {f.po_id && (
        <div className="text-xs text-slate-500 -mt-2 mb-4 px-1">
          Linked to <span className="font-mono-tech">{pos.find(p => p.id === f.po_id)?.code}</span> — this bill will show up in Goods Receipt's GRIR Reconciliation once a delivery is logged against that PO.
        </div>
      )}

      <datalist id="pb-item-names">{items.map(it => <option key={it.id} value={it.name} />)}</datalist>
      <div className="overflow-x-auto border border-slate-200 rounded-md mb-4">
        <table className="w-full text-sm">
          <thead><tr className="bg-slate-100 text-left text-[11px] uppercase tracking-wider text-slate-500">
            <th className="p-2 w-8">#</th><th className="p-2 min-w-[180px]">Item / Description</th><th className="p-2">HSN</th><th className="p-2">Qty</th><th className="p-2">Unit</th><th className="p-2">Price/Unit</th><th className="p-2">Disc %</th><th className="p-2">Disc ₹</th><th className="p-2">GST%</th><th className="p-2 text-right">Amount</th><th className="p-2 w-8"></th>
          </tr></thead>
          <tbody>
            {lines.map((l, i) => (
              <tr key={i} className="border-t border-slate-100">
                <td className="p-2 text-slate-400">{i + 1}</td>
                <td className="p-2"><Input list="pb-item-names" value={l.description} onChange={e => pickItem(i, e.target.value)} className="h-8 min-w-[180px]" placeholder="Item or description" /></td>
                <td className="p-2"><Input value={l.hsn} onChange={e => setLine(i, "hsn", e.target.value)} className="h-8 w-20" /></td>
                <td className="p-2"><Input type="number" value={l.qty} onChange={e => setLine(i, "qty", e.target.value)} className="h-8 w-16" /></td>
                <td className="p-2"><Input value={l.unit} onChange={e => setLine(i, "unit", e.target.value)} className="h-8 w-16" /></td>
                <td className="p-2"><Input type="number" value={l.rate} onChange={e => setLine(i, "rate", e.target.value)} className="h-8 w-24" /></td>
                <td className="p-2"><Input type="number" value={l.discount_pct} onChange={e => setLine(i, "discount_pct", e.target.value)} className="h-8 w-16" /></td>
                <td className="p-2"><Input type="number" value={l.discount_amount} onChange={e => setLine(i, "discount_amount", e.target.value)} className="h-8 w-20" /></td>
                <td className="p-2"><Input type="number" value={l.gst_rate} onChange={e => setLine(i, "gst_rate", e.target.value)} className="h-8 w-16" /></td>
                <td className="p-2 text-right font-mono-tech whitespace-nowrap">{inr(lineAmount(l))}</td>
                <td className="p-2"><button className="text-slate-300 hover:text-red-600" onClick={() => delLine(i)}><Trash2 className="h-4 w-4" /></button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Button variant="outline" size="sm" className="rounded-sm mb-4" onClick={addLine}><Plus className="h-4 w-4 mr-1" /> Add Row</Button>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <Fld label="Notes"><Textarea rows={6} value={f.terms_text} onChange={e => set("terms_text", e.target.value)} /></Fld>
        <div className="border border-slate-200 rounded-md p-4 space-y-2 text-sm h-fit">
          <div className="flex justify-between"><span className="text-slate-500">Subtotal</span><span className="font-mono-tech">{inr(totals.subtotal)}</span></div>
          {f.reverse_charge
            ? <div className="flex justify-between"><span className="text-slate-500">GST, paid by us</span><span className="font-mono-tech text-slate-500">{inr(totals.gst)}</span></div>
            : f.is_interstate
            ? <div className="flex justify-between"><span className="text-slate-500">IGST</span><span className="font-mono-tech">{inr(totals.igst)}</span></div>
            : <><div className="flex justify-between"><span className="text-slate-500">CGST</span><span className="font-mono-tech">{inr(totals.cgst)}</span></div><div className="flex justify-between"><span className="text-slate-500">SGST</span><span className="font-mono-tech">{inr(totals.sgst)}</span></div></>}
          {totals.chargesTotal ? (
            <div className="flex justify-between"><span className="text-slate-500">Freight / P&amp;F</span><span className="font-mono-tech">{inr(totals.chargesTotal)}</span></div>
          ) : null}
          <ChargesEditor
            charges={f.extra_charges || []}
            onChange={v => set("extra_charges", v)}
            subtotal={totals.subtotal}
          />
          <div className="flex justify-between items-center"><span className="text-slate-500">Round Off</span><Input type="number" value={f.round_off} onChange={e => set("round_off", e.target.value)} className="h-8 w-24 text-right" /></div>
          <div className="flex items-center gap-2"><span className="text-slate-500 whitespace-nowrap">TDS</span>
            <select value={f.tds_section} onChange={e => pickTds(e.target.value)} className="h-8 text-xs border border-slate-200 rounded-sm px-1 bg-white flex-1 min-w-0">
              <option value="">% / section</option>{tdsSections.map((s, i) => <option key={i} value={`${s.section}|${s.name}`}>{s.section} · {s.name} ({s.rate}%)</option>)}
            </select>
            <Input type="number" value={f.tds_rate} onChange={e => setTdsRate(e.target.value)} className="h-8 w-14 text-right" placeholder="%" />
            <Input type="number" value={f.tds} onChange={e => set("tds", e.target.value)} className="h-8 w-24 text-right" />
          </div>
          <div className="flex items-center gap-2"><span className="text-slate-500 whitespace-nowrap">TCS %</span>
            <Input type="number" value={f.tcs_rate} onChange={e => setTcsRate(e.target.value)} className="h-8 w-16 text-right" />
            <span className="text-slate-400 text-xs flex-1">amount</span>
            <Input type="number" value={f.tcs} onChange={e => set("tcs", e.target.value)} className="h-8 w-24 text-right" />
          </div>
          <div className="flex justify-between border-t border-slate-200 pt-2 text-base font-bold"><span>Total</span><span className="font-mono-tech text-red-600">{inr(totals.grand)}</span></div>
        </div>
      </div>

      <div className="fixed bottom-0 right-0 left-0 bg-white border-t border-slate-200 px-3 sm:px-6 py-2.5 sm:py-3 flex flex-wrap items-center justify-end gap-2 sm:gap-3 z-20 erp-safe-bottom erp-savebar shadow-[0_-2px_8px_rgba(15,23,42,0.06)]" style={{ left: "var(--erp-rail-w, 0px)" }}>
        <span className="mr-auto text-sm text-slate-500">Total: <strong className="text-slate-900">{inr(totals.grand)}</strong></span>
        <Button variant="outline" className="rounded-sm" onClick={() => navg("/app/purchase-bills")}>Cancel</Button>
        <Button onClick={save} disabled={saving} className="rounded-sm bg-red-600 hover:bg-red-700"><Save className="h-4 w-4 mr-1" /> {saving ? "Saving…" : "Save Purchase Bill"}</Button>
      </div>
    </div>
  );
}
