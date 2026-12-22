import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import api from "@/lib/api";
import { toast } from "sonner";
import { Card } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

// Settings > People data: the two keys behind Sales > People directory. Coresignal sends the
// profiles; Apollo sends work emails and mobiles. Keys are write-only: the ERP keeps them
// encrypted and shows only the last four characters.

const PROVIDERS = [
  {
    key: "coresignal",
    name: "Coresignal",
    what: "Finds people by job, experience and city, and sends their profile: name, headline, current role and company, place and past jobs. No email or phone.",
    where: "In Coresignal's dashboard, open API keys and copy the key.",
    cost: "Each search counts as one search; each profile added uses one profile credit at your plan's rate.",
  },
  {
    key: "apollo",
    name: "Apollo.io",
    what: "Looks up a person's work email, and their mobile number when you ask for it.",
    where: "In Apollo, open Settings, Integrations, API, create a key with access to People Enrichment, and copy it.",
    cost: "1 Apollo credit per email found, 8 more per mobile found, nothing when it finds nothing.",
  },
];

function ProviderCard({ p, st, onSaved }) {
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const s = st?.[p.key] || {};
  const save = async (body) => {
    setBusy(true);
    try { const r = await api.put("/settings/people", body); onSaved(r.data); setKey(""); toast.success(body.remove ? "Key removed" : "Key saved"); }
    catch (e) { toast.error(e?.response?.data?.detail || "Couldn't save"); }
    finally { setBusy(false); }
  };
  return (
    <Card className="p-6">
      <div className="flex items-center gap-2">
        <h3 className="text-[15px] font-semibold text-slate-900">{p.name}</h3>
        {s.connected ? (
          <span className="inline-flex items-center gap-1.5 text-xs text-emerald-700">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" /> Key saved, ending {s.key_hint?.slice(-4)}
          </span>
        ) : <span className="text-xs text-slate-500">No key yet</span>}
      </div>
      <p className="text-sm text-slate-600 mt-1 max-w-2xl">{p.what}</p>
      <p className="text-xs text-slate-500 mt-1 max-w-2xl">{p.cost}</p>
      {s.last_error ? <p className="text-sm text-amber-900 bg-amber-50 border-l-2 border-amber-400 px-3 py-2 mt-3 max-w-2xl">Last problem: {s.last_error}</p> : null}
      <div className="mt-4 flex flex-col gap-2 sm:flex-row sm:items-end max-w-2xl">
        <label className="block flex-1">
          <span className="block text-sm text-slate-800">{s.connected ? "Replace the key" : "API key"}</span>
          <Input type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} className="mt-1 rounded-sm font-mono-tech" placeholder="Paste the key" data-testid={`people-key-${p.key}`} />
          <span className="block text-xs text-slate-500 mt-1">{p.where}</span>
        </label>
        <div className="flex gap-2 sm:mb-5">
          <Button className="rounded-sm bg-red-600 hover:bg-red-700" disabled={busy || !key.trim()} onClick={() => save({ [`${p.key}_key`]: key.trim() })}>Save key</Button>
          {s.connected ? <Button variant="outline" className="rounded-sm text-red-700" disabled={busy} onClick={() => window.confirm(`Remove the ${p.name} key?`) && save({ remove: p.key })}>Remove</Button> : null}
        </div>
      </div>
    </Card>
  );
}

export default function PeopleSettings() {
  const [st, setSt] = useState(null);
  useEffect(() => {
    api.get("/settings/people").then((r) => setSt(r.data)).catch((e) => setSt({ error: e?.response?.data?.detail || "Could not load these settings" }));
  }, []);
  if (!st) return <Card className="p-6 text-sm text-slate-500">Loading…</Card>;
  if (st.error) return <Card className="p-6 text-sm text-red-700">{st.error}</Card>;
  return (
    <div className="space-y-4" data-testid="people-settings">
      <p className="text-sm text-slate-600 max-w-3xl">
        These keys fill <Link to="/app/people" className="underline text-slate-800">Sales, People directory</Link>. The ERP never opens LinkedIn pages:
        profiles come from Coresignal and contact details from Apollo, both under your own accounts and plans. Only admins, managers and sales see the directory.
      </p>
      {PROVIDERS.map((p) => <ProviderCard key={p.key} p={p} st={st} onSaved={setSt} />)}
    </div>
  );
}
