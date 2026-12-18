import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";

// A tick list of the mailboxes added under Settings > Email Accounts, used where the ERP reads
// mail on its own (customer POs and payments, IndiaMART enquiry emails). Several can be ticked.
// `selected` is the list of account ids read now; `status` is that reader's per-mailbox state.

export default function MailboxPicker({ accounts, selected, status = [], onSave, busy, saveLabel, busyLabel, title, testid }) {
  const selKey = (selected || []).join(",");
  const [pick, setPick] = useState(new Set(selected || []));
  useEffect(() => { setPick(new Set(selKey ? selKey.split(",") : [])); }, [selKey]);

  const byId = Object.fromEntries((status || []).map((b) => [b.id, b]));
  const missing = (status || []).filter((b) => !(accounts || []).some((a) => a.id === b.id));
  const flip = (id) => setPick((p) => { const n = new Set(p); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const changed = [...pick].sort().join(",") !== [...(selected || [])].sort().join(",");

  return (
    <div className="space-y-3" data-testid={testid}>
      <p className="text-sm text-slate-700">{title}</p>
      <div className="space-y-2">
        {(accounts || []).map((a) => {
          const b = byId[a.id];
          return (
            <label key={a.id} className="flex items-start gap-2.5 text-sm text-slate-800 cursor-pointer">
              <input type="checkbox" className="mt-1" checked={pick.has(a.id)} onChange={() => flip(a.id)} disabled={!!busy}
                data-testid={`${testid}-${a.email}`} />
              <span>
                {a.email}
                {b?.last_error ? <span className="block text-xs text-amber-800">{b.last_error}</span> : null}
              </span>
            </label>
          );
        })}
        {missing.map((b) => (
          <label key={b.id} className="flex items-start gap-2.5 text-sm text-slate-500 cursor-pointer">
            <input type="checkbox" className="mt-1" checked={pick.has(b.id)} onChange={() => flip(b.id)} disabled={!!busy} />
            <span>{b.email || "A mailbox"} <span className="text-xs text-amber-800">(removed from Email Accounts)</span></span>
          </label>
        ))}
      </div>
      <p className="text-xs text-slate-500">
        To read another mailbox, add it first on the <Link to="/app/settings?tab=email" className="underline">Email Accounts</Link> tab, then tick it here.
      </p>
      <Button onClick={() => onSave([...pick])} disabled={!!busy || !changed || pick.size === 0}
        className="rounded-sm bg-red-600 hover:bg-red-700" data-testid={`${testid}-save`}>
        {busy === "save" ? busyLabel : saveLabel}
      </Button>
    </div>
  );
}
