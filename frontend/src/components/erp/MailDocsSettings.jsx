import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import api from "@/lib/api";
import { toast } from "sonner";
import { Card } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { RefreshCw } from "lucide-react";

// Settings > POs & Payments from Email. Picks the mailbox (from Email Accounts) that gets customer
// purchase orders, bank credit alerts and payment advices. The ERP reads it on its own, read-only,
// and lists what it finds on Sales > POs & Payments from Email.

const when = (iso) => {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
};

function Toggle({ label, hint, checked, onChange, disabled, testid }) {
  return (
    <label className="flex items-start gap-3 cursor-pointer py-2">
      <Switch checked={!!checked} onCheckedChange={onChange} disabled={disabled} className="mt-0.5" data-testid={testid} />
      <span>
        <span className="block text-sm text-slate-800">{label}</span>
        {hint ? <span className="block text-xs text-slate-500 mt-0.5 max-w-xl">{hint}</span> : null}
      </span>
    </label>
  );
}

export default function MailDocsSettings() {
  const [st, setSt] = useState(null);
  const [accounts, setAccounts] = useState(null);
  const [pick, setPick] = useState("");
  const [busy, setBusy] = useState("");
  const [editing, setEditing] = useState(false);

  useEffect(() => {
    Promise.all([api.get("/settings/mail-docs"), api.get("/email/accounts")]).then(([s, a]) => {
      setSt(s.data); setAccounts(a.data || []);
      const def = (a.data || []).find((x) => x.is_default) || (a.data || [])[0];
      setPick(s.data?.account_id || def?.id || "");
    }).catch((e) => setSt({ error: e?.response?.data?.detail || "Could not load these settings" }));
  }, []);

  const save = async (body, label) => {
    setBusy(label);
    try {
      const r = await api.put("/settings/mail-docs", body);
      setSt(r.data.status);
      if (r.data.test) {
        const t = r.data.test;
        if (t.ok) toast.success(t.found ? `Mailbox read. ${t.found} POs and payments listed on Sales, POs & Payments from Email.` : "Mailbox read. Nothing to list from the last 30 days.");
        else toast.error(t.message || "Couldn't read that mailbox");
        setEditing(false);
      }
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not save"); }
    finally { setBusy(""); }
  };

  const checkNow = async () => {
    setBusy("check");
    try {
      const r = await api.post("/email-docs/check");
      if (r.data.ok && !r.data.skipped) toast.success(r.data.found ? `${r.data.found} new found` : "Nothing new");
      else if (r.data.skipped) toast.message(r.data.message);
      else toast.error(r.data.message || "Couldn't read the mailbox");
      const s = await api.get("/settings/mail-docs"); setSt(s.data);
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not check"); }
    finally { setBusy(""); }
  };

  const disconnect = async () => {
    if (!window.confirm("Stop reading POs and payments from this mailbox? What was already found stays on Sales, POs & Payments from Email.")) return;
    setBusy("off");
    try { const r = await api.post("/settings/mail-docs/disconnect"); setSt(r.data.status); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not turn off"); }
    finally { setBusy(""); }
  };

  if (!st) return <Card className="p-6 text-sm text-slate-500">Loading…</Card>;
  if (st.error) return <Card className="p-6 text-sm text-red-700">{st.error}</Card>;

  const showForm = !st.connected || editing;
  const skip = new Set(st.skip_accounts || []);
  const toggleAccount = (a) => {
    const next = new Set(skip);
    if (next.has(a)) next.delete(a); else next.add(a);
    save({ skip_accounts: [...next] }, "acct");
  };

  return (
    <div className="space-y-4">
      <Card className="p-6" data-testid="mail-docs-settings">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="max-w-2xl">
            <div className="flex items-center gap-2">
              <h3 className="text-[15px] font-semibold text-slate-900">Customer POs and payments from email</h3>
              {st.connected ? (
                <span className="inline-flex items-center gap-1.5 text-xs text-emerald-700">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" /> Reading {st.account_email}
                </span>
              ) : <span className="text-xs text-slate-500">Off</span>}
            </div>
            <p className="text-sm text-slate-600 mt-1">
              The ERP reads purchase orders your customers email (the PDF: PO number, date, items, rates and GST) and
              money received (bank credit alerts and customers' payment advices). Each one shows up on{" "}
              <Link to="/app/email-docs" className="underline text-slate-800">Sales, POs & Payments from Email</Link>. Nothing in the mailbox
              is changed or marked as read.
            </p>
            {st.connected ? (
              st.last_error ? (
                <p className="text-sm text-amber-900 bg-amber-50 border-l-2 border-amber-400 px-3 py-2 mt-3">{st.last_error}</p>
              ) : (
                <p className="text-xs text-slate-500 mt-2">
                  {st.last_ok_at ? `Last read ${when(st.last_ok_at)}, ${st.last_found ? `${st.last_found} new` : "nothing new"}` : "Not read yet"}
                  {st.enabled && st.next_check_at ? ` · next read around ${when(st.next_check_at)}` : ""}
                  {!st.enabled ? " · automatic reading is off" : ""}.
                </p>
              )
            ) : null}
          </div>
          {st.connected ? (
            <div className="flex flex-col items-end gap-3">
              <div className="flex gap-2">
                <Button variant="outline" className="rounded-sm" onClick={checkNow} disabled={!!busy} data-testid="mail-docs-check">
                  <RefreshCw className={`h-4 w-4 mr-1.5 ${busy === "check" ? "animate-spin" : ""}`} /> Read now
                </Button>
                <Button variant="outline" className="rounded-sm" onClick={() => setEditing((v) => !v)} disabled={!!busy}>
                  {editing ? "Cancel" : "Change mailbox"}
                </Button>
                <Button variant="outline" className="rounded-sm text-red-700" onClick={disconnect} disabled={!!busy}>Turn off</Button>
              </div>
              <label className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
                <Switch checked={!!st.enabled} onCheckedChange={(v) => save({ enabled: v }, "enabled")} disabled={!!busy} />
                Read automatically, every {st.interval_min} min
              </label>
            </div>
          ) : null}
        </div>

        {showForm ? (
          <div className="mt-5 border-t border-slate-100 pt-5">
            {accounts === null ? <p className="text-sm text-slate-500">Loading mailboxes…</p> : accounts.length === 0 ? (
              <div className="text-sm text-slate-600 max-w-2xl">
                <p className="font-medium text-slate-800">First add the mailbox where POs and bank alerts arrive</p>
                <ol className="mt-2 space-y-1.5 list-decimal pl-5">
                  <li>For Gmail, make an app password: Google Account, Security, 2-Step Verification, App passwords.</li>
                  <li>Open the Email Accounts tab here, press Add account and use that app password.</li>
                  <li>Come back to this tab and pick the mailbox.</li>
                </ol>
              </div>
            ) : (
              <div className="flex flex-wrap items-end gap-3">
                <div>
                  <Label className="text-sm text-slate-700">Mailbox that gets POs and bank alerts</Label>
                  <select value={pick} onChange={(e) => setPick(e.target.value)}
                    className="mt-1 h-9 min-w-[16rem] rounded-sm border border-slate-300 bg-white px-2 text-sm" data-testid="mail-docs-account">
                    {accounts.map((a) => <option key={a.id} value={a.id}>{a.email}</option>)}
                  </select>
                </div>
                <Button onClick={() => save({ account_id: pick }, "save")} disabled={!!busy || !pick}
                  className="rounded-sm bg-red-600 hover:bg-red-700" data-testid="mail-docs-save">
                  {busy === "save" ? "Reading the last 30 days…" : "Start reading"}
                </Button>
                <p className="text-xs text-slate-500 w-full">
                  The first read lists the last 30 days for you to look over and changes nothing else. From then on,
                  new mail is handled as set below.
                </p>
              </div>
            )}
          </div>
        ) : null}
      </Card>

      {st.connected ? (
        <Card className="p-6">
          <h3 className="text-[15px] font-semibold text-slate-900">What to do with what it finds</h3>
          <div className="mt-2 divide-y divide-slate-100">
            <Toggle label="Read customer purchase orders" checked={st.read_pos} disabled={!!busy}
              onChange={(v) => save({ read_pos: v }, "t1")} testid="mail-docs-read-pos" />
            <Toggle label="Make a draft sale order for each new PO"
              hint="Only when the PO's PDF could be read, the customer is already in Customers (matched by GSTIN) and the PO number isn't on a sale order or invoice yet. A draft changes nothing in stock or accounts; you confirm it."
              checked={st.auto_sale_orders} disabled={!!busy || !st.read_pos}
              onChange={(v) => save({ auto_sale_orders: v }, "t2")} testid="mail-docs-auto-so" />
            <Toggle label="Read payments received" checked={st.read_payments} disabled={!!busy}
              onChange={(v) => save({ read_payments: v }, "t3")} testid="mail-docs-read-pay" />
            <Toggle label="Record payments in Payment-In on their own"
              hint="Off is safer while Vyapar or the bank statement screen also records payments: each payment waits on that page for one click instead, with the customer and invoice already picked. When on, only payments where the customer is certain are recorded."
              checked={st.auto_record_payments} disabled={!!busy || !st.read_payments}
              onChange={(v) => save({ auto_record_payments: v }, "t4")} testid="mail-docs-auto-pay" />
          </div>
          {(st.accounts_seen || []).length ? (
            <div className="mt-4 border-t border-slate-100 pt-4">
              <p className="text-sm text-slate-800">Bank accounts in these alerts</p>
              <p className="text-xs text-slate-500 mt-0.5">Untick an account whose credits aren't business receipts, such as a personal account.</p>
              <div className="flex flex-wrap gap-4 mt-2">
                {st.accounts_seen.map((a) => (
                  <label key={a} className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
                    <input type="checkbox" checked={!skip.has(a)} onChange={() => toggleAccount(a)} disabled={!!busy} />
                    Account ending {a}
                  </label>
                ))}
              </div>
            </div>
          ) : null}
        </Card>
      ) : null}
    </div>
  );
}
