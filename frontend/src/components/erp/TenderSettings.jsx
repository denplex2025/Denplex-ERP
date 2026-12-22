import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import api from "@/lib/api";
import { toast } from "sonner";
import { Card } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import MailboxPicker from "@/components/erp/MailboxPicker";

// Settings > Tenders. Two parts: the mailbox that gets the Tender247 and TenderApproach alerts
// (read-only, like POs & Payments from Email), and what Denplex can bid for. The second part is
// what only Neel knows (turnover, MSE registration, limits), so nothing there is guessed: a field
// left empty is simply not checked.

const num = (v) => (v === "" || v === null || v === undefined ? null : Number(v));
const list = (s) => (s || "").split(",").map((x) => x.trim()).filter(Boolean);

function Field({ label, hint, children }) {
  return (
    <label className="block">
      <span className="block text-sm text-slate-800">{label}</span>
      {children}
      {hint ? <span className="block text-xs text-slate-500 mt-1">{hint}</span> : null}
    </label>
  );
}

function YesNo({ value, onChange }) {
  const v = value === true ? "yes" : value === false ? "no" : "";
  return (
    <select value={v} onChange={(e) => onChange(e.target.value === "yes" ? true : e.target.value === "no" ? false : null)}
      className="mt-1 h-9 w-full rounded-sm border border-slate-300 bg-white px-2 text-sm">
      <option value="">Not set</option>
      <option value="yes">Yes</option>
      <option value="no">No</option>
    </select>
  );
}

