import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { ArrowLeft, ArrowRight, ChevronLeft, Clock, ExternalLink, Loader2, RotateCcw, Send, Sparkles, Trash2, X } from "lucide-react";
import api from "@/lib/api";
import { LIMITS, ORDER, PLATFORM, TOPIC_LABEL, n, supports, when } from "@/lib/socialPosts";
import { addUploads, pickable, removeUpload, retryUpload, useUploads } from "@/lib/mediaUpload";
import { Sheet, SkeletonList, haptic } from "./mobileKit";
import { PickMedia, Status, UploadBar } from "./marketingKit";

// One post on the phone, top to bottom in the order the work goes: the reel or photos, what it
// shows, where it goes, the text, and the approval at the bottom. Everything typed saves itself.

const why = (e, other) => e?.response?.data?.detail || other;
const isVid = (m) => (m.mime || "").startsWith("video/");
const BUSY = ["scheduled", "publishing", "processing"];
const box = "w-full rounded-lg border border-neutral-300 bg-white px-3 text-[16px] text-neutral-900 outline-none focus:border-red-500 focus:ring-1 focus:ring-red-500 disabled:bg-neutral-50 disabled:text-neutral-500 resize-none";

// The colour is left out, not overridden, when it can't be pressed: the theme colour always wins.
const mainButton = (on) => `w-full h-12 rounded-lg text-[15px] font-semibold flex items-center justify-center gap-2 ${on ? "bg-red-600 text-white active:bg-red-700" : "bg-neutral-200 text-neutral-600"}`;

function Card({ title, aside, children, testid }) {
  return (
    <section className="bg-white rounded-xl border border-neutral-200 p-3.5" data-testid={testid}>
      {title ? <div className="flex items-center justify-between gap-3 mb-2.5"><h2 className="text-[15px] font-semibold text-neutral-900">{title}</h2>{aside}</div> : null}
      {children}
    </section>
  );
}

const formOf = (d) => ({
  title: d.title === "Untitled post" ? "" : d.title || "", notes: d.notes || "", topic: d.topic || "machining",
  platforms: ORDER.filter((k) => d.targets?.[k]?.enabled),
  captions: { ...(d.captions || {}), youtube_tags: (d.captions?.youtube_tags || []).join(", ") },
});

