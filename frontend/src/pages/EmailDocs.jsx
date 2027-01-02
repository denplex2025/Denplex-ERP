import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import api from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { toast } from "sonner";
import { PageHeader, Card, Th, Td, Empty, fmtDate, inr } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "@/components/ui/dialog";
import { RefreshCw, FileText } from "lucide-react";
import UnreadMailboxes from "@/components/erp/UnreadMailboxes";

// Sales > POs & Payments from Email: customer POs and payments the ERP found in the mailbox set in
// Settings > POs & Payments from Email. Each PO is linked to its customer and kept with its PDF
// (no sale order is made); a payment becomes a Payment-In against the invoices it pays. Rows that
// need a person sit under "Needs you".

const ago = (iso) => {
  if (!iso) return "";
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (Number.isNaN(mins)) return "";
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const h = Math.round(mins / 60);
  return h < 24 ? `${h} hr ago` : fmtDate(iso);
};

const openPdf = async (row) => {
  try {
    const r = await api.get(`/email-docs/${row.id}/pdf`, { responseType: "blob" });
    const u = URL.createObjectURL(r.data);
    window.open(u, "_blank", "noopener");
    setTimeout(() => URL.revokeObjectURL(u), 60000);
  } catch { toast.error("Couldn't open the PDF"); }
};

function Done({ row }) {
  const s = row.status;
  if (s === "recorded") {
    return (
      <span className="text-emerald-700 text-sm">
        Recorded as <Link to="/app/payments-in" className="underline">{row.payment_in_code}</Link>
        {row.done_by === "automatic" ? <span className="text-slate-400"> (on its own)</span> : null}
      </span>
    );
  }
  if (s === "already_in_erp") {
    return <span className="text-slate-500 text-sm">Already in the ERP as Payment-In {row.payment_in_code}</span>;
  }
  if (s === "ignored") return <span className="text-slate-400 text-sm">Ignored</span>;
  return null;
}

