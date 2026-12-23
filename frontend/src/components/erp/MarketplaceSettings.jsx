import { useEffect, useState } from "react";
import api from "@/lib/api";
import { toast } from "sonner";
import { Card } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { RefreshCw } from "lucide-react";
import MailboxPicker from "@/components/erp/MailboxPicker";
import UnreadMailboxes from "@/components/erp/UnreadMailboxes";
import LeadWhatsAppCard from "@/components/erp/LeadWhatsAppCard";

// Settings > IndiaMART & TradeIndia. Each marketplace gets a key from its seller panel; the ERP
// then checks for new buyer enquiries on its own and adds them to Sales > Leads, once each.
// Keys go to the server encrypted and never come back: the fields stay blank after saving and
// only the first and last few characters are shown.

const when = (iso) => {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
};

const INTERVALS = [10, 15, 30, 60, 120];

const SOURCES = {
  indiamart: {
    title: "IndiaMART",
    intro: "New buyer enquiries from your IndiaMART Lead Manager come into Sales, Leads on their own.",
    steps: [
      "Sign in at seller.indiamart.com with the account that gets your enquiries.",
      "Open Lead Manager, press the three dots at the top, then Import/Export Leads.",
      "Choose Pull API and press Generate Key. Copy the key and paste it below.",
    ],
    notes: [
      "The Pull API comes with IndiaMART's paid seller plans. If you don't see it, ask your IndiaMART manager to switch it on.",
      "IndiaMART allows one check every 5 minutes. A key that goes unused for 7 days stops working, so keep the automatic check on.",
      "Generating a new key there stops the old one, so paste the new key here straight after.",
    ],
  },
  tradeindia: {
    title: "TradeIndia",
    intro: "New buyer enquiries from your TradeIndia account come into Sales, Leads on their own.",
    steps: [
      "Sign in at tradeindia.com with your seller account and open My Profile.",
      "Go to Inquiries & Contacts, then My Inquiry API.",
      "Copy the User ID, Profile ID and Key shown there into the boxes below.",
    ],
    notes: [
      "The Inquiry API comes with TradeIndia's paid seller plans. If the page isn't there, ask your TradeIndia account manager.",
      "TradeIndia blocks a key for a while if it is checked too often, so the ERP checks at most once every 5 minutes.",
    ],
  },
};

function Field({ label, hint, children }) {
  return (
    <div>
      <Label className="text-sm text-slate-700">{label}</Label>
      <div className="mt-1">{children}</div>
      {hint ? <p className="text-xs text-slate-500 mt-1">{hint}</p> : null}
    </div>
  );
}

function StatusLine({ st }) {
  if (!st?.connected) return null;
  if (st.last_error) {
    return (
      <p className="text-sm text-amber-900 bg-amber-50 border-l-2 border-amber-400 px-3 py-2 mt-3 max-w-2xl" data-testid={`ml-${st.source}-error`}>
        {st.last_error}
      </p>
    );
  }
  const parts = [];
  if (st.last_ok_at) parts.push(`Last checked ${when(st.last_ok_at)}, ${st.last_added ? `${st.last_added} new` : "nothing new"}`);
  else parts.push("Not checked yet");
  if (st.total_added) parts.push(`${st.total_added} enquiries added so far`);
  if (st.enabled && st.next_check_at) parts.push(`next check around ${when(st.next_check_at)}`);
  if (!st.enabled) parts.push("automatic check is off");
  return <p className="text-xs text-slate-500 mt-2">{parts.join(" · ")}.</p>;
}