export default function MobilePost() {
  const { id } = useParams();
  const nav = useNavigate();
  const [p, setP] = useState(null);
  const [form, setForm] = useState(null);
  const [canApprove, setCanApprove] = useState(false);
  const [conn, setConn] = useState({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [saved, setSaved] = useState("");           // "", saving, saved, failed
  const [tab, setTab] = useState("");
  const [approving, setApproving] = useState(false);
  const uploads = useUploads(id);

  const load = useCallback(async () => {
    try {
      const [a, b] = await Promise.all([
        api.get(`/marketing/posts/${id}`, { silent: true }), api.get("/marketing/posts", { params: { limit: 1 }, silent: true }),
      ]);
      setP(a.data); setForm((f) => f || formOf(a.data)); setConn(b.data.connections || {}); setCanApprove(!!b.data.can_approve); setError("");
    } catch (e) { setError(why(e, "Couldn't open this post. Check your connection.")); }
  }, [id]);
  useEffect(() => { window.scrollTo({ top: 0 }); load(); }, [load]);

  // A finished upload brings the post back with the file on it.
  useEffect(() => {
    uploads.filter((j) => j.state === "done").forEach((j) => { setP(j.post); removeUpload(j.id); });
  }, [uploads]);

  const locked = !!p && ORDER.some((k) => p.targets?.[k]?.enabled && BUSY.includes(p.targets[k].status));
  useEffect(() => {
    if (!locked) return undefined;
    const t = setInterval(async () => { if (!document.hidden) { try { setP((await api.get(`/marketing/posts/${id}`, { silent: true })).data); } catch { /* next time */ } } }, 10000);
    return () => clearInterval(t);
  }, [locked, id]);

  // ---- saving: a second after the last change, and always before anything that needs it saved
  const unsaved = useRef({});
  const timer = useRef(null);
  const saving = useRef(Promise.resolve(true));
  const save = useCallback(() => {
    clearTimeout(timer.current);
    saving.current = saving.current.then(async () => {
      const body = unsaved.current;
      if (!Object.keys(body).length) return true;
      unsaved.current = {};
      setSaved("saving");
      try {
        setP((await api.put(`/marketing/posts/${id}`, body, { silent: true })).data);
        setSaved("saved");
        return true;
      } catch (e) {
        unsaved.current = { ...body, ...unsaved.current };
        setSaved("failed");
        return why(e, "Couldn't save. Check your connection.");
      }
    });
    return saving.current;
  }, [id]);
  useEffect(() => () => { save(); }, [save]);
  const set = (k, v) => {
    setForm((f) => ({ ...f, [k]: v }));
    unsaved.current[k] = v;
    clearTimeout(timer.current);
    timer.current = setTimeout(save, 1000);
  };
  const setCaption = (k, v) => set("captions", { ...form.captions, [k]: v });

  // ---- files
  const media = useMemo(() => (p?.media || []).filter((m) => !m.removed), [p]);
  const coming = uploads.filter((j) => j.state !== "done");
  const hasVideo = media.some(isVid) || coming.some((j) => j.isVideo);
  const photos = media.filter((m) => !isVid(m)).length + coming.filter((j) => !j.isVideo).length;
  const kind = hasVideo ? "video" : photos > 1 ? "carousel" : "image";
  const posted = !!p && ORDER.some((k) => p.targets?.[k]?.status === "published");
  const canChangeFiles = !locked && !posted;
  const add = (files) => {
    const { take, note } = pickable(files, { hasVideo, photos });
    if (note) toast.message(note);
    if (take.length) addUploads(id, take);
  };
  const takeOff = async (m) => {
    if (!window.confirm(`Remove this ${isVid(m) ? "video" : "photo"} from the post?`)) return;
    try { setP((await api.delete(`/marketing/posts/${id}/media/${m.file_id}`)).data); } catch (e) { toast.error(why(e, "Could not remove it")); }
  };
  const move = async (i, d) => {
    const ids = media.map((m) => m.file_id);
    [ids[i], ids[i + d]] = [ids[i + d], ids[i]];
    try { setP((await api.put(`/marketing/posts/${id}/media-order`, { order: ids })).data); } catch (e) { toast.error(why(e, "Could not change the order")); }
  };

  // ---- text
  const tabs = form ? ORDER.filter((k) => form.platforms.includes(k) && supports(k, kind)) : [];
  const open = tabs.includes(tab) ? tab : tabs[0];
  const hasText = !!form && Object.entries(form.captions).some(([, v]) => v && v.length);
  const write = async () => {
    if (hasText && !window.confirm("Write it again? This replaces the text you have now.")) return;
    setBusy("write");
    const ok = await save();
    if (ok !== true) { toast.error(ok); setBusy(""); return; }
    try {
      const r = (await api.post(`/marketing/posts/${id}/captions/generate`, null, { params: { kind }, silent: true })).data;
      setP(r); setForm((f) => ({ ...f, captions: formOf(r).captions })); delete unsaved.current.captions;
      if (r.note) toast.message(r.note);
    } catch (e) { toast.error(why(e, "Could not write the text")); }
    setBusy("");
  };

  // ---- approval
  const chosen = form && p ? tabs.filter((k) => p.targets?.[k]?.status !== "published") : [];
  const notReady = chosen.filter((k) => conn[k] && !conn[k].ok);
  const missing = !media.length ? (coming.length ? "Wait for the upload to finish" : "Add a reel or photo first")
    : coming.some((j) => j.state !== "failed") ? "Wait for the upload to finish"
      : !chosen.length ? "Pick where to post" : !hasText ? "Write the text first" : "";
  const approve = async (mode, at) => {
    setBusy("approve");
    const ok = await save();
    if (ok !== true) { toast.error(ok); setBusy(""); return; }
    try {
      const r = await api.post(`/marketing/posts/${id}/approve`, mode === "at" ? { when: mode, at: new Date(at).toISOString() } : { when: mode }, { silent: true });
      setP(r.data); setApproving(false); haptic(20); window.scrollTo({ top: 0, behavior: "smooth" });
      toast.success(mode === "now" ? "Approved. Posting now." : "Approved and scheduled.");
    } catch (e) { toast.error(why(e, "Could not approve")); }
    setBusy("");
  };
  const act = async (name, call, done) => {
    setBusy(name);
    try { setP((await call()).data); if (done) toast.success(done); } catch (e) { toast.error(why(e, "That didn't work. Try again.")); }
    setBusy("");
  };
  const remove = async () => {
    if (!window.confirm("Delete this post and its files from the ERP?")) return;
    try {
      unsaved.current = {}; clearTimeout(timer.current);
      uploads.forEach((j) => removeUpload(j.id));
      await api.delete(`/marketing/posts/${id}`);
      nav("/m/marketing", { replace: true });
    } catch (e) { toast.error(why(e, "Could not delete")); }
  };

  const results = p ? ORDER.filter((k) => p.targets?.[k]?.enabled && p.targets[k].status && p.targets[k].status !== "draft") : [];

  return (
    <div className="px-3 pt-2 pb-28" data-testid="m-post">
      <div className="flex items-center gap-1 mb-2">
        <button type="button" aria-label="Back to Marketing" onClick={() => { haptic(); nav("/m/marketing"); }} className="h-11 w-9 -ml-2 flex items-center justify-center text-neutral-700"><ChevronLeft className="h-5 w-5" /></button>
        <h1 className="font-display text-lg font-bold text-neutral-900 flex-1 truncate">{p ? form?.title || "New post" : "Post"}</h1>
        {p ? <Status status={p.status} /> : null}
      </div>
      {error && !p ? <p className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-3 text-sm text-red-800">{error} <button type="button" onClick={load} className="font-semibold underline">Try again</button></p> : null}
      {!p && !error ? <SkeletonList rows={4} tall /> : null}

      {p && form ? (
        <div className="space-y-3">
          {results.length ? (
            <Card title="Where it stands" testid="m-post-results">
              <ul className="divide-y divide-neutral-100 -my-1">
                {results.map((k) => {
                  const t = p.targets[k]; const P = PLATFORM[k]; const m = t.metrics || {};
                  return (
                    <li key={k} className="py-2.5">
                      <div className="flex items-center gap-2 text-sm">
                        <P.icon className="h-4 w-4" style={{ color: P.color }} /><b className="font-semibold text-neutral-900">{P.label}</b>
                        <Status status={t.status} />
                        <span className="ml-auto text-xs text-neutral-500">
                          {t.url ? <a href={t.url} target="_blank" rel="noreferrer" className="font-semibold text-red-600 inline-flex items-center gap-1 py-1">Open <ExternalLink className="h-3.5 w-3.5" /></a>
                            : t.status === "failed" && canApprove ? <button type="button" disabled={!!busy} onClick={() => act("retry", () => api.post(`/marketing/posts/${id}/retry/${k}`), `Trying ${P.label} again`)} className="font-semibold text-red-600 py-1">Try again</button>
                              : t.status === "scheduled" ? when(t.scheduled_for) : when(t.published_at)}
                        </span>
                      </div>
                      {t.error && t.status !== "published" ? <p className={`text-xs mt-1 ${t.status === "failed" ? "text-red-700" : "text-neutral-600"}`}>{t.error}</p> : null}
                      {t.status === "published" && Object.keys(m).length ? <p className="text-xs text-neutral-600 mt-1">{[["views", "views"], ["reach", "reached"], ["likes", "likes"], ["comments", "comments"], ["shares", "shares"]].filter(([x]) => m[x] !== undefined).map(([x, l]) => `${n(m[x])} ${l}`).join(", ")}</p> : null}
                    </li>
                  );
                })}
              </ul>
            </Card>
          ) : null}

          <Card testid="m-post-media">
            {media.length || coming.length ? (
              <div className="flex gap-2.5 overflow-x-auto no-scrollbar -mx-3.5 px-3.5">
                {media.map((m, i) => (
                  <figure key={m.file_id} className={`shrink-0 ${isVid(m) ? "w-40 mx-auto" : "w-36"}`}>
                    <div className="relative">
                      {isVid(m)
                        ? <video src={`${m.url}#t=0.1`} controls playsInline preload="metadata" className="w-full aspect-[9/16] rounded-lg object-contain bg-neutral-900" />
                        : <img src={m.url} alt={`Photo ${i + 1}`} className="w-full h-44 rounded-lg object-cover bg-neutral-100" />}
                      {canChangeFiles ? <button type="button" aria-label="Remove" onClick={() => takeOff(m)} className="absolute top-1.5 right-1.5 h-9 w-9 rounded-full bg-black/65 text-white flex items-center justify-center"><X className="h-4 w-4" /></button> : null}
                    </div>
                    {!isVid(m) && canChangeFiles && media.length > 1 ? (
                      <div className="flex items-center justify-between text-xs text-neutral-600">
                        <button type="button" aria-label="Move earlier" disabled={!i} onClick={() => move(i, -1)} className="h-10 w-10 flex items-center justify-center disabled:opacity-25"><ArrowLeft className="h-4 w-4" /></button>
                        {i + 1} of {media.length}
                        <button type="button" aria-label="Move later" disabled={i === media.length - 1} onClick={() => move(i, 1)} className="h-10 w-10 flex items-center justify-center disabled:opacity-25"><ArrowRight className="h-4 w-4" /></button>
                      </div>
                    ) : null}
                    {!isVid(m) && m.width && m.height && form.platforms.includes("instagram") && (m.width / m.height < 0.795 || m.width / m.height > 1.915)
                      ? <figcaption className="text-xs text-neutral-600 mt-1 leading-snug">Instagram shows this shape with a white border.</figcaption> : null}
                  </figure>
                ))}
                {coming.map((j) => (
                  <figure key={j.id} className={`shrink-0 ${j.isVideo ? "w-40 mx-auto" : "w-36"}`} data-testid="m-uploading">
                    <div className="relative">
                      {j.isVideo
                        ? <video src={`${j.preview}#t=0.1`} controls playsInline preload="metadata" className="w-full aspect-[9/16] rounded-lg object-contain bg-neutral-900" />
                        : <img src={j.preview} alt="" className="w-full h-44 rounded-lg object-cover bg-neutral-100" />}
                      <button type="button" aria-label="Stop this upload" onClick={() => removeUpload(j.id)} className="absolute top-1.5 right-1.5 h-9 w-9 rounded-full bg-black/65 text-white flex items-center justify-center"><X className="h-4 w-4" /></button>
                    </div>
                    <div className="mt-2"><UploadBar job={j} /></div>
                    {j.state === "failed" ? <button type="button" onClick={() => retryUpload(j.id)} className="mt-1.5 text-sm font-semibold text-red-600 inline-flex items-center gap-1 py-1"><RotateCcw className="h-3.5 w-3.5" /> Try again</button> : null}
                  </figure>
                ))}
              </div>
            ) : posted ? <p className="text-sm text-neutral-500">The files were cleared from the ERP after posting. Each platform keeps its own copy.</p> : null}
            {coming.some((j) => ["sending", "waiting", "offline"].includes(j.state)) ? <p className="text-xs text-neutral-600 mt-3">You can fill in the rest while it goes up. Keep the app open until it's sent.</p> : null}
            {canChangeFiles && !hasVideo && photos < 10 ? <div className={media.length || coming.length ? "mt-3" : ""}><PickMedia onFiles={add} only={photos ? ["gallery", "photo"] : undefined} /></div> : null}
          </Card>

          <Card title="What it shows" aside={<span className={`text-xs ${saved === "failed" ? "text-red-700 font-semibold" : "text-neutral-500"}`} aria-live="polite">{{ saving: "Saving…", saved: "Saved", failed: "Not saved yet" }[saved] || ""}</span>}>
            <label htmlFor="mp-title" className="block text-[13px] text-neutral-600 mb-1">Title</label>
            <input id="mp-title" className={`${box} h-11`} value={form.title} disabled={locked} maxLength={200} enterKeyHint="next" onChange={(e) => set("title", e.target.value)} placeholder="Hydraulic fixture for a gearbox housing" />
            <label htmlFor="mp-notes" className="block text-[13px] text-neutral-600 mb-1 mt-3">Details for the text, if you like</label>
            <textarea id="mp-notes" className={`${box} py-2.5 leading-snug`} rows={2} value={form.notes} disabled={locked} onChange={(e) => set("notes", e.target.value)} placeholder="Four swing clamps, one-piece base, 8 parts a loading" />
            <div className="flex flex-wrap gap-2 mt-3" role="group" aria-label="Theme">
              {Object.entries(TOPIC_LABEL).map(([k, l]) => (
                <button key={k} type="button" disabled={locked} aria-pressed={form.topic === k} onClick={() => { haptic(); set("topic", k); }}
                  className={`rounded-full px-3 py-2 text-[13px] font-semibold border ${form.topic === k ? "bg-[#171717] text-white border-[#171717]" : "bg-white text-neutral-700 border-neutral-300"}`}>{l}</button>
              ))}
            </div>
          </Card>

          <Card title="Post to" testid="m-post-platforms">
            <ul className="divide-y divide-neutral-100 -my-1">
              {ORDER.map((k) => {
                const P = PLATFORM[k]; const ok = supports(k, kind); const t = p.targets?.[k] || {}; const c = conn[k];
                const on = form.platforms.includes(k) && ok;
                const note = !ok ? (k === "youtube" ? "Videos only" : "Photos only") : t.status === "published" ? "Already posted" : c && !c.ok ? c.why : "";
                return (
                  <li key={k}>
                    <button type="button" role="switch" aria-checked={on} aria-label={P.label} disabled={locked || !ok || t.status === "published"}
                      onClick={() => { haptic(); set("platforms", on ? form.platforms.filter((x) => x !== k) : [...form.platforms, k]); }}
                      className="w-full flex items-center gap-3 py-2.5 text-left min-h-[48px]">
                      <P.icon className="h-5 w-5 shrink-0" style={{ color: ok ? P.color : "#d4d4d4" }} />
                      <span className="min-w-0 flex-1">
                        <span className={`block text-sm font-semibold ${ok ? "text-neutral-900" : "text-neutral-400"}`}>{P.label}</span>
                        {note ? <span className={`block text-xs mt-0.5 ${ok && c && !c.ok ? "text-amber-800" : "text-neutral-500"}`}>{note}</span> : null}
                      </span>
                      <span className={`h-6 w-10 rounded-full p-0.5 shrink-0 transition-colors ${on ? "bg-red-600" : "bg-neutral-300"} ${ok ? "" : "opacity-40"}`}><span className={`block h-5 w-5 rounded-full bg-white shadow transition-transform ${on ? "translate-x-4" : ""}`} /></span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </Card>

          <Card title="Text for each platform" testid="m-post-text">
            {!locked ? (
              <button type="button" onClick={write} disabled={!!busy || !form.title.trim() || !tabs.length} data-testid="m-post-write"
                className="w-full h-12 rounded-lg border border-neutral-300 text-sm font-semibold text-neutral-900 flex items-center justify-center gap-2 active:bg-neutral-50 disabled:opacity-50">
                {busy === "write" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4 text-red-600" />}
                {busy === "write" ? "Writing…" : hasText ? "Write it again" : "Write the text for me"}
              </button>
            ) : null}
            {!locked && !form.title.trim() ? <p className="text-xs text-neutral-600 mt-2">Give it a title first. The text is written from that.</p> : null}
            {hasText && open ? (
              <>
                <div className="flex gap-1 overflow-x-auto no-scrollbar -mx-3.5 px-3.5 mt-3 border-b border-neutral-200" role="tablist">
                  {tabs.map((k) => {
                    const P = PLATFORM[k];
                    return <button key={k} type="button" role="tab" aria-selected={open === k} onClick={() => { haptic(); setTab(k); }}
                      className={`shrink-0 h-11 px-2.5 -mb-px border-b-2 text-[13px] font-semibold inline-flex items-center gap-1.5 ${open === k ? "border-red-600 text-neutral-900" : "border-transparent text-neutral-500"}`}><P.icon className="h-4 w-4" style={{ color: P.color }} />{P.label}</button>;
                  })}
                </div>
                <div className="mt-3 space-y-3">
                  {(open === "youtube" ? [["youtube_title", "Title", 2], ["youtube_description", "Description", 6], ["youtube_tags", "Tags, with commas between", 2]] : [[open, "", open === "google_business" ? 4 : 9]]).map(([k, l, rows]) => {
                    const v = form.captions[k] || ""; const max = LIMITS[k];
                    return (
                      <div key={k}>
                        {l ? <label htmlFor={`mp-${k}`} className="block text-[13px] text-neutral-600 mb-1">{l}</label> : null}
                        <textarea id={`mp-${k}`} aria-label={l || `${PLATFORM[open].label} text`} rows={rows} value={v} disabled={locked} onChange={(e) => setCaption(k, e.target.value)} className={`${box} py-2.5 leading-relaxed`} />
                        {max ? <div className={`text-xs text-right mt-0.5 ${v.length > max ? "text-red-700 font-semibold" : "text-neutral-500"}`}>{v.length} of {max}</div> : null}
                      </div>
                    );
                  })}
                </div>
              </>
            ) : null}
          </Card>

          {!locked && !posted ? <button type="button" onClick={remove} className="mx-auto flex items-center gap-1.5 text-sm font-semibold text-neutral-600 py-3 px-4"><Trash2 className="h-4 w-4" /> Delete this post</button> : null}
        </div>
      ) : null}

      {p && form && (locked || chosen.length || !posted) ? (
        <div className="fixed bottom-0 inset-x-0 z-40 max-w-xl mx-auto bg-white border-t border-neutral-200 px-3 pt-2.5 pb-[max(0.75rem,env(safe-area-inset-bottom))]" data-testid="m-post-bar">
          {locked ? (
            canApprove ? <button type="button" disabled={!!busy} onClick={() => act("cancel", () => api.post(`/marketing/posts/${id}/cancel`), "Cancelled. The post is a draft again.")} className="w-full h-12 rounded-lg border border-neutral-300 text-sm font-semibold text-neutral-900 flex items-center justify-center gap-2 disabled:opacity-50"><Clock className="h-4 w-4" /> Cancel schedule</button>
              : <p className="text-sm text-center text-neutral-700 py-2">Approved by {p.approved_by}.</p>
          ) : canApprove ? (
            <button type="button" disabled={!!missing || !!busy} onClick={() => { haptic(); setApproving(true); }} data-testid="m-post-approve"
              className={mainButton(!missing && !busy)}>
              {missing || <><Send className="h-4 w-4" /> Approve and post</>}
            </button>
          ) : <p className="text-sm text-center text-neutral-700 py-2">{missing || "Saved. An admin approves it before it goes out."}</p>}
        </div>
      ) : null}

      <ApproveSheet open={approving} onOpenChange={setApproving} chosen={chosen} notReady={notReady} conn={conn} busy={busy === "approve"} onApprove={approve} />
    </div>
  );
}

function ApproveSheet({ open, onOpenChange, chosen, notReady, conn, busy, onApprove }) {
  const [mode, setMode] = useState("slots");
  const [at, setAt] = useState("");
  const stopped = notReady.length > 0 || (mode === "at" && !at);
  const names = chosen.map((k) => PLATFORM[k].label);
  const where = names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}` : names[0];
  const time = mode === "now" ? "right away" : mode === "at" ? (at ? `on ${when(new Date(at).toISOString())}` : "at the time you pick") : "each at its next best time";
  return (
    <Sheet
      open={open} onOpenChange={onOpenChange} title="Approve and post" subtitle="It goes out publicly, and can then only be removed on each platform."
      footer={(
        <button type="button" disabled={busy || stopped} onClick={() => onApprove(mode, at)} data-testid="m-post-yes"
          className={mainButton(!stopped)}>
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />} {mode === "now" ? "Yes, post it now" : "Yes, schedule it"}
        </button>
      )}
    >
      {notReady.length ? (
        <div className="rounded-xl border border-amber-300 bg-amber-50 px-3.5 py-3 text-sm text-amber-900 mb-3 space-y-1.5">
          {notReady.map((k) => <p key={k}><b>{PLATFORM[k].label}:</b> {conn[k].why}</p>)}
          <p>Switch {notReady.length > 1 ? "them" : "it"} off under Post to, and the rest can go.</p>
        </div>
      ) : null}
      <div className="bg-white rounded-xl border border-neutral-200 divide-y divide-neutral-100" role="radiogroup" aria-label="When to post">
        {[["slots", "Best time for each platform", "From your posting plan"], ["now", "Now", ""], ["at", "A time I choose", ""]].map(([k, l, s]) => (
          <div key={k} className="px-3.5">
            <label className="flex items-center gap-3 min-h-[52px] text-sm font-semibold text-neutral-900">
              <input type="radio" name="when" className="accent-red-600 h-5 w-5" checked={mode === k} onChange={() => { haptic(); setMode(k); }} />
              <span>{l}{s ? <span className="block text-xs font-normal text-neutral-600">{s}</span> : null}</span>
            </label>
            {k === "at" && mode === "at" ? <input type="datetime-local" aria-label="Date and time" value={at} onChange={(e) => setAt(e.target.value)} className={`${box} h-11 mb-3`} /> : null}
          </div>
        ))}
      </div>
      <p className="text-sm text-neutral-700 mt-3">Goes to {where}, {time}.</p>
    </Sheet>
  );
}
