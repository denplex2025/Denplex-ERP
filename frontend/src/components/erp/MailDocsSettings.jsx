import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import api from "@/lib/api";
import { toast } from "sonner";
import { Card } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { RefreshCw } from "lucide-react";
import MailboxPicker from "@/components/erp/MailboxPicker";
import UnreadMailboxes from "@/components/erp/UnreadMailboxes";

// Settings > POs & Payments from Email. Picks the mailboxes (from Email Accounts) that get customer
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
  const [busy, setBusy] = useState("");
  const [editing, setEditing] = useState(false);

  useEffect(() => {
    Promise.all([api.get("/settings/mail-docs"), api.get("/email/accounts")]).then(([s, a]) => {
      setSt(s.data); setAccounts(a.data || []);
    }).catch((e) => setSt({ error: e?.response?.data?.detail || "Could not load these settings" }));
  }, []);

  const save = async (body, label) => {
    setBusy(label);
    try {
      const r = await api.put("/settings/mail-docs", body);
      setSt(r.data.status);
      if (label === "save" && !r.data.test) { toast.success("Saved"); setEditing(false); }
      if (r.data.test) {
        const t = r.data.test;
        if (t.ok) toast.success(t.found ? `Read. ${t.found} POs and payments listed on Sales, POs & Payments from Email.` : "Read. Nothing new to list from the last 30 days.");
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
    if (!window.confirm("Stop reading POs and payments from every mailbox? What was already found stays on Sales, POs & Payments from Email.")) return;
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
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" /> Reading {(st.mailboxes || []).length > 1 ? `${st.mailboxes.length} mailboxes` : st.account_email}
                </span>
              ) : <span className="text-xs text-slate-500">Off</span>}
            </div>
            <p className="text-sm text-slate-600 mt-1">
              {(st.mailboxes || []).length > 1 ? <span className="block text-xs text-slate-500 mb-1">{st.account_email}</span> : null}
              The ERP reads purchase orders your customers email (the PDF: PO number, date, items, rates and GST),
              links each to its customer, and reads money received (bank credit alerts and customers' payment advices). Each one shows up on{" "}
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
                  {editing ? "Cancel" : "Add or remove mailboxes"}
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

        {st.connected && !editing ? (
          <UnreadMailboxes accounts={accounts} selected={st.account_ids || []} busy={busy}
            onAdd={(ids) => save({ account_ids: ids }, "save")} what="POs and payments" testid="mail-docs-unread" />
        ) : null}

        {showForm ? (
          <div className="mt-5 border-t border-slate-100 pt-5">
            {accounts === null ? <p className="text-sm text-slate-500">Loading mailboxes…</p> : accounts.length === 0 ? (
              <div className="text-sm text-slate-600 max-w-2xl">
                <p className="font-medium text-slate-800">First add the mailbox where POs and bank alerts arrive</p>
                <ol className="mt-2 space-y-1.5 list-decimal pl-5">
                  <li>For Gmail, make an app password: Google Account, Security, 2-Step Verification, App passwords.</li>
                  <li>Open the Email Accounts tab here, press Add account and use that app password.</li>
                  <li>Come back to this tab and tick the mailbox. You can tick more than one.</li>
                </ol>
              </div>
            ) : (
              <div>
                <MailboxPicker accounts={accounts} selected={st.account_ids || []} status={st.mailboxes || []}
                  onSave={(ids) => save({ account_ids: ids }, "save")} busy={busy}
                  title="Mailboxes that get customer POs and bank alerts"
                  saveLabel={st.connected ? "Save mailboxes" : "Start reading"}
                  busyLabel="Reading the last 30 days…" testid="mail-docs-accounts" />
                <p className="text-xs text-slate-500 mt-2">
                  A newly ticked mailbox first lists its last 30 days. Payments found then are never recorded on their own.
                  A PO sent to two of these mailboxes is listed once.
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
            <Toggle label="Read customer purchase orders"
              hint="Each PO is linked to its customer (by GSTIN, then email, then name) and kept with its PDF. No sale order is made. A PO from a buyer not in Customers waits for you to pick or add the customer."
              checked={st.read_pos} disabled={!!busy}
              onChange={(v) => save({ read_pos: v }, "t1")} testid="mail-docs-read-pos" />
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
