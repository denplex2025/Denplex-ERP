import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import api from "@/lib/api";
import { toast } from "sonner";
import { useAuth } from "@/lib/auth";
import { PageHeader, Card, Stat, Th, Td, Empty, fmtDate } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "@/components/ui/dialog";
import { RefreshCw, Upload, ExternalLink, Star, X, Undo2, StickyNote, SlidersHorizontal } from "lucide-react";

// Sales > Tenders: tenders from the Tender247 and TenderApproach alert mails (read from the mailbox
// picked in Settings > Tenders), each with a first screen of whether it suits Denplex. The alert
// mail holds only the work, buyer, place, value and closing date, so the screen says what still has
// to be read in the tender document. Nothing here bids or contacts anyone.

const VIEWS = [
  { key: "fit", label: "Worth a look" },
  { key: "maybe", label: "Maybe" },
  { key: "no", label: "Not for us" },
  { key: "shortlisted", label: "Shortlisted" },
  { key: "skipped", label: "Skipped" },
  { key: "closed", label: "Closed" },
  { key: "all", label: "All" },
];

const STATUS = {
  new: "New", shortlisted: "Shortlisted", bidding: "Preparing bid", submitted: "Bid submitted",
  won: "Won", lost: "Lost", skipped: "Skipped",
};

const VERDICT_DOT = { fit: "bg-emerald-500", maybe: "bg-amber-400", no: "bg-slate-300", closed: "bg-slate-300" };

const lakh = (n) => {
  if (!n) return "Not given";
  if (n >= 1e7) return `₹${(n / 1e7).toFixed(2)} cr`;
  if (n >= 1e5) return `₹${(n / 1e5).toFixed(1)} lakh`;
  return `₹${Math.round(n).toLocaleString("en-IN")}`;
};

const daysText = (d) => {
  if (d === null || d === undefined) return "";
  if (d < 0) return "closed";
  if (d === 0) return "closes today";
  if (d === 1) return "1 day left";
  return `${d} days left`;
};

