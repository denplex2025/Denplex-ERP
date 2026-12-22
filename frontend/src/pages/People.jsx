import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import api from "@/lib/api";
import { toast } from "sonner";
import { PageHeader, Card, Stat, Th, Td, Empty } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "@/components/ui/dialog";
import { Upload, UserSearch, SlidersHorizontal, Copy, ExternalLink, StickyNote, Trash2, MapPin, Mail, Phone } from "lucide-react";

// Sales > People directory (and HR > Candidates): one list of buyers to sell to and people to
// hire. Profiles come from Coresignal, work email and mobile from Apollo, or a CSV export from
// either; nothing is read from LinkedIn pages. Nobody is contacted from here: the page stores,
// sorts and copies, and every message is still sent by a person.

const TABS = [
  { key: "buyer", label: "Buyers" },
  { key: "candidate", label: "Candidates" },
  { key: "shortlisted", label: "Shortlisted" },
  { key: "all", label: "All" },
];

const STATUS = { new: "New", shortlisted: "Shortlisted", contacted: "Contacted", not_suitable: "Not suitable" };

const LOOK = {
  says: { text: "Says open to work", cls: "bg-emerald-50 text-emerald-800 border-emerald-200" },
  between: { text: "Not in a job now", cls: "bg-amber-50 text-amber-800 border-amber-200" },
  recent: { text: "Recently moved on", cls: "bg-slate-50 text-slate-700 border-slate-200" },
};

const sel = "h-8 rounded-sm border border-slate-300 bg-white px-2 text-sm text-slate-800";

const copy = async (text, what) => {
  try { await navigator.clipboard.writeText(text); toast.success(`${what} copied`); }
  catch { toast.error("Couldn't copy"); }
};

const abroad = (c) => !!c && !["india", "in", "bharat"].includes(String(c).trim().toLowerCase());
const kmText = (d) => (d === null || d === undefined ? "" : d < 1 ? "at Denplex" : `${Math.round(d)} km away`);

