import { useEffect, useState } from "react";
import api from "@/lib/api";
import { toast } from "sonner";
import { Card } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Copy, Send } from "lucide-react";

// Settings > IndiaMART & TradeIndia > WhatsApp welcome. Each new marketplace lead can get one
// WhatsApp from the business number, sent through an AiSensy API campaign. The wording is a
// Meta-approved template in AiSensy; the ERP only fills in the buyer's name, product and
// marketplace. Off until switched on, and only leads that arrive after that get a message.

const when = (iso) => {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
};

const SOURCE_NAMES = { indiamart: "IndiaMART API", indiamart_email: "IndiaMART emails", tradeindia: "TradeIndia" };
const LIMITS = [10, 20, 30, 50, 100];

function Field({ label, hint, children }) {
  return (
    <div>
      <Label className="text-sm text-slate-700">{label}</Label>
      <div className="mt-1">{children}</div>
      {hint ? <p className="text-xs text-slate-500 mt-1">{hint}</p> : null}
    </div>
  );
}

function fill(body, sample) {
  return body.replace(/\{\{(\d)\}\}/g, (_, n) => sample[Number(n) - 1] || `{{${n}}}`);
}

export default function LeadWhatsAppCard() {
  const [st, setSt] = useState(null);
  const [form, setForm] = useState({ api_key: "", campaign_name: "" });
  const [editing, setEditing] = useState(false);
  const [testTo, setTestTo] = useState("");
  const [busy, setBusy] = useState("");

  useEffect(() => {
    api.get("/settings/lead-whatsapp")
      .then((r) => { setSt(r.data); setForm({ api_key: "", campaign_name: r.data.campaign_name || "" }); })
      .catch((e) => setSt({ error: e?.response?.data?.detail || "Could not load the WhatsApp welcome settings" }));
  }, []);

  if (!st) return <Card className="p-6 text-sm text-slate-500">Loading…</Card>;
  if (st.error) return <Card className="p-6 text-sm text-red-700">{st.error}</Card>;

  const put = async (body, label, ok) => {
    setBusy(label);
    try {
      const r = await api.put("/settings/lead-whatsapp", body);
      setSt(r.data); if (ok) toast.success(ok); return true;
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not save"); return false; }
    finally { setBusy(""); }
  };

  const save = async () => {
    if (!st.connected && !form.api_key.trim()) { toast.error("Paste the AiSensy API key first"); return; }
    if (!form.campaign_name.trim()) { toast.error("Type the API campaign's name"); return; }
    const ok = await put({ api_key: form.api_key, campaign_name: form.campaign_name }, "save", "Saved. Send yourself a test next.");
    if (ok) { setForm((f) => ({ ...f, api_key: "" })); setEditing(false); }
  };

  const toggle = (v) => {
    if (v && !window.confirm(
      "Turn on the WhatsApp welcome? Every new IndiaMART or TradeIndia lead that comes in from now on gets the message from your business number, and AiSensy charges for each one."
    )) return;
    put({ enabled: v }, "enabled", v ? "On. New leads will get the welcome." : "Off. No more welcome messages.");
  };

  const toggleSource = (s) => {
    const next = st.sources.includes(s) ? st.sources.filter((x) => x !== s) : [...st.sources, s];
    put({ sources: next }, "sources");
  };

  const sendTest = async () => {
    if (!testTo.trim()) { toast.error("Type your own mobile number"); return; }
    setBusy("test");
    try {
      const r = await api.post("/settings/lead-whatsapp/test", { phone: testTo });
      setSt(r.data.status); toast.success(`Sent to ${r.data.to}. Check WhatsApp on that phone.`);
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not send the test"); }
    finally { setBusy(""); }
  };

  const disconnect = async () => {
    if (!window.confirm("Remove the AiSensy key? The welcome stops, and leads keep their history.")) return;
    setBusy("disconnect");
    try { const r = await api.post("/settings/lead-whatsapp/disconnect"); setSt(r.data); setForm({ api_key: "", campaign_name: "" }); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not remove"); }
    finally { setBusy(""); }
  };

  const copy = (text) => { navigator.clipboard?.writeText(text); toast.success("Copied"); };

  const t = st.template;
  const showForm = !st.connected || editing;
  const parts = [];
  if (st.enabled) parts.push(`On since ${when(st.enabled_at)}`);
  parts.push(`${st.sent_today} sent today of ${st.daily_limit} allowed`);
  if (st.total_sent) parts.push(`${st.total_sent} sent so far`);
  if (st.last_sent_at) parts.push(`last at ${when(st.last_sent_at)}`);

  return (
    <Card className="p-6" data-testid="lead-whatsapp">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-2xl">
          <div className="flex items-center gap-2">
            <h3 className="text-[15px] font-semibold text-slate-900">WhatsApp welcome to new leads</h3>
            {st.enabled ? (
              <span className="inline-flex items-center gap-1.5 text-xs text-emerald-700">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" /> On
              </span>
            ) : st.connected ? <span className="text-xs text-slate-500">Set up, switched off</span>
              : <span className="text-xs text-slate-500">Not set up</span>}
          </div>
          <p className="text-sm text-slate-600 mt-1">
            Each new IndiaMART or TradeIndia buyer gets one WhatsApp from your business number through AiSensy, a few
            minutes after the enquiry reaches Leads. Their replies land in AiSensy's Live Chat.
          </p>
          {st.connected ? (
            <p className="text-xs text-slate-500 mt-2">
              AiSensy key {st.key_hint || "saved"}, campaign "{st.campaign_name}"
              {st.connected_by ? `, added by ${st.connected_by}` : ""}{st.connected_at ? ` on ${when(st.connected_at)}` : ""}.
            </p>
          ) : null}
          {st.connected ? <p className="text-xs text-slate-500 mt-1">{parts.join(" · ")}.</p> : null}
          {st.last_error ? (
            <p className="text-sm text-amber-900 bg-amber-50 border-l-2 border-amber-400 px-3 py-2 mt-3" data-testid="lead-whatsapp-error">
              {st.last_error}
            </p>
          ) : null}
        </div>
        {st.connected ? (
          <div className="flex flex-col items-end gap-3">
            <div className="flex gap-2">
              <Button variant="outline" className="rounded-sm" onClick={() => setEditing((v) => !v)} disabled={!!busy}>
                {editing ? "Cancel" : "Change key or campaign"}
              </Button>
              <Button variant="outline" className="rounded-sm text-red-700" onClick={disconnect} disabled={!!busy}>Remove</Button>
            </div>
            <label className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
              <Switch checked={!!st.enabled} onCheckedChange={toggle} disabled={!!busy} data-testid="lead-whatsapp-enabled" />
              Send automatically
            </label>
          </div>
        ) : null}
      </div>

      {st.connected ? (
        <div className="mt-5 border-t border-slate-100 pt-5 grid md:grid-cols-2 gap-6">
          <div className="space-y-3">
            <p className="text-sm font-medium text-slate-800">Who gets it</p>
            <div className="flex flex-wrap gap-4 text-sm text-slate-700">
              {Object.entries(SOURCE_NAMES).map(([k, label]) => (
                <label key={k} className="flex items-center gap-2 cursor-pointer">
                  <input type="checkbox" checked={st.sources.includes(k)} onChange={() => toggleSource(k)} disabled={!!busy} />
                  {label}
                </label>
              ))}
            </div>
            <label className="flex items-center gap-2 text-sm text-slate-700">
              At most
              <select
                value={st.daily_limit}
                onChange={(e) => put({ daily_limit: Number(e.target.value) }, "limit")}
                disabled={!!busy}
                className="h-8 rounded-sm border border-slate-300 bg-white px-2 text-sm"
              >
                {[...new Set([...LIMITS, st.daily_limit])].sort((a, b) => a - b).map((n) => <option key={n} value={n}>{n}</option>)}
              </select>
              messages a day
            </label>
            <ul className="text-xs text-slate-500 space-y-1">
              <li>Only enquiries that arrive after you switch it on, and at most 2 days old.</li>
              <li>One message per number in 30 days, so a buyer who asks twice gets it once.</li>
              <li>Landlines and numbers outside India are skipped.</li>
            </ul>
          </div>
          <div className="space-y-3">
            <p className="text-sm font-medium text-slate-800">Send yourself a test</p>
            <p className="text-xs text-slate-500">Sends the message once to the number you type, even while the switch is off. AiSensy charges for it like any message.</p>
            <div className="flex gap-2">
              <Input value={testTo} onChange={(e) => setTestTo(e.target.value)} placeholder="Your mobile, e.g. 98765 43210" className="rounded-sm max-w-[16rem]" data-testid="lead-whatsapp-test-phone" />
              <Button variant="outline" className="rounded-sm" onClick={sendTest} disabled={!!busy} data-testid="lead-whatsapp-test">
                <Send className="h-4 w-4 mr-1.5" /> {busy === "test" ? "Sending…" : "Send test"}
              </Button>
            </div>
          </div>
        </div>
      ) : null}

      {showForm ? (
        <div className="mt-5 border-t border-slate-100 pt-5 grid md:grid-cols-2 gap-6">
          <div>
            <p className="text-sm font-medium text-slate-800">Set it up in AiSensy first</p>
            <ol className="mt-2 space-y-1.5 text-sm text-slate-600 list-decimal pl-5">
              <li>In AiSensy, open Manage, then Template Messages, and press New Template Message.</li>
              <li>Name it <span className="font-mono">{t.name}</span>, category Utility, language English, and paste the message and footer below. Use the sample values for Meta's review.</li>
              <li>Once Meta approves it, open Campaigns, press Launch, choose API campaign, and build it on that template. Set it Live.</li>
              <li>Copy the API key from Manage, API Key (or the Developer page) and paste it here with the campaign's name.</li>
            </ol>
            <p className="text-xs text-amber-900 bg-amber-50 border-l-2 border-amber-400 px-3 py-2 mt-3">
              AiSensy keeps the API key on some plans only. If the API Key page says you need a higher plan, the ERP
              can't send from your current plan. Stop there; nothing here costs anything until the key works.
            </p>
            <div className="mt-4 rounded-sm border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-slate-500">Message</span>
                <button type="button" className="text-xs text-slate-500 hover:text-slate-800 inline-flex items-center gap-1" onClick={() => copy(t.body)}>
                  <Copy className="h-3 w-3" /> Copy
                </button>
              </div>
              <p className="whitespace-pre-line mt-1">{t.body}</p>
              <div className="flex items-center justify-between mt-3">
                <span className="text-xs font-medium text-slate-500">Footer</span>
                <button type="button" className="text-xs text-slate-500 hover:text-slate-800 inline-flex items-center gap-1" onClick={() => copy(t.footer)}>
                  <Copy className="h-3 w-3" /> Copy
                </button>
              </div>
              <p className="mt-1">{t.footer}</p>
              <p className="text-xs text-slate-500 mt-3">Samples: {t.sample.map((v, i) => `{{${i + 1}}} ${v}`).join(", ")}</p>
            </div>
            <p className="text-xs text-slate-500 mt-3">A buyer sees: {fill(t.body, t.sample).split("\n")[0]}</p>
          </div>
          <div className="space-y-4">
            <Field label="AiSensy API key" hint={st.connected ? "Leave blank to keep the saved key." : "Saved encrypted. It isn't shown again."}>
              <Input type="password" value={form.api_key} onChange={(e) => setForm((f) => ({ ...f, api_key: e.target.value }))}
                placeholder={st.connected ? "••••••••" : ""} className="rounded-sm" autoComplete="new-password" data-testid="lead-whatsapp-key" />
            </Field>
            <Field label="API campaign name" hint="Exactly as AiSensy shows it, and the campaign must be Live.">
              <Input value={form.campaign_name} onChange={(e) => setForm((f) => ({ ...f, campaign_name: e.target.value }))}
                className="rounded-sm" autoComplete="off" data-testid="lead-whatsapp-campaign" />
            </Field>
            <Button onClick={save} disabled={!!busy} className="rounded-sm bg-red-600 hover:bg-red-700" data-testid="lead-whatsapp-save">
              {busy === "save" ? "Saving…" : "Save"}
            </Button>
            <p className="text-xs text-slate-500">Saving sends nothing. The automatic send stays off until you switch it on.</p>
          </div>
        </div>
      ) : null}
    </Card>
  );
}
