import { Button } from "@/components/ui/button";

// A mailbox added under Settings > Email Accounts is read by nothing until it is ticked on each
// reader. This note names the mailboxes a reader is not reading yet, with one button to add them,
// so a newly added mailbox isn't silently left out (Dec 2026: two mailboxes added for POs and
// payments were never ticked here, so nothing from them came in).

export default function UnreadMailboxes({ accounts, selected, onAdd, busy, what, testid }) {
  const sel = new Set(selected || []);
  const unread = (accounts || []).filter((a) => !sel.has(a.id));
  if (!unread.length) return null;
  const names = unread.map((a) => a.email);
  return (
    <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-l-2 border-sky-500 bg-sky-50 px-3 py-2.5" data-testid={testid}>
      <p className="text-sm text-slate-700 max-w-2xl">
        {names.length === 1 ? "This mailbox is" : `These ${names.length} mailboxes are`} in Email Accounts but not read for {what} yet:{" "}
        <span className="font-medium text-slate-900">{names.join(", ")}</span>
      </p>
      <Button size="sm" variant="outline" className="rounded-sm bg-white" disabled={!!busy}
        onClick={() => onAdd([...(selected || []), ...unread.map((a) => a.id)])} data-testid={testid ? `${testid}-add` : undefined}>
        {names.length === 1 ? "Read it too" : "Read them too"}
      </Button>
    </div>
  );
}