function Notes({ row, onSaved }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState(row.notes || "");
  const save = async () => {
    try { await api.patch(`/people/${row.id}`, { notes: text }); setOpen(false); onSaved(); }
    catch (e) { toast.error(e?.response?.data?.detail || "Couldn't save the note"); }
  };
  return (
    <>
      <Button size="sm" variant="ghost" className="rounded-sm px-2" title={row.notes ? "Edit note" : "Add a note"} aria-label="Note"
        onClick={() => { setText(row.notes || ""); setOpen(true); }}>
        <StickyNote className={`h-4 w-4 ${row.notes ? "text-slate-800" : "text-slate-400"}`} />
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-lg">
          <DialogHeader><DialogTitle>Note on {row.full_name}</DialogTitle></DialogHeader>
          <Textarea rows={5} value={text} onChange={(e) => setText(e.target.value)} placeholder="Spoke on 3 Jan, wants a quote for welding fixtures…" />
          <DialogFooter>
            <Button variant="outline" className="rounded-sm" onClick={() => setOpen(false)}>Cancel</Button>
            <Button className="rounded-sm bg-red-600 hover:bg-red-700" onClick={save}>Save note</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

function PersonRow({ row, checked, onCheck, onChange, labels, canRemove, onFind }) {
  const look = LOOK[row.looking?.level];
  const setStatus = async (status) => {
    try { await api.patch(`/people/${row.id}`, { status }); onChange(); }
    catch (e) { toast.error(e?.response?.data?.detail || "Couldn't change it"); }
  };
  const remove = async () => {
    if (!window.confirm(`Remove ${row.full_name} and everything stored about them?`)) return;
    try { await api.delete(`/people/${row.id}`); onChange(); }
    catch (e) { toast.error(e?.response?.data?.detail || "Couldn't remove"); }
  };
  const roleText = (row.roles || []).map((r) => labels.roles?.[row.kind]?.[r]).filter(Boolean).join(", ");
  return (
    <tr className="align-top" data-testid="person-row">
      <Td className="w-8 pr-0">
        <input type="checkbox" className="mt-1 h-4 w-4 accent-red-600" checked={checked} onChange={(e) => onCheck(e.target.checked)} aria-label={`Select ${row.full_name}`} />
      </Td>
      <Td className="max-w-[30rem]">
        <div className="flex items-center gap-1.5">
          <span className="text-[14px] font-medium text-slate-900">{row.full_name}</span>
          {row.linkedin_url ? (
            <a href={row.linkedin_url} target="_blank" rel="noopener noreferrer" title="Open their LinkedIn profile" className="text-slate-400 hover:text-slate-700">
              <ExternalLink className="h-3.5 w-3.5" />
            </a>
          ) : null}
        </div>
        {row.headline ? <div className="text-[12.5px] text-slate-500 line-clamp-1">{row.headline}</div> : null}
        <div className="mt-1.5 flex flex-wrap gap-1">
          {look ? <span className={`rounded-sm border px-1.5 py-0.5 text-[11.5px] ${look.cls}`} title={row.looking.why}>{look.text}</span> : null}
          {(row.highlights || []).map((h) => (
            <span key={h} className="rounded-sm bg-slate-100 px-1.5 py-0.5 text-[11.5px] text-slate-700">{h}</span>
          ))}
        </div>
      </Td>
      <Td className="max-w-[16rem]">
        <div className="text-slate-800">{row.title || "—"}</div>
        <div className="text-xs text-slate-500">{row.company}{roleText ? ` · ${roleText}` : ""}</div>
      </Td>
      <Td className="whitespace-nowrap">
        <div className="text-slate-800">{row.city || row.location || "—"}</div>
        <div className="text-xs text-slate-500">{abroad(row.country) ? row.country : kmText(row.distance_km)}</div>
      </Td>
      <Td className="min-w-[12rem]">
        {row.email ? (
          <button type="button" className="flex items-center gap-1.5 text-left text-[13px] text-slate-800 hover:underline" onClick={() => copy(row.email, "Email")} title="Copy email">
            <Mail className="h-3.5 w-3.5 text-slate-400" /> <span className="truncate max-w-[14rem]">{row.email}</span>
          </button>
        ) : (
          <div className="text-xs text-slate-400">
            {row.email_state === "none" ? "No email found" : "No email yet"}
            {onFind && row.email_state !== "none" ? <> · <button type="button" className="text-slate-600 underline hover:text-slate-900" onClick={onFind}>Find</button></> : null}
          </div>
        )}
        {row.phone ? (
          <button type="button" className="mt-1 flex items-center gap-1.5 text-[13px] text-slate-800 hover:underline tabular-nums" onClick={() => copy(row.phone, "Number")} title="Copy number">
            <Phone className="h-3.5 w-3.5 text-slate-400" /> {row.phone}
          </button>
        ) : row.phone_state === "pending" ? <div className="mt-1 text-xs text-slate-500">Mobile on its way from Apollo</div>
          : row.phone_state === "none" ? <div className="mt-1 text-xs text-slate-400">No mobile found</div> : null}
      </Td>
      <Td>
        <select value={row.status || "new"} onChange={(e) => setStatus(e.target.value)} className="h-8 rounded-sm border border-slate-300 bg-white px-1.5 text-xs text-slate-800" aria-label="Status">
          {Object.entries(STATUS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </Td>
      <Td className="erp-actions whitespace-nowrap text-right">
        <Notes row={row} onSaved={onChange} />
        {canRemove ? (
          <Button size="sm" variant="ghost" className="rounded-sm px-2" onClick={remove} title="Remove from the directory" aria-label="Remove">
            <Trash2 className="h-4 w-4 text-slate-400" />
          </Button>
        ) : null}
      </Td>
    </tr>
  );
}

function CountryPicker({ targets, allCountries, source, picked, setPicked }) {
  const [more, setMore] = useState(false);
  const ranked = targets.map((t) => t.country);
  const others = allCountries.filter((c) => !ranked.includes(c));
  const flip = (c) => setPicked(picked.includes(c) ? picked.filter((x) => x !== c) : [...picked, c]);
  const v = (x) => (x === null || x === undefined ? "–" : x.toFixed(1));
  return (
    <div className="rounded-sm border border-slate-200" data-testid="people-countries">
      <div className="flex items-baseline justify-between gap-2 border-b border-slate-200 bg-slate-50 px-3 py-2">
        <span className="text-slate-800">Countries that buy these parts from India</span>
        <span className="text-xs text-slate-500">{picked.length} picked</span>
      </div>
      <div className="max-h-56 overflow-y-auto">
        <table className="w-full text-[13px]">
          <thead>
            <tr className="text-left text-xs text-slate-500">
              <th className="w-8 px-3 py-1.5 font-normal"> </th>
              <th className="py-1.5 font-normal">Country</th>
              <th className="py-1.5 pr-2 text-right font-normal" title={source?.codes?.["8466"]}>8466</th>
              <th className="py-1.5 pr-2 text-right font-normal" title={source?.codes?.["8480"]}>8480</th>
              <th className="py-1.5 pr-2 text-right font-normal" title={source?.codes?.["8487"]}>8487</th>
              <th className="py-1.5 pr-3 text-right font-normal">Total</th>
            </tr>
          </thead>
          <tbody>
            {targets.map((t) => (
              <tr key={t.country} className="border-t border-slate-100 hover:bg-slate-50 cursor-pointer" onClick={() => flip(t.country)}>
                <td className="px-3 py-1.5"><input type="checkbox" readOnly checked={picked.includes(t.country)} className="h-4 w-4 accent-red-600" aria-label={t.country} /></td>
                <td className="py-1.5 text-slate-800">{t.country}</td>
                <td className="py-1.5 pr-2 text-right tabular-nums text-slate-600">{v(t.values["8466"])}</td>
                <td className="py-1.5 pr-2 text-right tabular-nums text-slate-600">{v(t.values["8480"])}</td>
                <td className="py-1.5 pr-2 text-right tabular-nums text-slate-600">{v(t.values["8487"])}</td>
                <td className="py-1.5 pr-3 text-right tabular-nums font-medium text-slate-900">{t.total.toFixed(1)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {more ? (
          <div className="flex flex-wrap gap-1.5 border-t border-slate-200 px-3 py-2">
            {others.map((c) => (
              <button key={c} type="button" onClick={() => flip(c)}
                className={`rounded-sm border px-2 py-0.5 text-[12.5px] ${picked.includes(c) ? "border-slate-800 bg-slate-800 text-white" : "border-slate-300 text-slate-700 hover:bg-slate-50"}`}>{c}</button>
            ))}
          </div>
        ) : (
          <button type="button" className="w-full border-t border-slate-200 px-3 py-1.5 text-left text-xs text-slate-600 hover:bg-slate-50" onClick={() => setMore(true)}>More countries</button>
        )}
      </div>
      <p className="border-t border-slate-200 px-3 py-1.5 text-[11.5px] leading-snug text-slate-500">
        India&rsquo;s exports, {source?.unit || "US$ million"}, {source?.period || ""}. From {source?.name || "TradeStat"}. 8466 machine-tool parts, jigs and fixtures; 8480 moulds; 8487 machinery parts. A dash means the country wasn&rsquo;t in that code&rsquo;s top 10.
      </p>
    </div>
  );
}

function FindDialog({ open, onOpenChange, labels, cities, radii, defaultKind, onAdded, targets, allCountries, exportSource }) {
  const [kind, setKind] = useState(defaultKind === "candidate" ? "candidate" : "buyer");
  const [roles, setRoles] = useState([]);
  const [fields, setFields] = useState([]);
  const [area, setArea] = useState("r:100");
  const [countries, setCountries] = useState([]);
  const [count, setCount] = useState(null);
  const [n, setN] = useState(20);
  const [busy, setBusy] = useState("");
  const [job, setJob] = useState(null);

  useEffect(() => { if (open) { setKind(defaultKind === "candidate" ? "candidate" : "buyer"); setCount(null); setJob(null); } }, [open, defaultKind]);
  const running = job?.state === "running";
  useEffect(() => {
    if (!running) return undefined;
    const t = setInterval(async () => {
      try {
        const r = await api.get(`/people/find/jobs/${job.id}`);
        setJob(r.data);
        if (r.data.state !== "running") {
          onAdded();
          if (!r.data.failed) {
            toast.success(`${r.data.new} new people added${r.data.updated ? `, ${r.data.updated} updated` : ""}`);
            onOpenChange(false);
          }
        }
      } catch { /* keep polling */ }
    }, 1500);
    return () => clearInterval(t);
  }, [running, job?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setRoles([]); setCount(null); if (kind !== "buyer" && area === "abroad") setArea("r:100"); }, [kind]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (area === "abroad" && !countries.length) setCountries(targets.filter((t) => t.picked).map((t) => t.country)); }, [area]); // eslint-disable-line react-hooks/exhaustive-deps

  const toggle = (list, set, k) => { set(list.includes(k) ? list.filter((x) => x !== k) : [...list, k]); setCount(null); };
  const areaBody = () => area === "abroad" ? { countries } : area.startsWith("r:") ? { radius_km: Number(area.slice(2)) }
    : area.startsWith("c:") ? { city: area.slice(2) } : area === "gujarat" ? { state: "Gujarat" } : {};

  const doCount = async () => {
    setBusy("count");
    try {
      const r = await api.post("/people/find/count", { kind, roles, fields, ...areaBody() });
      setCount(r.data); setN(Math.min(20, r.data.can_add || 0));
    } catch (e) { toast.error(e?.response?.data?.detail || "Couldn't search Coresignal"); }
    finally { setBusy(""); }
  };
  const doAdd = async (limit = n) => {
    setBusy("add");
    try {
      const r = await api.post("/people/find/add", { search_id: (job?.search_id || count.search_id), limit });
      setJob(r.data);
    } catch (e) { toast.error(e?.response?.data?.detail || "Couldn't add them"); }
    finally { setBusy(""); }
  };

  const roleSet = labels.roles?.[kind] || {};
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader><DialogTitle>Find people on Coresignal</DialogTitle></DialogHeader>
        <div className="space-y-4 text-sm">
          <div className="flex gap-5 border-b border-slate-200">
            {[["buyer", "Buyers to sell to"], ["candidate", "Candidates to hire"]].map(([k, t]) => (
              <button key={k} type="button" onClick={() => setKind(k)}
                className={`-mb-px border-b-2 pb-2 ${kind === k ? "border-red-600 font-medium text-slate-900" : "border-transparent text-slate-500"}`}>{t}</button>
            ))}
          </div>
          <fieldset>
            <legend className="text-slate-800">{kind === "buyer" ? "Their job" : "Job they'd do"}</legend>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {Object.entries(roleSet).map(([k, v]) => (
                <button key={k} type="button" onClick={() => toggle(roles, setRoles, k)}
                  className={`rounded-sm border px-2.5 py-1 ${roles.includes(k) ? "border-slate-800 bg-slate-800 text-white" : "border-slate-300 text-slate-700 hover:bg-slate-50"}`}>{v}</button>
              ))}
            </div>
            <p className="mt-1 text-xs text-slate-500">None picked means all of them.</p>
          </fieldset>
          <fieldset>
            <legend className="text-slate-800">{kind === "buyer" ? "Work they buy (optional)" : "Experience in"}</legend>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {Object.entries(labels.fields || {}).map(([k, v]) => (
                <button key={k} type="button" onClick={() => toggle(fields, setFields, k)}
                  className={`rounded-sm border px-2.5 py-1 ${fields.includes(k) ? "border-slate-800 bg-slate-800 text-white" : "border-slate-300 text-slate-700 hover:bg-slate-50"}`}>{v}</button>
              ))}
            </div>
            {kind === "buyer" ? <p className="mt-1 text-xs text-slate-500">Buyers are kept to manufacturing and engineering companies either way.</p> : null}
          </fieldset>
          <label className="block">
            <span className="text-slate-800">Where</span>
            <select value={area} onChange={(e) => { setArea(e.target.value); setCount(null); }} className={`${sel} mt-1.5 w-full h-9`}>
              <optgroup label="Around Santej and Vatva">
                {radii.map((r) => <option key={r} value={`r:${r}`}>Within {r} km</option>)}
              </optgroup>
              <optgroup label="A city">
                {cities.map((c) => <option key={c} value={`c:${c}`}>{c}</option>)}
              </optgroup>
              <optgroup label="Wider">
                <option value="gujarat">All of Gujarat</option>
                <option value="india">All of India</option>
              </optgroup>
              {kind === "buyer" ? (
                <optgroup label="Abroad">
                  <option value="abroad">Buyers in other countries</option>
                </optgroup>
              ) : null}
            </select>
          </label>
          {area === "abroad" && kind === "buyer" ? (
            <CountryPicker targets={targets} allCountries={allCountries} source={exportSource} picked={countries}
              setPicked={(c) => { setCountries(c); setCount(null); }} />
          ) : null}
          {job ? (
            <div className="rounded-sm border border-slate-200 bg-slate-50 px-3 py-2.5" data-testid="people-progress" aria-live="polite">
              <p className="text-slate-900">
                {running ? "Fetching profiles from Coresignal" : job.state === "stopped" ? "The run stopped partway" : "Done"}:{" "}
                <span className="font-semibold tabular-nums">{job.done}</span> of <span className="tabular-nums">{job.total}</span>
              </p>
              <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                <div className="h-full bg-red-600 transition-[width] duration-300" style={{ width: `${job.total ? Math.round((100 * job.done) / job.total) : 0}%` }} />
              </div>
              <p className="mt-2 text-xs text-slate-600">
                {job.new} new, {job.updated} updated{job.skipped ? `, ${job.skipped} already in or gone` : ""}{job.failed ? `, ${job.failed} didn't come through` : ""}.
                {" "}Each profile is saved as it arrives. The ERP keeps to Coresignal's rate limit, so this takes about a second a profile{running ? ", and it carries on if you close this" : ""}.
              </p>
              {!running && job.failed ? (
                <p className="mt-1.5 text-xs text-slate-600">{job.errors?.[0] ? `Coresignal said ${job.errors[0].slice(0, 80)}. ` : ""}Nothing is billed for those, and fetching them again only asks for the {job.failed} missing.</p>
              ) : null}
            </div>
          ) : count ? (
            <div className="rounded-sm border border-slate-200 bg-slate-50 px-3 py-2.5">
              <p className="text-slate-900"><span className="font-semibold tabular-nums">{count.total.toLocaleString("en-IN")}</span> profiles match.
                {count.already_in ? ` ${count.already_in} of the first ${count.page} are already in the directory and won't be fetched again.` : ""}</p>
              <div className="mt-2 flex items-center gap-2">
                <span>Add</span>
                <Input type="number" min={1} max={count.can_add} value={n} onChange={(e) => setN(Math.max(1, Math.min(count.can_add, Number(e.target.value) || 1)))} className="h-8 w-20 rounded-sm" />
                <span>of them</span>
              </div>
              <p className="mt-1.5 text-xs text-slate-600">Coresignal bills each profile it sends at your plan's collect rate, so this uses up to {n} profile credits. Email and mobile are a separate step on Apollo.</p>
            </div>
          ) : (
            <p className="text-xs text-slate-500">Counting runs one Coresignal search and fetches no profile.</p>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" className="rounded-sm" onClick={() => onOpenChange(false)}>{job ? "Close" : "Cancel"}</Button>
          {job ? (
            !running && job.failed && job.search_open ? (
              <Button className="rounded-sm bg-red-600 hover:bg-red-700" onClick={() => doAdd(job.failed)} disabled={!!busy}>
                {busy === "add" ? "Starting…" : `Fetch the ${job.failed} missing`}
              </Button>
            ) : null
          ) : count ? (
            <Button className="rounded-sm bg-red-600 hover:bg-red-700" onClick={() => doAdd()} disabled={!!busy || !count.can_add}>
              {busy === "add" ? "Adding…" : `Add ${n} people`}
            </Button>
          ) : (
            <Button className="rounded-sm bg-red-600 hover:bg-red-700" onClick={doCount} disabled={!!busy || (area === "abroad" && !countries.length)}>{busy === "count" ? "Counting…" : "Count matches"}</Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function ContactDialog({ ids, note, onClose, onDone }) {
  const [busy, setBusy] = useState(false);
  const [phone, setPhone] = useState(false);
  const [result, setResult] = useState(null);
  const n = ids?.length || 0;
  useEffect(() => { if (n) { setResult(null); setPhone(false); } }, [n, ids]);
  const max = n * (1 + (phone ? 8 : 0));
  const go = async () => {
    setBusy(true);
    try {
      const r = await api.post("/people/contact", { ids, phone });
      setResult(r.data); onDone();
    } catch (e) { toast.error(e?.response?.data?.detail || "Couldn't ask Apollo"); }
    finally { setBusy(false); }
  };
  const opt = (title, sub, value) => (
    <label className={`flex cursor-pointer gap-2.5 rounded-sm border px-3 py-2 ${phone === value ? "border-slate-800 bg-slate-50" : "border-slate-200"}`}>
      <input type="radio" name="contact-kind" className="mt-1 accent-red-600" checked={phone === value} onChange={() => setPhone(value)} />
      <span><span className="block text-slate-900">{title}</span><span className="block text-xs text-slate-500">{sub}</span></span>
    </label>
  );
  return (
    <Dialog open={n > 0} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader><DialogTitle>Find contact details for {n} {n === 1 ? "person" : "people"}</DialogTitle></DialogHeader>
        {result ? (
          <div className="space-y-2 text-sm" data-testid="people-contact-result" aria-live="polite">
            <p className="text-slate-900">
              Apollo checked {result.checked} of {result.asked}: <span className="font-semibold">{result.emails}</span> work {result.emails === 1 ? "email" : "emails"} found
              {phone ? <>, <span className="font-semibold">{result.phones}</span> {result.phones === 1 ? "mobile" : "mobiles"}</> : null}
              {result.phones_pending ? `, ${result.phones_pending} mobiles still on their way` : ""}.
            </p>
            {result.not_found ? <p className="text-slate-600">{result.not_found} had nothing in Apollo. Those cost no credits.</p> : null}
            <p className="text-slate-600">Credits used: at most {result.credits_max}.</p>
            {result.stopped ? <p className="rounded-sm border border-amber-300 bg-amber-50 px-2.5 py-2 text-amber-900">{result.stopped}</p> : null}
          </div>
        ) : (
          <div className="space-y-3 text-sm">
            {note ? <p className="text-slate-600">{note}</p> : null}
            <div className="space-y-2">
              {opt("Work email only", "1 Apollo credit for each email found", false)}
              {opt("Work email and mobile", "1 credit for the email and 8 more for each mobile found", true)}
            </div>
            <p className="text-slate-700">Nothing is charged when Apollo finds nothing. This uses up to <span className="font-semibold">{max} Apollo credits</span>.</p>
            {phone ? <p className="text-xs text-slate-500">Mobiles can take a few minutes; the list fills them in as they arrive. Apollo may not give mobiles on its Free plan.</p> : null}
          </div>
        )}
        <DialogFooter>
          <Button variant="outline" className="rounded-sm" onClick={onClose}>{result ? "Close" : "Cancel"}</Button>
          {result ? null : (
            <Button className="rounded-sm bg-red-600 hover:bg-red-700" onClick={go} disabled={busy}>{busy ? "Asking Apollo…" : `Use up to ${max} credits`}</Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export default function People() {
  const [params] = useSearchParams();
  const [tab, setTab] = useState(params.get("kind") === "candidate" ? "candidate" : "buyer");
  const [role, setRole] = useState("");
  const [field, setField] = useState("");
  const [area, setArea] = useState("");
  const [looking, setLooking] = useState("");
  const [has, setHas] = useState("");
  const [q, setQ] = useState("");
  const [data, setData] = useState(null);
  const [picked, setPicked] = useState([]);
  const [find, setFind] = useState(false);
  const [contact, setContact] = useState(null);
  const fileRef = useRef(null);

  useEffect(() => { const k = params.get("kind"); if (k === "candidate" || k === "buyer") setTab(k); }, [params]);

  const query = useMemo(() => {
    const p = { q, role, field, looking, has, sort: "nearest" };
    if (tab === "buyer" || tab === "candidate") p.kind = tab;
    if (tab === "shortlisted") p.status = "shortlisted";
    if (area.startsWith("r:")) p.radius = Number(area.slice(2));
    if (area.startsWith("c:")) p.city = area.slice(2);
    if (area === "gujarat") p.state = "Gujarat";
    if (area === "india" || area === "overseas") p.country = area;
    if (area.startsWith("k:")) p.country = area.slice(2);
    return p;
  }, [tab, role, field, area, looking, has, q]);

  const load = useCallback(async () => {
    try { const r = await api.get("/people", { params: query }); setData(r.data); }
    catch (e) { setData({ error: e?.response?.data?.detail || "Couldn't load the directory" }); }
  }, [query]);

  useEffect(() => { const t = setTimeout(load, q ? 250 : 0); return () => clearTimeout(t); }, [load, q]);
  useEffect(() => { setRole(""); setPicked([]); }, [tab]);

  const rows = useMemo(() => data?.rows || [], [data]);
  const pending = rows.some((r) => r.phone_state === "pending");
  useEffect(() => { if (!pending) return undefined; const t = setInterval(load, 20000); return () => clearInterval(t); }, [pending, load]);

  const importFile = async (file) => {
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    fd.append("kind", tab === "candidate" || tab === "buyer" ? tab : "");
    try {
      const r = await api.post("/people/import", fd, { headers: { "Content-Type": "multipart/form-data" } });
      toast.success(r.data.message); load();
    } catch (e) { toast.error(e?.response?.data?.detail || "Couldn't read that file"); }
    finally { if (fileRef.current) fileRef.current.value = ""; }
  };

  const conn = data?.connected || {};
  const contactTargets = picked.length
    ? { ids: picked, note: "" }
    : (() => {
      const missing = rows.filter((r) => !r.email && r.email_state !== "none").map((r) => r.id);
      const ids = missing.slice(0, 50);
      return { ids, note: `Nobody is picked, so this checks the ${ids.length} people shown without an email${missing.length > 50 ? " (the first 50)" : ""}. Tick rows to choose instead.` };
    })();
  const openContact = () => setContact(contactTargets);
  const counts = data?.counts || {};
  const labels = { roles: data?.roles || {}, fields: data?.fields || {} };
  const roleOptions = tab === "buyer" || tab === "candidate" ? (labels.roles[tab] || {}) : {};
  const cities = data?.cities?.length ? data.cities : ["Ahmedabad", "Gandhinagar", "Vadodara", "Surat", "Rajkot"];
  const radii = data?.radii || [25, 50, 100, 200, 400];
  const allPicked = rows.length > 0 && rows.every((r) => picked.includes(r.id));

  return (
    <div data-testid="people-page">
      <PageHeader
        overline="Sales and HR"
        title="People directory"
        subtitle="Buyers to sell to and people to hire, nearest to Santej and Vatva first. Profiles come from Coresignal, work emails and mobiles from Apollo. Nobody is contacted from this page."
        actions={
          <>
            <input ref={fileRef} type="file" accept=".csv" className="hidden" onChange={(e) => importFile(e.target.files?.[0])} />
            <Button variant="outline" className="rounded-sm" onClick={() => fileRef.current?.click()}>
              <Upload className="h-4 w-4 mr-1.5" /> Import CSV
            </Button>
            <Button variant="outline" className="rounded-sm" onClick={openContact} disabled={!conn.apollo || !contactTargets.ids.length} data-testid="people-contact"
              title={conn.apollo ? "" : "Add the Apollo key in Settings, People data"}>
              <Mail className="h-4 w-4 mr-1.5" /> Find contact details{picked.length ? ` (${picked.length})` : ""}
            </Button>
            <Button className="rounded-sm bg-red-600 hover:bg-red-700" onClick={() => setFind(true)} disabled={!conn.coresignal} data-testid="people-find">
              <UserSearch className="h-4 w-4 mr-1.5" /> Find people
            </Button>
            {data?.is_admin ? (
              <Button asChild variant="outline" className="rounded-sm">
                <Link to="/app/settings?tab=people"><SlidersHorizontal className="h-4 w-4 mr-1.5" /> Keys</Link>
              </Button>
            ) : null}
          </>
        }
      />

      {data && !data.error && (!conn.coresignal || !conn.apollo) ? (
        <Card className="p-5 mb-4 max-w-3xl">
          <p className="text-[15px] font-semibold text-slate-900">
            {!conn.coresignal && !conn.apollo ? "Add the Coresignal and Apollo keys to fill the directory" : !conn.coresignal ? "Add the Coresignal key to find new people" : "Add the Apollo key to get emails and mobiles"}
          </p>
          <p className="text-sm text-slate-600 mt-1">
            Each key is copied from that service's own settings page and pasted in{" "}
            {data.is_admin ? <Link to="/app/settings?tab=people" className="underline">Settings, People data</Link> : "Settings, People data (an admin does this)"}.
            Until then you can import a CSV exported from either service.
          </p>
        </Card>
      ) : null}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-5">
        <Stat label="In this view" value={data?.total ?? "—"} />
        <Stat label="With work email" value={data?.with_email ?? "—"} />
        <Stat label="With mobile" value={data?.with_phone ?? "—"} />
        <Stat label="May be open to work" value={data?.looking ?? "—"} accent="text-emerald-700" hint="From what they wrote, or no current job" />
      </div>

      <Card>
        <div className="border-b border-[color:var(--erp-line,#E2E5E9)] px-4 pt-3">
          <div className="flex gap-5 overflow-x-auto -mb-px" role="tablist">
            {TABS.map((t) => (
              <button key={t.key} role="tab" aria-selected={tab === t.key} onClick={() => setTab(t.key)}
                className={`whitespace-nowrap border-b-2 pb-2.5 text-sm ${tab === t.key ? "border-red-600 text-slate-900 font-medium" : "border-transparent text-slate-500 hover:text-slate-800"}`}>
                {t.label} <span className="tabular-nums text-slate-400">{counts[t.key] ?? ""}</span>
              </button>
            ))}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 px-4 py-3 border-b border-slate-100">
          <MapPin className="h-4 w-4 text-slate-400" aria-hidden="true" />
          <select value={area} onChange={(e) => setArea(e.target.value)} className={sel} aria-label="Where" data-testid="people-area">
            <option value="">Anywhere, nearest first</option>
            <optgroup label="Around Santej and Vatva">
              {radii.map((r) => <option key={r} value={`r:${r}`}>Within {r} km</option>)}
            </optgroup>
            <optgroup label="A city">
              {cities.map((c) => <option key={c} value={`c:${c}`}>{c}</option>)}
            </optgroup>
            <option value="gujarat">All of Gujarat</option>
            <option value="india">All of India</option>
            <optgroup label="Abroad">
              <option value="overseas">All other countries</option>
              {(data?.countries || []).map((c) => <option key={c} value={`k:${c}`}>{c}</option>)}
            </optgroup>
          </select>
          {Object.keys(roleOptions).length ? (
            <select value={role} onChange={(e) => setRole(e.target.value)} className={sel} aria-label="Job">
              <option value="">Every job</option>
              {Object.entries(roleOptions).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          ) : null}
          <select value={field} onChange={(e) => setField(e.target.value)} className={sel} aria-label="Experience">
            <option value="">Any experience</option>
            {Object.entries(labels.fields).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <select value={looking} onChange={(e) => setLooking(e.target.value)} className={sel} aria-label="Open to work">
            <option value="">Open to work or not</option>
            <option value="any">May be open to work</option>
            <option value="says">Says open to work</option>
          </select>
          <select value={has} onChange={(e) => setHas(e.target.value)} className={sel} aria-label="Contact">
            <option value="">With or without contact</option>
            <option value="email">Has work email</option>
            <option value="phone">Has mobile</option>
          </select>
          <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search name, company, title" className="h-8 w-full sm:w-56 rounded-sm sm:ml-auto" />
        </div>
        {picked.length ? (
          <div className="flex flex-wrap items-center gap-2 px-4 py-2 bg-slate-50 border-b border-slate-100 text-sm">
            <span className="text-slate-700">{picked.length} picked</span>
            <Button size="sm" variant="outline" className="rounded-sm" disabled={!conn.apollo} onClick={() => setContact({ ids: picked })}>Find contact details</Button>
            <button type="button" className="text-xs text-slate-500 underline" onClick={() => setPicked([])}>Clear</button>
          </div>
        ) : null}
        {data?.error ? <p className="p-6 text-sm text-red-700">{data.error}</p> : !data ? <p className="p-6 text-sm text-slate-500">Loading…</p> : rows.length === 0 ? (
          <Empty label={counts.all ? "No one matches these filters." : "The directory is empty. Use Find people or Import CSV."} />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full erp-stack">
              <thead>
                <tr>
                  <Th className="w-8 pr-0">
                    <input type="checkbox" className="h-4 w-4 accent-red-600" checked={allPicked} aria-label="Pick all shown"
                      onChange={(e) => setPicked(e.target.checked ? rows.map((r) => r.id) : [])} />
                  </Th>
                  <Th>Person</Th><Th>Role and company</Th><Th>Place</Th><Th>Contact</Th><Th>Status</Th><Th className="text-right"> </Th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <PersonRow key={r.id} row={r} labels={labels} onChange={load} canRemove={data?.is_admin || data?.can_remove}
                    onFind={conn.apollo ? () => setContact({ ids: [r.id] }) : null}
                    checked={picked.includes(r.id)}
                    onCheck={(on) => setPicked((p) => (on ? [...p, r.id] : p.filter((x) => x !== r.id)))} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {data?.total > rows.length ? <p className="text-xs text-slate-500 mt-3">Showing the first {rows.length} of {data.total}. Narrow the filters to see the rest.</p> : null}
      <p className="text-xs text-slate-500 mt-3">
        &ldquo;Open to work&rdquo; is read from what the person wrote (&ldquo;seeking new opportunities&rdquo;, #OpenToWork) or from having no current job. LinkedIn&rsquo;s own badge isn&rsquo;t in either service&rsquo;s data. Distances are straight-line from the nearer of Santej and Vatva; people abroad show their country instead.
      </p>

      <FindDialog open={find} onOpenChange={setFind} labels={labels} cities={cities} radii={radii}
        defaultKind={tab} onAdded={load} targets={data?.targets || []} allCountries={data?.all_countries || []}
        exportSource={data?.export_source} />
      <ContactDialog ids={contact?.ids} note={contact?.note} onClose={() => setContact(null)} onDone={() => { setPicked([]); load(); }} />
    </div>
  );
}