function PoRow({ row, customers, onDone }) {
  const po = row.po || {};
  const [cust, setCust] = useState("");
  const [changing, setChanging] = useState(false);
  const [busy, setBusy] = useState(false);
  const lines = po.lines || [];
  const link = async (createCustomer) => {
    setBusy(true);
    try {
      const r = await api.post(`/email-docs/${row.id}/link`, createCustomer ? { create_customer: true } : { customer_id: cust });
      toast.success(`PO ${po.po_number || ""} linked to ${r.data.customer_name}`);
      setChanging(false); setCust(""); onDone();
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not link the PO"); }
    finally { setBusy(false); }
  };
  const ignore = async (undo) => {
    try { await api.post(`/email-docs/${row.id}/ignore${undo ? "?undo=true" : ""}`); onDone(); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not change it"); }
  };
  const linked = row.status === "linked";
  const ignored = row.status === "ignored";
  const picker = (
    <div className="flex flex-wrap items-center gap-2">
      <select value={cust} onChange={(e) => setCust(e.target.value)} className="h-8 max-w-[12rem] rounded-sm border border-slate-300 bg-white px-1 text-xs" data-testid="ed-po-customer">
        <option value="">Pick a customer…</option>
        {customers.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
      </select>
      {cust ? <Button size="sm" variant="outline" className="rounded-sm" disabled={busy} onClick={() => link(false)}>Link</Button> : null}
    </div>
  );
  return (
    <tr className="align-top">
      <Td className="whitespace-nowrap">{fmtDate(row.received_at)}</Td>
      <Td>
        {linked ? (
          <div className="text-slate-900 min-w-[10rem]">{row.customer_name}</div>
        ) : (
          <div className="min-w-[10rem]">
            <div className="text-slate-900">{po.buyer_name || row.from_name || row.from_email}</div>
            {!ignored ? <div className="text-xs text-amber-700">Not linked to a customer{po.buyer_gstin ? ` · GSTIN ${po.buyer_gstin}` : ""}</div> : null}
          </div>
        )}
        <div className="text-xs text-slate-500 truncate max-w-[16rem]" title={row.subject}>{row.subject}</div>
      </Td>
      <Td className="whitespace-nowrap">
        {po.po_number ? <div className="text-slate-900">{po.po_number}</div> : <div className="text-slate-400">—</div>}
        {po.po_date ? <div className="text-xs text-slate-500">{fmtDate(po.po_date)}</div> : null}
        {row.revision_of ? <div className="text-xs text-slate-500">Revised PO</div> : null}
        {row.on_invoice_code ? <div className="text-xs text-slate-500">On invoice {row.on_invoice_code}</div>
          : row.on_sale_order_code ? <div className="text-xs text-slate-500">On sale order {row.on_sale_order_code}</div> : null}
      </Td>
      <Td>
        {lines.length ? (
          <div className="max-w-[18rem]">
            <div className="text-slate-800 line-clamp-2">{lines.map((l) => l.description).join(", ")}</div>
            <div className="text-xs text-slate-500">{lines.length} {lines.length === 1 ? "item" : "items"}</div>
          </div>
        ) : (
          <span className="text-xs text-slate-500">{row.file_id ? "Items couldn't be read from the PDF" : "No PDF with this mail"}</span>
        )}
      </Td>
      <Td className="whitespace-nowrap text-right">{po.total ? inr(po.total) : "—"}</Td>
      <Td className="min-w-[14rem]">
        <div className="flex flex-col gap-2">
          {ignored ? <span className="text-slate-400 text-sm">Ignored</span> : linked ? (
            changing ? picker : (
              <span className="text-xs text-slate-500">
                Linked{row.match_reason ? ` by ${row.match_reason}` : ""}.{" "}
                <button className="underline text-slate-600" onClick={() => setChanging(true)}>Change</button>
              </span>
            )
          ) : (
            <>
              {po.buyer_name ? (
                <Button size="sm" className="rounded-sm bg-red-600 hover:bg-red-700 w-fit" disabled={busy} onClick={() => link(true)} data-testid="ed-add-customer">
                  Add {po.buyer_name} as a customer
                </Button>
              ) : null}
              {picker}
            </>
          )}
          <div className="flex gap-3 text-xs">
            {row.file_id ? <button className="text-slate-600 underline" onClick={() => openPdf(row)}>Open PO</button> : null}
            {ignored ? <button className="text-slate-500 underline" onClick={() => ignore(true)}>Bring back</button>
              : <button className="text-slate-500 underline" onClick={() => ignore(false)}>Not a PO</button>}
          </div>
        </div>
      </Td>
    </tr>
  );
}

function RecordDialog({ row, customers, onClose, onDone }) {
  const p = row?.payment || {};
  const [cust, setCust] = useState(row?.customer_id || "");
  const [opts, setOpts] = useState(null);
  const [alloc, setAlloc] = useState({});
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!row) return;
    setOpts(null);
    api.get(`/email-docs/${row.id}/payment-options`, { params: { customer_id: cust || undefined } }).then((r) => {
      setOpts(r.data);
      const a = {};
      (r.data.allocations || []).forEach((x) => { a[x.document_id] = String(x.amount); });
      setAlloc(a);
    }).catch(() => setOpts({ open_invoices: [] }));
  }, [row, cust]);

  if (!row) return null;
  const total = Object.values(alloc).reduce((s, v) => s + (Number(v) || 0), 0);
  const over = total > (p.amount || 0) + 0.01;
  const save = async () => {
    setBusy(true);
    try {
      const allocations = (opts?.open_invoices || []).filter((i) => Number(alloc[i.id]) > 0).map((i) => ({
        document_id: i.id, document_code: i.code, document_type: "invoice", amount: Number(alloc[i.id]), tds_amount: 0,
      }));
      const r = await api.post(`/email-docs/${row.id}/record-payment`, { customer_id: cust, allocations });
      toast.success(r.data.status === "recorded" ? `Recorded as ${r.data.payment_in_code}` : `Already in the ERP as ${r.data.payment_in_code}`);
      onDone(); onClose();
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not record it"); }
    finally { setBusy(false); }
  };
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-xl rounded-sm">
        <DialogHeader><DialogTitle>Record {inr(p.amount)} received</DialogTitle></DialogHeader>
        <div className="space-y-4 text-sm">
          <p className="text-slate-600">
            {p.payer || "Payer not named"}{p.date ? `, ${fmtDate(p.date)}` : ""}{p.ref ? `, reference ${p.ref}` : ""}
            {p.invoice_refs?.length ? `. Their advice says it pays ${p.invoice_refs.join(", ")}.` : "."}
          </p>
          <div>
            <label className="text-xs uppercase tracking-wider text-slate-500">Customer</label>
            <select value={cust} onChange={(e) => setCust(e.target.value)} className="mt-1 h-9 w-full rounded-sm border border-slate-300 bg-white px-2 text-sm" data-testid="ed-pay-customer">
              <option value="">Pick the customer who paid…</option>
              {(row.candidates || []).length ? (
                <optgroup label="Names that fit">
                  {row.candidates.map((c) => <option key={`c-${c.id}`} value={c.id}>{c.name}</option>)}
                </optgroup>
              ) : null}
              <optgroup label="All customers">
                {customers.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </optgroup>
            </select>
          </div>
          {cust ? (
            <div>
              <div className="text-xs uppercase tracking-wider text-slate-500">Invoices it pays</div>
              {opts === null ? <p className="text-slate-500 mt-2">Loading…</p> : !(opts.open_invoices || []).length ? (
                <p className="text-slate-500 mt-2">No unpaid invoices for this customer. It will be saved as an advance you can apply later.</p>
              ) : (
                <div className="mt-2 max-h-60 overflow-auto border border-slate-200 rounded-sm">
                  <table className="w-full">
                    <thead><tr><Th>Invoice</Th><Th>Date</Th><Th className="text-right">Unpaid</Th><Th className="text-right">Apply</Th></tr></thead>
                    <tbody>
                      {opts.open_invoices.map((i) => (
                        <tr key={i.id}>
                          <Td>{i.code}</Td><Td>{fmtDate(i.date)}</Td><Td className="text-right">{inr(i.outstanding)}</Td>
                          <Td className="text-right">
                            <Input value={alloc[i.id] || ""} onChange={(e) => setAlloc((a) => ({ ...a, [i.id]: e.target.value }))}
                              className="h-8 w-28 ml-auto text-right rounded-sm" inputMode="decimal" />
                          </Td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {over ? <p className="text-red-700 text-xs mt-1">The invoices add up to more than {inr(p.amount)}.</p> :
                total > 0 ? <p className="text-xs text-slate-500 mt-1">{inr(total)} applied, {inr((p.amount || 0) - total)} left as advance.</p> : null}
            </div>
          ) : null}
        </div>
        <DialogFooter>
          <Button variant="outline" className="rounded-sm" onClick={onClose}>Cancel</Button>
          <Button className="rounded-sm bg-red-600 hover:bg-red-700" onClick={save} disabled={busy || !cust || over} data-testid="ed-pay-save">
            {busy ? "Saving…" : "Record in Payment-In"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function PayRow({ row, onRecord, onDone }) {
  const p = row.payment || {};
  const ignore = async (undo) => {
    try { await api.post(`/email-docs/${row.id}/ignore${undo ? "?undo=true" : ""}`); onDone(); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not change it"); }
  };
  const open = row.status === "needs_review";
  return (
    <tr className="align-top">
      <Td className="whitespace-nowrap">{fmtDate(p.date || row.received_at)}</Td>
      <Td>
        <div className="text-slate-900 min-w-[10rem]">{row.customer_name || p.payer || p.advice_payer || "—"}</div>
        {row.customer_name && p.payer && p.payer !== row.customer_name ? <div className="text-xs text-slate-500">Bank shows {p.payer}</div> : null}
        {row.match_reason ? <div className="text-xs text-slate-400">Matched by {row.match_reason}</div> : null}
      </Td>
      <Td className="whitespace-nowrap text-right text-slate-900">{inr(p.amount)}</Td>
      <Td className="whitespace-nowrap">
        <div>{p.mode || "Bank"}{p.account_last4 ? ` into …${p.account_last4}` : ""}</div>
        {p.ref ? <div className="text-xs text-slate-500">{p.ref}</div> : null}
      </Td>
      <Td>
        {(row.allocations || []).length ? row.allocations.map((a) => a.document_code).join(", ")
          : (p.invoice_refs || []).length ? <span className="text-slate-500">{p.invoice_refs.join(", ")}</span> : <span className="text-slate-400">—</span>}
      </Td>
      <Td className="min-w-[13rem]">
        {open ? (
          <div className="flex flex-col gap-2">
            <Button size="sm" className="rounded-sm bg-red-600 hover:bg-red-700 w-fit" onClick={() => onRecord(row)} data-testid="ed-record">
              {row.customer_id ? "Record payment" : "Pick customer and record"}
            </Button>
            <div className="flex gap-3 text-xs">
              {row.file_id ? <button className="text-slate-600 underline" onClick={() => openPdf(row)}>Open advice</button> : null}
              <button className="text-slate-500 underline" onClick={() => ignore(false)}>Not a customer payment</button>
            </div>
          </div>
        ) : (
          <div className="flex flex-col gap-1">
            <Done row={row} />
            {row.status === "ignored" ? <button className="text-xs text-slate-500 underline w-fit" onClick={() => ignore(true)}>Bring back</button> : null}
          </div>
        )}
      </Td>
    </tr>
  );
}

// Admins only (the settings routes are admin-only): mailboxes in Email Accounts that aren't read
// for POs and payments yet, with one button to add them. Others simply see nothing here.
function UnreadNote({ onAdded }) {
  const [cfg, setCfg] = useState(null);
  const [accounts, setAccounts] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    Promise.all([api.get("/settings/mail-docs", { silent: true }), api.get("/email/accounts", { silent: true })])
      .then(([s, a]) => { setCfg(s.data); setAccounts(a.data || []); }).catch(() => {});
  }, []);
  if (!cfg || !cfg.connected || !accounts) return null;
  const add = async (ids) => {
    setBusy(true);
    try {
      const r = await api.put("/settings/mail-docs", { account_ids: ids });
      setCfg(r.data.status);
      const t = r.data.test;
      if (t && !t.ok) toast.error(t.message || "Couldn't read that mailbox");
      else toast.success(t?.found ? `${t.found} POs and payments found in the new mailboxes` : "Added. Nothing new in their last 30 days.");
      onAdded && onAdded();
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not add"); }
    finally { setBusy(false); }
  };
  return <div className="mb-3 -mt-1"><UnreadMailboxes accounts={accounts} selected={cfg.account_ids || []} onAdd={add} busy={busy} what="POs and payments" testid="ed-unread" /></div>;
}

// Reads mail from before the mailboxes were connected, for POs only. It runs in the background on
// the server, so leaving the page doesn't stop it.
function OlderMail({ state, onChange }) {
  const fyStart = () => { const d = new Date(); return `${d.getMonth() < 3 ? d.getFullYear() - 1 : d.getFullYear()}-04-01`; };
  const [since, setSince] = useState(fyStart);
  const [busy, setBusy] = useState(false);
  const running = !!state?.running;
  useEffect(() => {
    if (!running) return undefined;
    const t = setInterval(onChange, 8000);
    return () => clearInterval(t);
  }, [running]); // eslint-disable-line react-hooks/exhaustive-deps
  const start = async () => {
    setBusy(true);
    try { await api.post("/email-docs/backfill", { since }); setTimeout(onChange, 1500); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not start"); }
    finally { setBusy(false); }
  };
  return (
    <div className="mb-3 flex flex-wrap items-center gap-2 text-sm text-slate-600" data-testid="ed-older">
      <span>Read older mail for POs from</span>
      <Input type="date" value={since} onChange={(e) => setSince(e.target.value)} className="rounded-sm h-8 w-36 text-xs" aria-label="Read from" data-testid="ed-older-since" />
      <Button size="sm" variant="outline" className="rounded-sm h-8" disabled={busy || running || !since} onClick={start} data-testid="ed-older-start">{running ? "Reading…" : "Read"}</Button>
      {state ? (
        <span className="text-xs text-slate-500" data-testid="ed-older-state">
          {running ? `${state.read} of ${state.total} mails read, ${state.added} POs added so far.`
            : `Last read from ${fmtDate(state.since)}: ${state.added} ${state.added === 1 ? "PO" : "POs"} added from ${state.read} mails.`}
          {state.error ? <span className="text-red-700"> {state.error}</span> : null}
        </span>
      ) : null}
    </div>
  );
}

export default function EmailDocs() {
  const { user } = useAuth();
  const [kind, setKind] = useState("customer_po");
  const [show, setShow] = useState("all");
  const [custFilter, setCustFilter] = useState("");
  const [data, setData] = useState(null);
  const [customers, setCustomers] = useState([]);
  const [busy, setBusy] = useState(false);
  const [recording, setRecording] = useState(null);

  const load = () => api.get("/email-docs", { params: { kind, status: show, customer_id: custFilter || undefined } }).then((r) => setData(r.data))
    .catch((e) => setData({ error: e?.response?.data?.detail || "Could not load" }));
  useEffect(() => { load(); }, [kind, show, custFilter]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { api.get("/customers").then((r) => setCustomers((r.data || []).slice().sort((a, b) => (a.name || "").localeCompare(b.name || "")))).catch(() => {}); }, []);

  const readNow = async () => {
    setBusy(true);
    try {
      const r = await api.post("/email-docs/check");
      if (r.data.skipped === "not_connected") toast.message("Pick the mailbox in Settings first");
      else if (r.data.skipped) toast.message(r.data.message);
      else if (!r.data.ok) toast.error(r.data.message || "Couldn't read the mailbox");
      else {
        const bits = [];
        if (r.data.linked) bits.push(`${r.data.linked} ${r.data.linked === 1 ? "PO" : "POs"} linked to customers`);
        if (r.data.payments) bits.push(`${r.data.payments} payments recorded`);
        toast.success(r.data.found ? `${r.data.found} new found${bits.length ? `, ${bits.join(", ")}` : ""}` : "Nothing new");
      }
      load();
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not read"); }
    finally { setBusy(false); }
  };

  const st = data?.status;
  const rows = data?.rows || [];
  const openN = data?.open || {};
  const tab = (k, label) => (
    <button onClick={() => setKind(k)}
      className={`px-3 py-1.5 text-sm rounded-sm ${kind === k ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-100"}`}>
      {label}{openN[k] ? <span className={`ml-1.5 text-xs ${kind === k ? "text-slate-300" : "text-red-600"}`}>{openN[k]}</span> : null}
    </button>
  );
  const custList = useMemo(() => customers.map((c) => ({ id: c.id, name: c.name })), [customers]);

  return (
    <div data-testid="email-docs-page">
      <PageHeader overline="Sales" title="POs & Payments from Email"
        subtitle="Customer POs and payments found in your mailbox. Each PO is linked to its customer with its PDF; a payment becomes a Payment-In against its invoices."
        actions={<Button variant="outline" className="rounded-sm border-slate-300" onClick={readNow} disabled={busy} data-testid="ed-read-now">
          <RefreshCw className={`h-4 w-4 mr-1 ${busy ? "animate-spin" : ""}`} /> Read mailbox now
        </Button>} />
      {st && !st.connected ? (
        <Card className="p-5 mb-4 text-sm text-slate-700">
          No mailbox is being read yet. <Link to="/app/settings?tab=mail-docs" className="underline">Pick it in Settings, POs & Payments from Email</Link>.
        </Card>
      ) : st ? (
        <p className="text-xs text-slate-500 mb-3">
          Reading {st.account_email}{st.last_error ? <span className="text-amber-700"> · {st.last_error}</span> : st.last_ok_at ? `, last read ${ago(st.last_ok_at)}` : ""}.
          {" POs from known customers are linked on their own."}
          {st.auto_record_payments ? " Certain payments are recorded on their own." : " Payments wait here for one click."}
        </p>
      ) : null}
      {st?.connected ? <UnreadNote onAdded={load} /> : null}
      {st?.connected && kind === "customer_po" && ["admin", "manager"].includes(user?.role) ? <OlderMail state={data.backfill} onChange={load} /> : null}
      <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
        <div className="flex gap-1">{tab("customer_po", "Purchase orders")}{tab("payment", "Payments received")}</div>
        <div className="flex gap-2">
          <select value={custFilter} onChange={(e) => setCustFilter(e.target.value)} className="h-8 max-w-[14rem] rounded-sm border border-slate-300 bg-white px-2 text-sm" data-testid="ed-filter-customer">
            <option value="">All customers</option>
            {custList.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
          <select value={show} onChange={(e) => setShow(e.target.value)} className="h-8 rounded-sm border border-slate-300 bg-white px-2 text-sm">
            <option value="open">Needs you</option>
            <option value="all">All</option>
          </select>
        </div>
      </div>
      <Card className="overflow-x-auto">
        {data === null ? <Empty label="Loading…" /> : data.error ? <Empty label={data.error} /> : !rows.length ? (
          <Empty label={show === "open" ? "Nothing waiting for you here." : "Nothing found yet."} />
        ) : kind === "customer_po" ? (
          <table className="erp-pin w-full">
            <thead><tr><Th>Received</Th><Th>Customer</Th><Th>PO</Th><Th>Items</Th><Th className="text-right">PO total</Th><Th></Th></tr></thead>
            <tbody>{rows.map((r) => <PoRow key={r.id} row={r} customers={custList} onDone={load} />)}</tbody>
          </table>
        ) : (
          <table className="erp-stack w-full">
            <thead><tr><Th>Date</Th><Th>From</Th><Th className="text-right">Amount</Th><Th>How</Th><Th>Invoices</Th><Th></Th></tr></thead>
            <tbody>{rows.map((r) => <PayRow key={r.id} row={r} onRecord={setRecording} onDone={load} />)}</tbody>
          </table>
        )}
      </Card>
      <p className="text-xs text-slate-500 mt-3 flex items-center gap-1.5">
        <FileText className="h-3.5 w-3.5" /> The PO's own PDF stays with each row. Money you sent and transfers between your own accounts are left out.
      </p>
      {recording ? <RecordDialog row={recording} customers={custList} onClose={() => setRecording(null)} onDone={load} /> : null}
    </div>
  );
}