function Notes({ row, onSaved }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState(row.notes || "");
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try { await api.patch(`/tenders/${encodeURIComponent(row.id)}`, { notes: text }); setOpen(false); onSaved(); }
    catch (e) { toast.error(e?.response?.data?.detail || "Couldn't save the note"); }
    finally { setBusy(false); }
  };
  return (
    <>
      <Button size="sm" variant="ghost" className="rounded-sm px-2" onClick={() => { setText(row.notes || ""); setOpen(true); }}
        title={row.notes ? "Edit note" : "Add a note"} aria-label="Note">
        <StickyNote className={`h-4 w-4 ${row.notes ? "text-slate-800" : "text-slate-400"}`} />
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-lg">
          <DialogHeader><DialogTitle>Note on this tender</DialogTitle></DialogHeader>
          <p className="text-sm text-slate-600 line-clamp-3">{row.title}</p>
          <Textarea rows={5} value={text} onChange={(e) => setText(e.target.value)}
            placeholder="EMD, turnover asked, who's preparing the bid…" />
          <DialogFooter>
            <Button variant="outline" className="rounded-sm" onClick={() => setOpen(false)}>Cancel</Button>
            <Button className="rounded-sm bg-red-600 hover:bg-red-700" onClick={save} disabled={busy}>Save note</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

function TenderRow({ row, onChange }) {
  const [more, setMore] = useState(false);
  const f = row.fit || {};
  const st = row.status || "new";
  const set = async (status) => {
    try { await api.patch(`/tenders/${encodeURIComponent(row.id)}`, { status }); onChange(); }
    catch (e) { toast.error(e?.response?.data?.detail || "Couldn't change it"); }
  };
  const tight = f.days_left !== null && f.days_left !== undefined && f.days_left >= 0 && f.days_left <= 3;
  return (
    <tr className="align-top" data-testid="tender-row">
      <Td className="max-w-[38rem]">
        <div className="flex items-start gap-2">
          <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${VERDICT_DOT[f.verdict] || "bg-slate-300"}`} aria-hidden="true" />
          <div className="min-w-0">
            <div className="text-[14px] font-medium text-slate-900 leading-snug line-clamp-2 first-letter:uppercase">{row.title}</div>
            <div className="mt-1 text-xs text-slate-500">
              {row.source_label} · {row.source_id}{row.corrigendum ? " · corrigendum" : ""}
            </div>
            {(f.reasons || []).length ? (
              <ul className="mt-1.5 space-y-0.5 text-[12.5px] text-slate-600">
                {(more ? f.reasons : f.reasons.slice(0, 2)).map((r) => <li key={r}>{r}</li>)}
              </ul>
            ) : null}
            {more ? (
              <ul className="mt-1.5 space-y-0.5 text-[12.5px] text-slate-500">
                {(f.checks || []).map((c) => <li key={c}>To check: {c}</li>)}
                {row.notes ? <li className="text-slate-700">Note: {row.notes}</li> : null}
              </ul>
            ) : null}
            <button type="button" className="mt-1 text-xs text-slate-500 underline underline-offset-2" onClick={() => setMore((v) => !v)}>
              {more ? "Less" : "What to check"}
            </button>
          </div>
        </div>
      </Td>
      <Td className="max-w-[16rem]">
        <div className="text-slate-800">{row.org || "—"}</div>
        <div className="text-xs text-slate-500">{row.location || ""}</div>
      </Td>
      <Td className="whitespace-nowrap tabular-nums">{lakh(row.value_inr)}</Td>
      <Td className="whitespace-nowrap">
        <div>{row.deadline ? fmtDate(row.deadline) : "—"}</div>
        <div className={`text-xs ${tight ? "text-red-700 font-medium" : "text-slate-500"}`}>{daysText(f.days_left)}</div>
      </Td>
      <Td>
        <select value={st} onChange={(e) => set(e.target.value)}
          className="h-8 rounded-sm border border-slate-300 bg-white px-1.5 text-xs text-slate-800" aria-label="Status">
          {Object.entries(STATUS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </Td>
      <Td className="erp-actions whitespace-nowrap text-right">
        {row.link ? (
          <a href={row.link} target="_blank" rel="noopener noreferrer" title="Open on the tender site"
            className="inline-flex h-8 items-center gap-1 rounded-sm px-2 text-sm text-slate-700 hover:bg-slate-100">
            <ExternalLink className="h-4 w-4" /> Open
          </a>
        ) : null}
        {st === "new" ? (
          <>
            <Button size="sm" variant="ghost" className="rounded-sm px-2" onClick={() => set("shortlisted")} title="Shortlist" aria-label="Shortlist">
              <Star className="h-4 w-4 text-slate-500" />
            </Button>
            <Button size="sm" variant="ghost" className="rounded-sm px-2" onClick={() => set("skipped")} title="Skip" aria-label="Skip">
              <X className="h-4 w-4 text-slate-500" />
            </Button>
          </>
        ) : (
          <Button size="sm" variant="ghost" className="rounded-sm px-2" onClick={() => set("new")} title="Back to new" aria-label="Back to new">
            <Undo2 className="h-4 w-4 text-slate-500" />
          </Button>
        )}
        <Notes row={row} onSaved={onChange} />
      </Td>
    </tr>
  );
}

function Notice({ data, isAdmin }) {
  const st = data?.status || {};
  const items = [];
  const t247 = st.last_alerts?.tender247;
  if (t247 && t247.total > t247.shown) {
    items.push(`Tender247's last mail listed ${t247.shown} of its ${t247.total} tenders. The rest are only on their site: download them there as Excel and use Import file.`);
  }
  const ta = st.last_alerts?.tenderapproach;
  if (ta?.at && Date.now() - new Date(ta.at).getTime() > 3 * 86400000) {
    items.push(`No TenderApproach mail since ${fmtDate(ta.at)}. Check that the subscription is still running.`);
  }
  if (st.last_error) items.push(st.last_error);
  if (!data?.profile_set && isAdmin) items.push("Add Denplex's yearly turnover in Settings, Tenders, so each tender's value is checked against it.");
  if (!items.length) return null;
  return (
    <div className="mb-4 border-l-2 border-amber-400 bg-amber-50 px-3 py-2 text-sm text-amber-900 space-y-1">
      {items.map((t) => <p key={t}>{t}</p>)}
    </div>
  );
}

export default function Tenders() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const [view, setView] = useState("fit");
  const [q, setQ] = useState("");
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState("");
  const fileRef = useRef(null);

  const load = useCallback(async () => {
    try {
      const r = await api.get("/tenders", { params: { view, q } });
      setData(r.data);
    } catch (e) { setData({ error: e?.response?.data?.detail || "Couldn't load tenders" }); }
  }, [view, q]);

  useEffect(() => { const t = setTimeout(load, q ? 250 : 0); return () => clearTimeout(t); }, [load, q]);

  const readNow = async () => {
    setBusy("read");
    try {
      const r = await api.post("/tenders/check");
      if (r.data.skipped === "not_connected") toast.message(r.data.message);
      else if (r.data.skipped) toast.message(r.data.message);
      else if (r.data.ok) toast.success(r.data.found ? `${r.data.found} new tenders` : "No new tenders in the mail");
      else toast.error(r.data.message || "Couldn't read the mailbox");
      load();
    } catch (e) { toast.error(e?.response?.data?.detail || "Couldn't read the mailbox"); }
    finally { setBusy(""); }
  };

  const importFile = async (file) => {
    if (!file) return;
    setBusy("import");
    const fd = new FormData();
    fd.append("file", file);
    try {
      const r = await api.post("/tenders/import", fd, { headers: { "Content-Type": "multipart/form-data" } });
      toast.success(r.data.message);
      load();
    } catch (e) { toast.error(e?.response?.data?.detail || "Couldn't read that file"); }
    finally { setBusy(""); if (fileRef.current) fileRef.current.value = ""; }
  };

  const st = data?.status || {};
  const counts = data?.counts || {};
  const rows = data?.rows || [];

  return (
    <div data-testid="tenders-page">
      <PageHeader
        overline="Sales"
        title="Tenders"
        subtitle="Tenders from your Tender247 and TenderApproach alert mail, sorted by how well they suit Denplex. The alert only gives the work, buyer, value and closing date, so read the tender document before you bid."
        actions={
          <>
            <input ref={fileRef} type="file" accept=".xlsx,.csv" className="hidden" onChange={(e) => importFile(e.target.files?.[0])} />
            <Button variant="outline" className="rounded-sm" onClick={() => fileRef.current?.click()} disabled={!!busy}>
              <Upload className="h-4 w-4 mr-1.5" /> {busy === "import" ? "Reading…" : "Import file"}
            </Button>
            <Button variant="outline" className="rounded-sm" onClick={readNow} disabled={!!busy || !st.connected} data-testid="tenders-read">
              <RefreshCw className={`h-4 w-4 mr-1.5 ${busy === "read" ? "animate-spin" : ""}`} /> Read mail now
            </Button>
            {isAdmin ? (
              <Button asChild variant="outline" className="rounded-sm">
                <Link to="/app/settings?tab=tenders"><SlidersHorizontal className="h-4 w-4 mr-1.5" /> Rules</Link>
              </Button>
            ) : null}
          </>
        }
      />

      {data && !data.error && !st.connected ? (
        <Card className="p-5 mb-4 max-w-3xl">
          <p className="text-[15px] font-semibold text-slate-900">Pick the mailbox that gets the tender alerts</p>
          <p className="text-sm text-slate-600 mt-1">
            Both services mail their alerts to denplexengineering@gmail.com. Tick that mailbox in{" "}
            {isAdmin ? <Link to="/app/settings?tab=tenders" className="underline">Settings, Tenders</Link> : "Settings, Tenders"} and
            the ERP reads the last 30 days, then every hour. Nothing in the mailbox is changed or marked as read.
          </p>
        </Card>
      ) : null}

      <Notice data={data} isAdmin={isAdmin} />

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-5">
        <Stat label="Worth a look" value={counts.fit ?? "—"} accent="text-emerald-700" />
        <Stat label="Of those, closing in 7 days" value={data?.closing_this_week ?? "—"} />
        <Stat label="New today" value={data?.new_today ?? "—"} />
        <Stat label="Shortlisted" value={counts.shortlisted ?? "—"} />
      </div>

      <Card>
        <div className="flex flex-col gap-3 border-b border-[color:var(--erp-line,#E2E5E9)] px-4 pt-3 sm:flex-row sm:items-end sm:justify-between">
          <div className="flex gap-5 overflow-x-auto -mb-px" role="tablist">
            {VIEWS.map((v) => (
              <button key={v.key} role="tab" aria-selected={view === v.key} onClick={() => setView(v.key)}
                className={`whitespace-nowrap border-b-2 pb-2.5 text-sm ${view === v.key ? "border-red-600 text-slate-900 font-medium" : "border-transparent text-slate-500 hover:text-slate-800"}`}>
                {v.label} <span className="tabular-nums text-slate-400">{counts[v.key] ?? ""}</span>
              </button>
            ))}
          </div>
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search work, buyer, place" className="h-8 mb-2.5 sm:w-64 rounded-sm" />
        </div>
        {data?.error ? <p className="p-6 text-sm text-red-700">{data.error}</p> : !data ? <p className="p-6 text-sm text-slate-500">Loading…</p> : rows.length === 0 ? (
          <Empty label={view === "fit" ? "No tender in the mail suits Denplex right now." : "Nothing here."} />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full erp-stack">
              <thead>
                <tr><Th>Tender</Th><Th>Buyer</Th><Th>Value</Th><Th>Closes</Th><Th>Status</Th><Th className="text-right"> </Th></tr>
              </thead>
              <tbody>{rows.map((r) => <TenderRow key={r.id} row={r} onChange={load} />)}</tbody>
            </table>
          </div>
        )}
      </Card>
      {st.connected ? (
        <p className="text-xs text-slate-500 mt-3">
          Reading {st.account_email}{st.last_ok_at ? `, last read ${new Date(st.last_ok_at).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" })}` : ""}.
        </p>
      ) : null}
    </div>
  );
}