export default function TenderSettings() {
  const [st, setSt] = useState(null);
  const [accounts, setAccounts] = useState(null);
  const [busy, setBusy] = useState("");
  const [editing, setEditing] = useState(false);
  const [p, setP] = useState(null);

  useEffect(() => {
    Promise.all([api.get("/settings/tenders"), api.get("/email/accounts")]).then(([s, a]) => {
      setSt(s.data); setAccounts(a.data || []);
      const pr = s.data.profile || {};
      setP({ ...pr, preferred_states: (pr.preferred_states || []).join(", "),
             fit_words: (pr.fit_words || []).join(", "), skip_words: (pr.skip_words || []).join(", ") });
    }).catch((e) => setSt({ error: e?.response?.data?.detail || "Could not load these settings" }));
  }, []);

  const save = async (body, label) => {
    setBusy(label);
    try {
      const r = await api.put("/settings/tenders", body);
      setSt(r.data.status);
      if (r.data.test) {
        const t = r.data.test;
        if (t.ok) toast.success(t.found ? `Read. ${t.found} tenders listed on Sales, Tenders.` : "Read. No tender alerts in the last 30 days.");
        else toast.error(t.message || "Couldn't read that mailbox");
        setEditing(false);
      } else if (label !== "enabled") toast.success("Saved");
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not save"); }
    finally { setBusy(""); }
  };

  const saveProfile = () => save({
    profile: {
      turnover_lakh: num(p.turnover_lakh), turnover_pct: num(p.turnover_pct), max_value_lakh: num(p.max_value_lakh),
      min_value_lakh: num(p.min_value_lakh), max_emd_lakh: num(p.max_emd_lakh), msme: p.msme, gem_seller: p.gem_seller,
      ireps_vendor: p.ireps_vendor, home_state: p.home_state || "", preferred_states: list(p.preferred_states),
      min_days_left: num(p.min_days_left), fit_words: list(p.fit_words), skip_words: list(p.skip_words),
    },
  }, "profile");

  const disconnect = async () => {
    if (!window.confirm("Stop reading tender alerts? Tenders already listed stay on Sales, Tenders.")) return;
    setBusy("off");
    try { const r = await api.post("/settings/tenders/disconnect"); setSt(r.data.status); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not turn off"); }
    finally { setBusy(""); }
  };

  if (!st || !p) return <Card className="p-6 text-sm text-slate-500">{st?.error ? <span className="text-red-700">{st.error}</span> : "Loading…"}</Card>;
  const set = (k) => (e) => setP((x) => ({ ...x, [k]: e?.target ? e.target.value : e }));
  const showForm = !st.connected || editing;

  return (
    <div className="space-y-4" data-testid="tender-settings">
      <Card className="p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="max-w-2xl">
            <div className="flex items-center gap-2">
              <h3 className="text-[15px] font-semibold text-slate-900">Tender alerts from email</h3>
              {st.connected ? (
                <span className="inline-flex items-center gap-1.5 text-xs text-emerald-700">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" /> Reading {st.account_email}
                </span>
              ) : <span className="text-xs text-slate-500">Off</span>}
            </div>
            <p className="text-sm text-slate-600 mt-1">
              Tender247 and TenderApproach email their tender alerts to denplexengineering@gmail.com. The ERP reads those mails,
              lists each tender on <Link to="/app/tenders" className="underline text-slate-800">Sales, Tenders</Link> and
              sorts them by how well they suit Denplex. Your logins to those sites aren't needed, and nothing in the mailbox is changed.
            </p>
            {st.connected && st.last_error ? (
              <p className="text-sm text-amber-900 bg-amber-50 border-l-2 border-amber-400 px-3 py-2 mt-3">{st.last_error}</p>
            ) : null}
          </div>
          {st.connected ? (
            <div className="flex flex-col items-end gap-3">
              <div className="flex gap-2">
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
              <p className="text-sm text-slate-600 max-w-2xl">
                First add denplexengineering@gmail.com on the <Link to="/app/settings?tab=email" className="underline">Email Accounts</Link> tab
                with a Gmail app password, then tick it here.
              </p>
            ) : (
              <MailboxPicker accounts={accounts} selected={st.account_ids || []} status={st.mailboxes || []}
                onSave={(ids) => save({ account_ids: ids }, "save")} busy={busy}
                title="Mailbox that gets the tender alerts" saveLabel={st.connected ? "Save mailbox" : "Start reading"}
                busyLabel="Reading the last 30 days…" testid="tender-accounts" />
            )}
          </div>
        ) : null}
      </Card>

      <Card className="p-6">
        <h3 className="text-[15px] font-semibold text-slate-900">What Denplex can bid for</h3>
        <p className="text-sm text-slate-600 mt-1 max-w-2xl">
          The first screen already knows the work Denplex does (machining, jigs and fixtures, gauges, fabrication, laser cutting,
          3D printed parts) and leaves out maintenance contracts, machine purchases and tool or spares supply. These details
          sharpen it. Leave a field empty and it isn't checked.
        </p>
        <div className="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <Field label="Average yearly turnover, last 3 years (₹ lakh)" hint="Tenders often ask for turnover of a share of their value.">
            <Input type="number" min="0" step="0.1" className="mt-1 rounded-sm" value={p.turnover_lakh ?? ""} onChange={set("turnover_lakh")} />
          </Field>
          <Field label="Turnover asked, as % of tender value" hint="30% is common in government tenders. Change it if your buyers ask differently.">
            <Input type="number" min="1" max="100" className="mt-1 rounded-sm" value={p.turnover_pct ?? 30} onChange={set("turnover_pct")} />
          </Field>
          <Field label="Udyam (MSE) registered">
            <YesNo value={p.msme} onChange={set("msme")} />
          </Field>
          <Field label="Smallest job worth bidding (₹ lakh)">
            <Input type="number" min="0" step="0.1" className="mt-1 rounded-sm" value={p.min_value_lakh ?? ""} onChange={set("min_value_lakh")} />
          </Field>
          <Field label="Biggest job to take on (₹ lakh)">
            <Input type="number" min="0" step="0.1" className="mt-1 rounded-sm" value={p.max_value_lakh ?? ""} onChange={set("max_value_lakh")} />
          </Field>
          <Field label="Most EMD you'll deposit (₹ lakh)" hint="Checked on imported sheets that give the EMD. The alert mails don't.">
            <Input type="number" min="0" step="0.1" className="mt-1 rounded-sm" value={p.max_emd_lakh ?? ""} onChange={set("max_emd_lakh")} />
          </Field>
          <Field label="Registered seller on GeM">
            <YesNo value={p.gem_seller} onChange={set("gem_seller")} />
          </Field>
          <Field label="Registered vendor on IREPS (Railways)">
            <YesNo value={p.ireps_vendor} onChange={set("ireps_vendor")} />
          </Field>
          <Field label="Days needed to prepare a bid" hint="Tenders closing sooner move to Maybe.">
            <Input type="number" min="0" max="30" className="mt-1 rounded-sm" value={p.min_days_left ?? 3} onChange={set("min_days_left")} />
          </Field>
          <Field label="Home state">
            <Input className="mt-1 rounded-sm" value={p.home_state || ""} onChange={set("home_state")} />
          </Field>
          <Field label="Only these states (comma separated)" hint="Empty means all of India.">
            <Input className="mt-1 rounded-sm" value={p.preferred_states} onChange={set("preferred_states")} placeholder="Gujarat, Maharashtra, Rajasthan" />
          </Field>
          <div />
          <Field label="Extra words that mean it's our work" hint="For example: welding fixture, press tool">
            <Input className="mt-1 rounded-sm" value={p.fit_words} onChange={set("fit_words")} />
          </Field>
          <Field label="Words that mean it isn't" hint="For example: civil, cable laying">
            <Input className="mt-1 rounded-sm" value={p.skip_words} onChange={set("skip_words")} />
          </Field>
        </div>
        <Button onClick={saveProfile} disabled={!!busy} className="mt-5 rounded-sm bg-red-600 hover:bg-red-700" data-testid="tender-profile-save">
          {busy === "profile" ? "Saving…" : "Save"}
        </Button>
      </Card>
    </div>
  );
}
