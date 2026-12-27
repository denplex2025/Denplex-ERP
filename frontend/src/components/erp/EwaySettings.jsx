import { useEffect, useState } from "react";
import api from "@/lib/api";
import { toast } from "sonner";
import { Card } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

// Settings > E-way bills. Which system the ERP talks to (test or live), and the Adaequare login for
// each. Secrets are typed here and never come back: the server says only whether one is saved.

const BLANK = { client_id: "", client_secret: "", username: "", password: "", gstin: "", buyer_gstin: "" };
const TITLE = { test: "Test login", live: "Live login" };
const why = (e, fallback) => (typeof e?.response?.data?.detail === "string" ? e.response.data.detail : fallback);

function Field({ label, hint, ...props }) {
  return (
    <label className="block">
      <span className="block text-sm text-slate-800">{label}</span>
      <Input className="mt-1 rounded-sm" autoComplete="off" {...props} />
      {hint ? <span className="block text-xs text-slate-500 mt-1">{hint}</span> : null}
    </label>
  );
}

function Login({ mode, st, busy, act }) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState(BLANK);
  const set = (k) => (e) => setF((p) => ({ ...p, [k]: e.target.value }));
  const saved = st.source === "settings";
  const keep = saved ? "Saved. Leave blank to keep it." : "";
  const save = async () => { if (await act(`save-${mode}`, () => api.put("/settings/eway", { [mode]: f }), "Saved")) { setOpen(false); setF(BLANK); } };
  const forget = () => window.confirm(`Remove the ${mode} login saved here?`) && act(`forget-${mode}`, () => api.put("/settings/eway", { forget: mode }), "Removed");
  return (
    <Card className="p-6" data-testid={`eway-login-${mode}`}>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="max-w-xl">
          <div className="flex items-center gap-2">
            <h3 className="text-[15px] font-semibold text-slate-900">{TITLE[mode]}</h3>
            <span className={`text-xs ${st.ready ? "text-emerald-700" : "text-slate-500"}`}>{st.ready ? "Complete" : "Not complete"}</span>
          </div>
          <p className="text-sm text-slate-600 mt-1">
            {mode === "test" ? "Ask Adaequare support for a test app ID and secret, a test API user and a test GSTIN."
              : "The app ID and secret come from Adaequare. The API user is made on the e-way bill portal: Registration, For GSP, Adaequare Info Private Limited."}
          </p>
          <p className="text-sm text-slate-600 mt-2">
            {st.source === "railway" ? "Now using the login kept in Railway." : saved ? "Now using the login saved here." : "No login yet."}
            {st.gstin ? ` GSTIN ${st.gstin}.` : ""}{st.source && st.missing.length ? ` Still missing: ${st.missing.join(", ")}.` : ""}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {st.ready ? <Button variant="outline" className="rounded-sm" disabled={!!busy} onClick={() => act(`check-${mode}`, () => api.post(`/settings/eway/${mode}/check-login`))}>{busy === `check-${mode}` ? "Checking…" : "Check login"}</Button> : null}
          <Button variant="outline" className="rounded-sm" disabled={!!busy} onClick={() => setOpen((v) => !v)}>{open ? "Close" : saved ? "Change" : "Add login here"}</Button>
          {saved ? <Button variant="outline" className="rounded-sm text-red-700" disabled={!!busy} onClick={forget}>Remove</Button> : null}
        </div>
      </div>
      {open ? (
        <div className="mt-5 border-t border-slate-100 pt-5">
          <div className="grid sm:grid-cols-2 gap-4 max-w-3xl">
            <Field label="App ID (gspappid)" value={f.client_id} onChange={set("client_id")} hint={keep} />
            <Field label="App secret (gspappsecret)" type="password" autoComplete="new-password" value={f.client_secret} onChange={set("client_secret")} hint={keep} />
            <Field label="API user name" value={f.username} onChange={set("username")} placeholder={st.username} />
            <Field label="API password" type="password" autoComplete="new-password" value={f.password} onChange={set("password")} hint={keep} />
            <Field label={mode === "test" ? "Test GSTIN" : "GSTIN"} value={f.gstin} onChange={set("gstin")} placeholder={st.gstin} />
            {mode === "test" ? <Field label="Test customer's GSTIN" value={f.buyer_gstin} onChange={set("buyer_gstin")} placeholder={st.buyer_gstin} hint="Every test bill is made out to this number." /> : null}
          </div>
          <Button className="mt-4 rounded-sm bg-red-600 hover:bg-red-700" disabled={!!busy} onClick={save}>{busy === `save-${mode}` ? "Saving…" : "Save login"}</Button>
        </div>
      ) : null}
    </Card>
  );
}

export default function EwaySettings() {
  const [st, setSt] = useState(null);
  const [busy, setBusy] = useState("");
  useEffect(() => { api.get("/settings/eway").then((r) => setSt(r.data)).catch((e) => setSt({ error: why(e, "Could not load these settings") })); }, []);

  const act = async (name, call, done) => {
    setBusy(name);
    try {
      const r = await call();
      if (r.data?.mode) setSt(r.data);
      if (r.data?.ok === false) { toast.error(r.data.message, { duration: 9000 }); return false; }
      toast.success(done || r.data?.message || "Done");
      return true;
    } catch (e) { toast.error(why(e, "That didn't work"), { duration: 9000 }); return false; } finally { setBusy(""); }
  };
  const choose = (mode) => {
    if (mode === st.mode) return;
    if (mode === "live" && !window.confirm("Switch to live? Every e-way bill made after this is a real one with the government.")) return;
    act("mode", () => api.put("/settings/eway", { mode }), mode === "live" ? "Live mode is on" : "Test mode is on");
  };

  if (!st || st.error) return <Card className="p-6 text-sm text-slate-500">{st?.error ? <span className="text-red-700">{st.error}</span> : "Loading…"}</Card>;
  return (
    <div className="space-y-4" data-testid="eway-settings">
      <Card className="p-6">
        <h3 className="text-[15px] font-semibold text-slate-900">E-way bills through Adaequare</h3>
        <p className="text-sm text-slate-600 mt-1 max-w-2xl">Start in test mode. Try a plain invoice, one with a discount and freight, and a cancel. Switch to live once those work.</p>
        <div className="mt-4 grid sm:grid-cols-2 gap-3 max-w-2xl" role="radiogroup" aria-label="Mode">
          {[["test", "Test", "Bills go to the test system. Nothing is real, and invoices stay as they are."],
            ["live", "Live", "Every bill is a real e-way bill with the government."]].map(([m, title, desc]) => (
            <button key={m} type="button" role="radio" aria-checked={st.mode === m} disabled={!!busy || (m === "live" && !st.live.ready)} onClick={() => choose(m)} data-testid={`eway-mode-${m}`}
              className={`text-left rounded-sm border p-3 disabled:opacity-60 ${st.mode === m ? "border-red-600 ring-1 ring-red-600" : "border-slate-300 hover:border-slate-400"}`}>
              <span className="block text-sm font-semibold text-slate-900">{title}{st.mode === m ? " (on)" : ""}</span>
              <span className="block text-xs text-slate-600 mt-1">{desc}</span>
              {m === "live" && !st.live.ready ? <span className="block text-xs text-slate-500 mt-1">Add the live login first.</span> : null}
            </button>
          ))}
        </div>
      </Card>
      <Login mode="test" st={st.test} busy={busy} act={act} />
      <Login mode="live" st={st.live} busy={busy} act={act} />
    </div>
  );
}