function SourceCard({ source, st, onChange }) {
  const info = SOURCES[source];
  const isTI = source === "tradeindia";
  const [form, setForm] = useState({ key: "", userid: "", profile_id: "" });
  const [busy, setBusy] = useState("");
  const [editing, setEditing] = useState(false);

  useEffect(() => {
    setForm({ key: "", userid: st?.userid || "", profile_id: st?.profile_id || "" });
  }, [st?.userid, st?.profile_id]);

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const showForm = !st?.connected || editing;

  const announce = (test) => {
    if (!test) return;
    if (test.ok) toast.success(test.added ? `Connected. ${test.added} enquiries added to Leads.` : "Connected. No new enquiries right now.");
    else if (test.skipped === "too_soon") toast.message(test.message);
    else toast.error(test.message || `${info.title} didn't accept these details`);
  };

  const save = async () => {
    const body = isTI ? { key: form.key, userid: form.userid, profile_id: form.profile_id } : { key: form.key };
    if (!isTI && !form.key.trim()) { toast.error("Paste the key first"); return; }
    if (isTI && !st?.connected && (!form.key.trim() || !form.userid.trim() || !form.profile_id.trim())) {
      toast.error("Fill in the User ID, Profile ID and Key"); return;
    }
    setBusy("save");
    try {
      const r = await api.put(`/settings/marketplaces/${source}`, body);
      onChange(source, r.data.status); setForm((f) => ({ ...f, key: "" })); setEditing(false);
      announce(r.data.test);
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not save"); }
    finally { setBusy(""); }
  };

  const patch = async (body, label) => {
    setBusy(label);
    try { const r = await api.put(`/settings/marketplaces/${source}`, body); onChange(source, r.data.status); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not save"); }
    finally { setBusy(""); }
  };

  const checkNow = async () => {
    setBusy("check");
    try {
      const r = await api.post(`/leads/marketplaces/sync?source=${source}`);
      const res = r.data.results?.[0] || {};
      announce(res);
      const s = await api.get("/settings/marketplaces");
      onChange(source, s.data[source]);
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not check"); }
    finally { setBusy(""); }
  };

  const disconnect = async () => {
    if (!window.confirm(`Disconnect ${info.title}? Leads already added stay in Sales, Leads.`)) return;
    setBusy("disconnect");
    try { const r = await api.post(`/settings/marketplaces/${source}/disconnect`); onChange(source, r.data.status); toast.success("Disconnected"); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not disconnect"); }
    finally { setBusy(""); }
  };

  return (
    <Card className="p-6" data-testid={`ml-${source}`}>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-2xl">
          <div className="flex items-center gap-2">
            <h3 className="text-[15px] font-semibold text-slate-900">{info.title}</h3>
            {st?.connected ? (
              <span className="inline-flex items-center gap-1.5 text-xs text-emerald-700">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" /> Connected
              </span>
            ) : (
              <span className="text-xs text-slate-500">Not connected</span>
            )}
          </div>
          <p className="text-sm text-slate-600 mt-1">{info.intro}</p>
          {st?.connected ? (
            <p className="text-xs text-slate-500 mt-2">
              Key {st.key_hint || "saved"}{isTI && st.userid ? `, User ID ${st.userid}` : ""}
              {st.connected_by ? `, added by ${st.connected_by}` : ""}{st.connected_at ? ` on ${when(st.connected_at)}` : ""}.
            </p>
          ) : null}
          <StatusLine st={st} />
        </div>
        {st?.connected ? (
          <div className="flex flex-col items-end gap-3">
            <div className="flex gap-2">
              <Button variant="outline" className="rounded-sm" onClick={checkNow} disabled={!!busy} data-testid={`ml-${source}-check`}>
                <RefreshCw className={`h-4 w-4 mr-1.5 ${busy === "check" ? "animate-spin" : ""}`} /> Check now
              </Button>
              <Button variant="outline" className="rounded-sm" onClick={() => setEditing((v) => !v)} disabled={!!busy}>
                {editing ? "Cancel" : "Change key"}
              </Button>
              <Button variant="outline" className="rounded-sm text-red-700" onClick={disconnect} disabled={!!busy}>Disconnect</Button>
            </div>
            <div className="flex items-center gap-3 text-sm text-slate-700">
              <label className="flex items-center gap-2 cursor-pointer">
                <Switch checked={!!st.enabled} onCheckedChange={(v) => patch({ enabled: v }, "enabled")} disabled={!!busy} data-testid={`ml-${source}-enabled`} />
                Check automatically
              </label>
              <select
                value={st.interval_min}
                onChange={(e) => patch({ interval_min: Number(e.target.value) }, "interval")}
                disabled={!!busy || !st.enabled}
                className="h-8 rounded-sm border border-slate-300 bg-white px-2 text-sm"
                aria-label="How often to check"
              >
                {[...new Set([...INTERVALS, st.interval_min])].sort((a, b) => a - b).map((m) => (
                  <option key={m} value={m}>{m < 60 ? `every ${m} min` : `every ${m / 60} hr`}</option>
                ))}
              </select>
            </div>
          </div>
        ) : null}
      </div>

      {showForm ? (
        <div className="mt-5 border-t border-slate-100 pt-5">
          <div className="grid md:grid-cols-2 gap-6">
            <div>
              <p className="text-sm font-medium text-slate-800">Where to find {isTI ? "these details" : "the key"}</p>
              <ol className="mt-2 space-y-1.5 text-sm text-slate-600 list-decimal pl-5">
                {info.steps.map((s) => <li key={s}>{s}</li>)}
              </ol>
              <ul className="mt-3 space-y-1 text-xs text-slate-500">
                {info.notes.map((n) => <li key={n}>{n}</li>)}
              </ul>
            </div>
            <div className="space-y-4">
              {isTI ? (
                <div className="grid grid-cols-2 gap-4">
                  <Field label="User ID"><Input value={form.userid} onChange={set("userid")} className="rounded-sm" autoComplete="off" data-testid="ml-tradeindia-userid" /></Field>
                  <Field label="Profile ID"><Input value={form.profile_id} onChange={set("profile_id")} className="rounded-sm" autoComplete="off" data-testid="ml-tradeindia-profile" /></Field>
                </div>
              ) : null}
              <Field label={isTI ? "Key" : "Pull API key"} hint={st?.connected ? "Leave blank to keep the saved key." : "Saved encrypted. It isn't shown again."}>
                <Input type="password" value={form.key} onChange={set("key")} placeholder={st?.connected ? "••••••••" : ""} className="rounded-sm" autoComplete="new-password" data-testid={`ml-${source}-key`} />
              </Field>
              <Button onClick={save} disabled={!!busy} className="rounded-sm bg-red-600 hover:bg-red-700" data-testid={`ml-${source}-save`}>
                {busy === "save" ? "Checking…" : st?.connected ? "Save and check" : "Connect and check"}
              </Button>
            </div>
          </div>
        </div>
      ) : null}
    </Card>
  );
}

// Readers that work from mailboxes ticked here (picked from Settings > Email Accounts).
const MAIL_SOURCES = {
  indiamart_email: {
    title: "IndiaMART enquiry emails",
    blurb: "For plans without the Pull API. IndiaMART emails every enquiry and every buy lead you buy; the ERP reads those emails and adds the buyer, phone, product, quantity and city to Sales, Leads. Other IndiaMART mail is ignored, and nothing in the mailbox is changed or marked as read.",
    pick: "Mailboxes that get IndiaMART's enquiry emails",
    start: "Read IndiaMART emails",
    firstAdd: "First add the mailbox that gets IndiaMART's emails",
    added: (n) => `${n} IndiaMART enquiries added to Leads.`,
    none: "Connected. No new IndiaMART emails right now.",
    off: "Stop reading IndiaMART emails from every mailbox? Leads already added stay in Sales, Leads.",
  },
  email_enquiry: {
    title: "Enquiry emails",
    blurb: "Buyers who write straight to your mailbox: an enquiry, an RFQ, a request for a quote or a drawing to make. Each one becomes a lead with the sender, company, phone, what they asked for and the attachment names. Newsletters, alerts, POs, payment mails, tender alerts, replies, job applications, supplier offers and IndiaMART or TradeIndia mail are left out. A mail that asks for something but not clearly comes in as To check, not as a new lead. Nothing in the mailbox is changed or marked as read.",
    pick: "Mailboxes where customers send enquiries",
    start: "Read enquiry emails",
    firstAdd: "First add the mailbox where customers write to you",
    added: (n) => `${n} email ${n === 1 ? "enquiry" : "enquiries"} added to Leads.`,
    none: "Connected. No new enquiry emails in the last 7 days.",
    off: "Stop reading enquiry emails from every mailbox? Leads already added stay in Sales, Leads.",
  },
};

function EmailSourceCard({ source = "indiamart_email", st, onChange }) {
  const t = MAIL_SOURCES[source];
  const [accounts, setAccounts] = useState(null);
  const [busy, setBusy] = useState("");
  const [editing, setEditing] = useState(false);

  useEffect(() => {
    api.get("/email/accounts").then((r) => setAccounts(r.data || [])).catch(() => setAccounts([]));
  }, []);

  const announce = (test) => {
    if (!test) return;
    if (test.ok) toast.success(test.added ? t.added(test.added) : t.none);
    else if (test.skipped === "too_soon") toast.message(test.message);
    else toast.error(test.message || "Couldn't read that mailbox");
  };

  const save = async (ids) => {
    if (!ids.length) { toast.error("Tick a mailbox first"); return; }
    setBusy("save");
    try {
      const r = await api.put(`/settings/marketplaces/${source}`, { account_ids: ids });
      onChange(source, r.data.status); setEditing(false);
      if (r.data.test) announce(r.data.test); else toast.success("Saved");
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not save"); }
    finally { setBusy(""); }
  };

  const patch = async (body) => {
    setBusy("patch");
    try { const r = await api.put(`/settings/marketplaces/${source}`, body); onChange(source, r.data.status); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not save"); }
    finally { setBusy(""); }
  };

  const checkNow = async () => {
    setBusy("check");
    try {
      const r = await api.post(`/leads/marketplaces/sync?source=${source}`);
      announce(r.data.results?.[0] || {});
      const s = await api.get("/settings/marketplaces");
      onChange(source, s.data[source]);
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not check"); }
    finally { setBusy(""); }
  };

  const disconnect = async () => {
    if (!window.confirm(t.off)) return;
    setBusy("disconnect");
    try { const r = await api.post(`/settings/marketplaces/${source}/disconnect`); onChange(source, r.data.status); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not disconnect"); }
    finally { setBusy(""); }
  };

  const showForm = !st?.connected || editing;

  return (
    <Card className="p-6" data-testid={`ml-${source}`}>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-2xl">
          <div className="flex items-center gap-2">
            <h3 className="text-[15px] font-semibold text-slate-900">{t.title}</h3>
            {st?.connected ? (
              <span className="inline-flex items-center gap-1.5 text-xs text-emerald-700">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" /> Reading {(st.mailboxes || []).length > 1 ? `${st.mailboxes.length} mailboxes` : st.account_email}
              </span>
            ) : <span className="text-xs text-slate-500">Off</span>}
          </div>
          {(st?.mailboxes || []).length > 1 ? <p className="text-xs text-slate-500 mt-1">{st.account_email}</p> : null}
          <p className="text-sm text-slate-600 mt-1">{t.blurb}</p>
          <StatusLine st={st} />
        </div>
        {st?.connected ? (
          <div className="flex flex-col items-end gap-3">
            <div className="flex flex-wrap justify-end gap-2">
              <Button variant="outline" className="rounded-sm" onClick={checkNow} disabled={!!busy} data-testid={`ml-${source}-check`}>
                <RefreshCw className={`h-4 w-4 mr-1.5 ${busy === "check" ? "animate-spin" : ""}`} /> Check now
              </Button>
              <Button variant="outline" className="rounded-sm" onClick={() => setEditing((v) => !v)} disabled={!!busy}>
                {editing ? "Cancel" : "Add or remove mailboxes"}
              </Button>
              <Button variant="outline" className="rounded-sm text-red-700" onClick={disconnect} disabled={!!busy}>Turn off</Button>
            </div>
            <label className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
              <Switch checked={!!st.enabled} onCheckedChange={(v) => patch({ enabled: v })} disabled={!!busy} />
              Check automatically, {st.interval_min < 60 ? `every ${st.interval_min} min` : `every ${st.interval_min / 60} hr`}
            </label>
            {source === "email_enquiry" ? (
              <label className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer" title="Off: an enquiry from someone already in Customers stays in your mailbox only">
                <Switch checked={!!st.include_customers} onCheckedChange={(v) => patch({ include_customers: v })} disabled={!!busy}
                  data-testid="ml-email_enquiry-customers" />
                Also add existing customers' enquiries
              </label>
            ) : null}
          </div>
        ) : null}
      </div>

      {source === "email_enquiry" && st?.connected && !editing ? (
        <UnreadMailboxes accounts={accounts} selected={st.account_ids || []} busy={busy}
          onAdd={save} what="enquiries" testid="ml-email_enquiry-unread" />
      ) : null}

      {showForm ? (
        <div className="mt-5 border-t border-slate-100 pt-5">
          {accounts === null ? <p className="text-sm text-slate-500">Loading mailboxes…</p> : accounts.length === 0 ? (
            <div className="text-sm text-slate-600 max-w-2xl">
              <p className="font-medium text-slate-800">{t.firstAdd}</p>
              <ol className="mt-2 space-y-1.5 list-decimal pl-5">
                <li>For Gmail, make an app password: Google Account, Security, 2-Step Verification, App passwords.</li>
                <li>Open the Email Accounts tab here, press Add account and use that app password.</li>
                <li>Come back to this tab and tick the mailbox. You can tick more than one.</li>
              </ol>
            </div>
          ) : (
            <MailboxPicker accounts={accounts} selected={st?.account_ids || []} status={st?.mailboxes || []}
              onSave={save} busy={busy} title={t.pick}
              saveLabel={st?.connected ? "Save mailboxes" : t.start} busyLabel="Reading emails…"
              testid={`ml-${source}-accounts`} />
          )}
        </div>
      ) : null}
    </Card>
  );
}

export default function MarketplaceSettings() {
  const [st, setSt] = useState(null);

  const load = async () => {
    try { const r = await api.get("/settings/marketplaces"); setSt(r.data); }
    catch (e) { setSt({ error: e?.response?.data?.detail || "Could not load the marketplace settings" }); }
  };
  useEffect(() => { load(); }, []);

  const onChange = (source, status) => setSt((s) => ({ ...s, [source]: status }));

  if (!st) return <Card className="p-6 text-sm text-slate-500">Loading…</Card>;
  if (st.error) return <Card className="p-6 text-sm text-red-700">{st.error}</Card>;

  return (
    <div className="space-y-4">
      <SourceCard source="indiamart" st={st.indiamart} onChange={onChange} />
      <EmailSourceCard source="email_enquiry" st={st.email_enquiry} onChange={onChange} />
      <EmailSourceCard source="indiamart_email" st={st.indiamart_email} onChange={onChange} />
      <SourceCard source="tradeindia" st={st.tradeindia} onChange={onChange} />
      <LeadWhatsAppCard />
      <p className="text-xs text-slate-500">
        Each enquiry is added once, with the buyer, company, phone, product, quantity and city.
      </p>
    </div>
  );
}
