import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import api from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { toast } from "sonner";
import { PageHeader, Card, Empty } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Label } from "@/components/ui/label";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import {
  Plus, Upload, Link2, Trash2, ChevronLeft, ChevronRight, Sparkles, Save, Send, X, RefreshCw,
  Facebook, Instagram, Linkedin, Youtube, MapPin, Film, Image as ImageIcon, Images, ExternalLink,
  CheckCircle2, Clock, AlertTriangle, CircleDashed, Loader2,
} from "lucide-react";

// Marketing > Posts. One video, photo or carousel goes in; the text is written for each platform;
// an admin approves it here; the server posts it to every ticked platform at the chosen time and
// reads the results back. See backend/social_publish.py for how each platform is reached.

const PLATFORM = {
  instagram: { label: "Instagram", icon: Instagram, color: "#C13584" },
  facebook: { label: "Facebook", icon: Facebook, color: "#1877F2" },
  linkedin: { label: "LinkedIn", icon: Linkedin, color: "#0A66C2" },
  youtube: { label: "YouTube", icon: Youtube, color: "#FF0000" },
  google_business: { label: "Google Business", icon: MapPin, color: "#34A853" },
};
const ORDER = ["instagram", "facebook", "linkedin", "youtube", "google_business"];
const TOPIC_LABEL = { fixtures: "Jigs and fixtures", machining: "Machining", industries: "Industries served" };
const KIND = { video: { label: "Video", icon: Film }, image: { label: "Photo", icon: ImageIcon }, carousel: { label: "Carousel", icon: Images } };

const STATUS = {
  draft: { label: "Draft", cls: "text-slate-500", icon: CircleDashed },
  scheduled: { label: "Scheduled", cls: "text-sky-700", icon: Clock },
  publishing: { label: "Posting", cls: "text-amber-700", icon: Loader2 },
  processing: { label: "Processing", cls: "text-amber-700", icon: Loader2 },
  published: { label: "Posted", cls: "text-emerald-700", icon: CheckCircle2 },
  partly_published: { label: "Partly posted", cls: "text-amber-700", icon: AlertTriangle },
  failed: { label: "Failed", cls: "text-red-700", icon: AlertTriangle },
  cancelled: { label: "Cancelled", cls: "text-slate-500", icon: X },
};

const n = (v) => (v === null || v === undefined ? "—" : new Intl.NumberFormat("en-IN").format(Math.round(v)));
const when = (iso) => (iso ? new Date(iso).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "");

function supports(platform, kind) {
  if (platform === "youtube") return kind === "video";
  if (platform === "google_business") return kind === "image" || kind === "carousel";
  return true;
}

const LIMITS = { instagram: 2200, facebook: 5000, linkedin: 3000, google_business: 1500, youtube_title: 100, youtube_description: 5000 };

function StatusLabel({ status }) {
  const s = STATUS[status] || STATUS.draft;
  const Icon = s.icon;
  return (
    <span className={`inline-flex items-center gap-1 text-xs font-medium ${s.cls}`}>
      <Icon className={`w-3.5 h-3.5 ${status === "publishing" || status === "processing" ? "animate-spin" : ""}`} />
      {s.label}
    </span>
  );
}

function PlatformDots({ targets }) {
  return (
    <span className="inline-flex gap-1.5">
      {ORDER.filter((p) => targets?.[p]?.enabled).map((p) => {
        const P = PLATFORM[p];
        const st = targets[p].status || "draft";
        const tone = st === "published" ? "opacity-100" : st === "failed" ? "opacity-100" : "opacity-40";
        return (
          <span key={p} title={`${P.label}: ${(STATUS[st] || STATUS.draft).label}`} className={`relative ${tone}`}>
            <P.icon className="w-4 h-4" style={{ color: P.color }} />
            {st === "failed" ? <span className="absolute -top-0.5 -right-0.5 w-1.5 h-1.5 rounded-full bg-red-600" /> : null}
          </span>
        );
      })}
    </span>
  );
}

function Thumb({ post, size = "w-14 h-14" }) {
  const m = (post.media || []).find((x) => !x.removed);
  if (!m) return <div className={`${size} rounded-sm bg-slate-100 shrink-0`} />;
  if ((m.mime || "").startsWith("video/")) {
    return <video src={m.url} className={`${size} rounded-sm object-cover bg-slate-900 shrink-0`} muted preload="metadata" />;
  }
  return <img src={m.url} alt="" className={`${size} rounded-sm object-cover bg-slate-100 shrink-0`} loading="lazy" />;
}

export default function MarketingPosts() {
  const { user } = useAuth();
  const [data, setData] = useState(null);
  const [openId, setOpenId] = useState(null);
  const [filter, setFilter] = useState("");

  const load = useCallback(async (silent = false) => {
    try {
      const r = await api.get("/marketing/posts", { silent });
      setData(r.data);
    } catch (e) {
      if (!silent) setData((d) => d || { error: e?.response?.data?.detail || "Could not load posts" });
    }
  }, []);
  useEffect(() => { load(); }, [load]);
  // While something is scheduled or posting, check again every 20 seconds.
  useEffect(() => {
    const busy = (data?.posts || []).some((p) => ["scheduled", "publishing", "partly_published"].includes(p.status));
    if (!busy) return undefined;
    const t = setInterval(() => { if (!document.hidden) load(true); }, 20000);
    return () => clearInterval(t);
  }, [data, load]);

  const create = async () => {
    try {
      const r = await api.post("/marketing/posts", { title: "" });
      await load(true);
      setOpenId(r.data.id);
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not start a post"); }
  };

  const posts = (data?.posts || []).filter((p) => !filter || p.status === filter);
  const conn = data?.connections || {};
  const waiting = (data?.posts || []).filter((p) => p.status === "draft" && p.captions && Object.keys(p.captions).length && (p.media || []).length).length;

  return (
    <div data-testid="marketing-posts">
      <PageHeader
        overline="Marketing"
        title="Posts"
        subtitle="Add a video or photos, check the text for each platform, and approve. The ERP then posts it everywhere at the time you pick."
        actions={
          <>
            <Button variant="outline" className="rounded-sm" onClick={() => load()}><RefreshCw className="w-4 h-4 mr-1.5" /> Refresh</Button>
            <Button className="rounded-sm bg-red-600 hover:bg-red-700" onClick={create} data-testid="post-new"><Plus className="w-4 h-4 mr-1.5" /> New post</Button>
          </>
        }
      />

      <Card className="mb-4 px-4 py-3 flex flex-wrap items-center gap-x-5 gap-y-2">
        <span className="text-sm text-slate-500">Posting to</span>
        {ORDER.map((p) => {
          const P = PLATFORM[p];
          const c = conn[p];
          return (
            <span key={p} className="inline-flex items-center gap-1.5 text-sm" title={c?.ok ? `Ready, through ${c.route === "meta" ? "Meta" : "Windsor.ai"}` : c?.why}>
              <P.icon className="w-4 h-4" style={{ color: P.color }} />
              <span className={c?.ok ? "text-slate-800" : "text-slate-400"}>{P.label}</span>
              {c && !c.ok ? <AlertTriangle className="w-3.5 h-3.5 text-amber-600" /> : null}
            </span>
          );
        })}
        {user?.role === "admin" && ORDER.some((p) => conn[p] && !conn[p].ok) ? (
          <Link to="/app/settings?tab=social" className="ml-auto text-sm text-red-700 hover:underline">Finish setup in Settings</Link>
        ) : null}
      </Card>

      {data?.can_approve && waiting ? (
        <p className="mb-4 text-sm text-slate-700 bg-amber-50 border-l-2 border-amber-400 px-3 py-2">
          {waiting === 1 ? "1 post is ready for your approval." : `${waiting} posts are ready for your approval.`}
        </p>
      ) : null}

      <div className="flex gap-1 mb-3 text-sm">
        {[["", "All"], ["draft", "Drafts"], ["scheduled", "Scheduled"], ["published", "Posted"], ["failed", "Failed"]].map(([k, label]) => (
          <button key={k || "all"} type="button" onClick={() => setFilter(k)}
            className={`px-2.5 py-1 rounded-sm ${filter === k ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-100"}`}>{label}</button>
        ))}
      </div>

      <Card>
        {data?.error ? <div className="px-4 py-6 text-sm text-red-700">{data.error}</div> : null}
        {!data ? <Empty label="Loading…" /> : posts.length ? (
          <ul>
            {posts.map((p) => {
              const K = KIND[p.kind] || KIND.image;
              const next = ORDER.map((k) => p.targets?.[k]).filter((t) => t?.enabled && t.status === "scheduled").map((t) => t.scheduled_for).sort()[0];
              return (
                <li key={p.id}>
                  <button type="button" onClick={() => setOpenId(p.id)} className="w-full text-left flex items-center gap-3 px-4 py-3 border-t border-slate-100 first:border-t-0 hover:bg-slate-50" data-testid="post-row">
                    <Thumb post={p} />
                    <div className="min-w-0 flex-1">
                      <div className="text-sm font-medium text-slate-900 truncate">{p.title}</div>
                      <div className="text-xs text-slate-500 mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
                        <span className="inline-flex items-center gap-1"><K.icon className="w-3.5 h-3.5" />{K.label}</span>
                        <span>{TOPIC_LABEL[p.topic] || p.topic}</span>
                        <span>by {p.created_by}</span>
                        {next ? <span>next {when(next)}</span> : null}
                      </div>
                    </div>
                    <PlatformDots targets={p.targets} />
                    <div className="w-28 text-right"><StatusLabel status={p.status} /></div>
                  </button>
                </li>
              );
            })}
          </ul>
        ) : (
          <Empty label={filter ? "No posts here." : "No posts yet. Press New post and add a video or photos."} />
        )}
      </Card>

      {openId ? (
        <PostEditor id={openId} canApprove={!!data?.can_approve} connections={conn}
          onClose={() => { setOpenId(null); load(true); }} onChanged={() => load(true)} />
      ) : null}
    </div>
  );
}

function PostEditor({ id, canApprove, connections, onClose, onChanged }) {
  const [p, setP] = useState(null);
  const [form, setForm] = useState({ title: "", notes: "", topic: "machining", captions: {}, platforms: [] });
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState("");
  const [tab, setTab] = useState("instagram");
  const [link, setLink] = useState("");
  const [when_, setWhen] = useState("slots");
  const [at, setAt] = useState("");
  const [confirm, setConfirm] = useState(false);
  const fileRef = useRef(null);

  const take = (d) => {
    setP(d);
    setForm({
      title: d.title || "", notes: d.notes || "", topic: d.topic || "machining",
      captions: { ...(d.captions || {}), youtube_tags: (d.captions?.youtube_tags || []).join(", ") },
      platforms: ORDER.filter((k) => d.targets?.[k]?.enabled),
    });
    setDirty(false);
  };
  const load = useCallback(async () => {
    try { take((await api.get(`/marketing/posts/${id}`)).data); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not open the post"); onClose(); }
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load(); }, [load]);

  const locked = p && ORDER.some((k) => p.targets?.[k]?.enabled && ["scheduled", "publishing", "processing"].includes(p.targets[k].status));
  const kind = p?.kind || "image";
  const media = (p?.media || []).filter((m) => !m.removed);
  const anyPosted = p && ORDER.some((k) => p.targets?.[k]?.status === "published");

  const set = (k, v) => { setForm((f) => ({ ...f, [k]: v })); setDirty(true); };
  const setCap = (k, v) => { setForm((f) => ({ ...f, captions: { ...f.captions, [k]: v } })); setDirty(true); };
  const togglePlatform = (k) => set("platforms", form.platforms.includes(k) ? form.platforms.filter((x) => x !== k) : [...form.platforms, k]);

  const save = async (quiet = false) => {
    setBusy("save");
    try {
      const r = await api.put(`/marketing/posts/${id}`, {
        title: form.title, notes: form.notes, topic: form.topic, platforms: form.platforms, captions: form.captions,
      });
      take(r.data); onChanged();
      if (!quiet) toast.success("Saved");
      return true;
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not save"); return false; }
    finally { setBusy(""); }
  };

  const upload = async (files) => {
    if (!files?.length) return;
    if (dirty && !(await save(true))) return;
    for (const f of files) {
      setBusy("upload");
      const fd = new FormData();
      fd.append("file", f);
      const tid = toast.loading(`Uploading ${f.name}…`);
      try {
        const r = await api.post(`/marketing/posts/${id}/media`, fd, { headers: { "Content-Type": "multipart/form-data" } });
        take(r.data);
      } catch (e) { toast.error(e?.response?.data?.detail || `Could not upload ${f.name}`); }
      finally { toast.dismiss(tid); setBusy(""); }
    }
    onChanged();
  };

  const addLink = async () => {
    if (!link.trim()) return;
    setBusy("link");
    const tid = toast.loading("Downloading the file…");
    try { const r = await api.post(`/marketing/posts/${id}/media-from-link`, { url: link.trim() }); take(r.data); setLink(""); onChanged(); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not download that file"); }
    finally { toast.dismiss(tid); setBusy(""); }
  };

  const removeMedia = async (fid) => {
    try { const r = await api.delete(`/marketing/posts/${id}/media/${fid}`); take(r.data); onChanged(); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not remove it"); }
  };
  const move = async (i, d) => {
    const ids = media.map((m) => m.file_id);
    const j = i + d;
    if (j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    try { const r = await api.put(`/marketing/posts/${id}/media-order`, { order: ids }); take(r.data); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not reorder"); }
  };

  const write = async () => {
    if (dirty && !(await save(true))) return;
    setBusy("write");
    try {
      const r = await api.post(`/marketing/posts/${id}/captions/generate`);
      take(r.data); onChanged();
      if (r.data.note) toast.message(r.data.note); else toast.success("Text written for each platform. Check it before approving.");
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not write the text"); }
    finally { setBusy(""); }
  };

  const chosen = form.platforms.filter((k) => supports(k, kind) && p?.targets?.[k]?.status !== "published");

  const approve = async () => {
    if (dirty && !(await save(true))) return;
    setBusy("approve");
    try {
      const body = { when: when_ };
      if (when_ === "at") body.at = at ? new Date(at).toISOString() : "";
      const r = await api.post(`/marketing/posts/${id}/approve`, body);
      take(r.data); onChanged(); setConfirm(false);
      toast.success(when_ === "now" ? "Approved. Posting now." : "Approved and scheduled.");
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not approve"); setConfirm(false); }
    finally { setBusy(""); }
  };
  const cancel = async () => {
    setBusy("cancel");
    try { const r = await api.post(`/marketing/posts/${id}/cancel`); take(r.data); onChanged(); toast.success("Schedule cancelled. The post is a draft again."); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not cancel"); }
    finally { setBusy(""); }
  };
  const retry = async (k) => {
    try { const r = await api.post(`/marketing/posts/${id}/retry/${k}`); take(r.data); onChanged(); toast.success(`Trying ${PLATFORM[k].label} again`); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not retry"); }
  };
  const remove = async () => {
    if (!window.confirm("Delete this post and its files from the ERP?")) return;
    try { await api.delete(`/marketing/posts/${id}`); toast.success("Post deleted"); onClose(); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not delete"); }
  };

  const captionTabs = useMemo(() => ORDER.filter((k) => form.platforms.includes(k) && supports(k, kind)), [form.platforms, kind]);
  useEffect(() => { if (captionTabs.length && !captionTabs.includes(tab)) setTab(captionTabs[0]); }, [captionTabs, tab]);
  const hasCaptions = Object.keys(p?.captions || {}).length > 0;

  return (
    <Dialog open onOpenChange={(o) => { if (!o) { if (dirty && !window.confirm("Close without saving your changes?")) return; onClose(); } }}>
      <DialogContent className="max-w-5xl max-h-[92vh] overflow-y-auto rounded-sm p-0" data-testid="post-editor">
        <DialogHeader className="px-5 pt-5 pb-3 border-b border-slate-100">
          <DialogTitle className="font-display text-lg flex items-center gap-3">
            {p ? <StatusLabel status={p.status} /> : null}
            <span className="truncate">{form.title || "New post"}</span>
          </DialogTitle>
        </DialogHeader>
        {!p ? <Empty label="Loading…" /> : (
          <div className="grid lg:grid-cols-5 gap-0">
            {/* Left: what the post is */}
            <div className="lg:col-span-2 p-5 space-y-4 border-b lg:border-b-0 lg:border-r border-slate-100">
              <div>
                <Label className="text-sm text-slate-700">Title</Label>
                <Input className="mt-1 rounded-sm" value={form.title} disabled={locked} onChange={(e) => set("title", e.target.value)} placeholder="Hydraulic fixture parts, episode 3" />
              </div>
              <div>
                <Label className="text-sm text-slate-700">What it shows</Label>
                <Textarea className="mt-1 rounded-sm" rows={4} value={form.notes} disabled={locked} onChange={(e) => set("notes", e.target.value)}
                  placeholder="The five main parts: power pack, swing clamp, work support, manifold, pressure gauge." />
                <p className="text-xs text-slate-500 mt-1">The text for each platform is written from the title and this note.</p>
              </div>
              <div>
                <Label className="text-sm text-slate-700">Theme</Label>
                <select className="mt-1 w-full h-9 rounded-sm border border-slate-300 bg-white px-2 text-sm" value={form.topic} disabled={locked} onChange={(e) => set("topic", e.target.value)}>
                  {Object.entries(TOPIC_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
              </div>

              <div>
                <div className="flex items-baseline justify-between">
                  <Label className="text-sm text-slate-700">Video or photos</Label>
                  <span className="text-xs text-slate-500">{(KIND[kind] || KIND.image).label}{media.length > 1 ? `, ${media.length} files` : ""}</span>
                </div>
                <div className="mt-2 grid grid-cols-3 gap-2">
                  {media.map((m, i) => (
                    <div key={m.file_id} className={`relative group ${(m.mime || "").startsWith("video/") ? "col-span-3 max-w-[220px]" : ""}`}>
                      {(m.mime || "").startsWith("video/") ? (
                        <video src={m.url} controls className="w-full aspect-[9/16] object-cover rounded-sm bg-slate-900" />
                      ) : (
                        <img src={m.url} alt="" className="w-full aspect-square object-cover rounded-sm bg-slate-100" />
                      )}
                      {!locked && !anyPosted ? (
                        <div className="absolute top-1 right-1 flex gap-1 opacity-0 group-hover:opacity-100 focus-within:opacity-100">
                          {media.length > 1 ? (
                            <>
                              <button type="button" onClick={() => move(i, -1)} className="bg-white/90 rounded-sm p-0.5" aria-label="Move earlier"><ChevronLeft className="w-4 h-4" /></button>
                              <button type="button" onClick={() => move(i, 1)} className="bg-white/90 rounded-sm p-0.5" aria-label="Move later"><ChevronRight className="w-4 h-4" /></button>
                            </>
                          ) : null}
                          <button type="button" onClick={() => removeMedia(m.file_id)} className="bg-white/90 rounded-sm p-0.5 text-red-700" aria-label="Remove"><Trash2 className="w-4 h-4" /></button>
                        </div>
                      ) : null}
                      {m.width && m.height && (m.width / m.height < 0.8 || m.width / m.height > 1.91) && !(m.mime || "").startsWith("video/") ? (
                        <p className="text-[11px] text-amber-700 mt-0.5">Instagram crops photos outside 4:5 to 1.91:1</p>
                      ) : null}
                    </div>
                  ))}
                </div>
                {!locked && !anyPosted ? (
                  <div className="mt-2 space-y-2">
                    <input ref={fileRef} type="file" className="hidden" multiple accept="video/mp4,video/quicktime,image/jpeg,image/png"
                      onChange={(e) => { const fs = Array.from(e.target.files || []); e.target.value = ""; upload(fs); }} />
                    <Button variant="outline" className="rounded-sm w-full" disabled={!!busy} onClick={() => fileRef.current?.click()}>
                      <Upload className="w-4 h-4 mr-1.5" /> Add video or photos
                    </Button>
                    <div className="flex gap-2">
                      <Input className="rounded-sm" value={link} onChange={(e) => setLink(e.target.value)} placeholder="or paste a download link (https)" />
                      <Button variant="outline" className="rounded-sm" disabled={!link.trim() || !!busy} onClick={addLink}><Link2 className="w-4 h-4" /></Button>
                    </div>
                    <p className="text-xs text-slate-500">One video (MP4 or MOV, vertical 9:16 for reels and Shorts), or up to 10 photos for a carousel.</p>
                  </div>
                ) : null}
              </div>

              <div>
                <Label className="text-sm text-slate-700">Post to</Label>
                <ul className="mt-1.5 space-y-1">
                  {ORDER.map((k) => {
                    const P = PLATFORM[k];
                    const ok = supports(k, kind);
                    const c = connections?.[k];
                    const t = p.targets?.[k] || {};
                    return (
                      <li key={k} className="flex items-center gap-2 text-sm">
                        <input type="checkbox" className="accent-red-600" checked={form.platforms.includes(k)} disabled={locked || !ok || t.status === "published"}
                          onChange={() => togglePlatform(k)} id={`pf-${k}`} />
                        <label htmlFor={`pf-${k}`} className={`inline-flex items-center gap-1.5 ${ok ? "text-slate-800" : "text-slate-400"}`}>
                          <P.icon className="w-4 h-4" style={{ color: P.color }} /> {P.label}
                        </label>
                        <span className="text-xs text-slate-500 ml-auto text-right">
                          {!ok ? (k === "youtube" ? "videos only" : "photos only") : c && !c.ok ? <span className="text-amber-700" title={c.why}>not set up</span> : null}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              </div>
            </div>

            {/* Right: the text, then approval and results */}
            <div className="lg:col-span-3 p-5 space-y-4">
              <div className="flex items-center justify-between gap-3">
                <h3 className="text-[15px] font-semibold text-slate-900">Text for each platform</h3>
                {!locked ? (
                  <Button variant="outline" className="rounded-sm" disabled={!!busy || !form.title.trim()} onClick={write} data-testid="post-write">
                    {busy === "write" ? <Loader2 className="w-4 h-4 mr-1.5 animate-spin" /> : <Sparkles className="w-4 h-4 mr-1.5" />}
                    {hasCaptions ? "Write again" : "Write the text"}
                  </Button>
                ) : null}
              </div>
              {!hasCaptions && !Object.keys(form.captions || {}).some((k) => form.captions[k]) ? (
                <p className="text-sm text-slate-500">Press Write the text and the ERP drafts a caption, hashtags and details for every ticked platform. You can change any of it.</p>
              ) : (
                <>
                  <div className="flex gap-1 border-b border-slate-200">
                    {captionTabs.map((k) => {
                      const P = PLATFORM[k];
                      return (
                        <button key={k} type="button" onClick={() => setTab(k)}
                          className={`inline-flex items-center gap-1.5 px-3 py-2 text-sm -mb-px border-b-2 ${tab === k ? "border-slate-900 text-slate-900" : "border-transparent text-slate-500 hover:text-slate-800"}`}>
                          <P.icon className="w-4 h-4" style={{ color: P.color }} /> {P.label}
                        </button>
                      );
                    })}
                  </div>
                  {tab === "youtube" ? (
                    <div className="space-y-3">
                      <CapField label="Title" value={form.captions.youtube_title || ""} limit={LIMITS.youtube_title} disabled={locked} onChange={(v) => setCap("youtube_title", v)} single />
                      <CapField label="Description" value={form.captions.youtube_description || ""} limit={LIMITS.youtube_description} disabled={locked} onChange={(v) => setCap("youtube_description", v)} rows={6} />
                      <CapField label="Tags, separated by commas" value={form.captions.youtube_tags || ""} disabled={locked} onChange={(v) => setCap("youtube_tags", v)} single />
                    </div>
                  ) : captionTabs.includes(tab) ? (
                    <CapField value={form.captions[tab] || ""} limit={LIMITS[tab]} disabled={locked} onChange={(v) => setCap(tab, v)} rows={tab === "google_business" ? 4 : 11} />
                  ) : <p className="text-sm text-slate-500">Tick a platform on the left.</p>}
                </>
              )}

              {!locked ? (
                <div className="flex gap-2">
                  <Button variant="outline" className="rounded-sm" disabled={!dirty || !!busy} onClick={() => save()}><Save className="w-4 h-4 mr-1.5" /> Save changes</Button>
                  {!anyPosted ? <Button variant="ghost" className="rounded-sm text-slate-500 ml-auto" onClick={remove}><Trash2 className="w-4 h-4 mr-1.5" /> Delete post</Button> : null}
                </div>
              ) : null}

              <Results p={p} canApprove={canApprove} onRetry={retry} />

              {canApprove && !locked && chosen.length ? (
                <div className="rounded-sm border border-slate-200 p-4 space-y-3" data-testid="post-approve-box">
                  <h3 className="text-[15px] font-semibold text-slate-900">Approve and post</h3>
                  <div className="space-y-1.5 text-sm">
                    {[["slots", "Each platform at its best time (from the posting plan)"], ["now", "Post now"], ["at", "At a time I choose"]].map(([k, label]) => (
                      <label key={k} className="flex items-center gap-2">
                        <input type="radio" name="when" className="accent-red-600" checked={when_ === k} onChange={() => { setWhen(k); setConfirm(false); }} />
                        {label}
                      </label>
                    ))}
                    {when_ === "at" ? <Input type="datetime-local" className="rounded-sm w-64 mt-1" value={at} onChange={(e) => setAt(e.target.value)} /> : null}
                  </div>
                  {!confirm ? (
                    <Button className="rounded-sm bg-red-600 hover:bg-red-700" disabled={!!busy || !media.length || !hasCaptions} onClick={() => setConfirm(true)} data-testid="post-approve">
                      <Send className="w-4 h-4 mr-1.5" /> Approve
                    </Button>
                  ) : (
                    <div className="space-y-2">
                      <p className="text-sm text-slate-700">This posts publicly to {chosen.map((k) => PLATFORM[k].label).join(", ")}{when_ === "now" ? " right away" : when_ === "at" && at ? ` on ${when(new Date(at).toISOString())}` : " at each platform's next slot"}. A post can only be removed on the platform itself once it's out.</p>
                      <div className="flex gap-2">
                        <Button className="rounded-sm bg-red-600 hover:bg-red-700" disabled={!!busy} onClick={approve} data-testid="post-approve-confirm">
                          {busy === "approve" ? <Loader2 className="w-4 h-4 mr-1.5 animate-spin" /> : <Send className="w-4 h-4 mr-1.5" />} Yes, post it
                        </Button>
                        <Button variant="outline" className="rounded-sm" onClick={() => setConfirm(false)}>Not yet</Button>
                      </div>
                    </div>
                  )}
                  {!hasCaptions ? <p className="text-xs text-slate-500">Write the text first.</p> : null}
                </div>
              ) : null}
              {!canApprove && !locked && hasCaptions && media.length && !anyPosted ? (
                <p className="text-sm text-slate-600 bg-slate-50 border-l-2 border-slate-300 px-3 py-2">Ready for an admin to approve. Nothing is posted until then.</p>
              ) : null}
              {canApprove && locked ? (
                <Button variant="outline" className="rounded-sm" disabled={!!busy} onClick={cancel}><X className="w-4 h-4 mr-1.5" /> Cancel schedule</Button>
              ) : null}
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

function CapField({ label, value, onChange, limit, disabled, rows = 8, single }) {
  const over = limit && value.length > limit;
  return (
    <div>
      {label ? <Label className="text-sm text-slate-700">{label}</Label> : null}
      {single ? (
        <Input className="mt-1 rounded-sm" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)} />
      ) : (
        <Textarea className="mt-1 rounded-sm text-sm leading-relaxed" rows={rows} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)} />
      )}
      {limit ? <div className={`text-xs mt-1 text-right ${over ? "text-red-700" : "text-slate-400"}`}>{value.length} / {limit}</div> : null}
    </div>
  );
}

function Results({ p, canApprove, onRetry }) {
  const rows = ORDER.filter((k) => p.targets?.[k]?.enabled && p.targets[k].status && p.targets[k].status !== "draft");
  if (!rows.length) return null;
  return (
    <div className="rounded-sm border border-slate-200">
      <div className="px-4 py-2.5 text-[15px] font-semibold text-slate-900 border-b border-slate-100">Where it stands</div>
      <ul>
        {rows.map((k) => {
          const t = p.targets[k];
          const P = PLATFORM[k];
          const m = t.metrics || {};
          return (
            <li key={k} className="px-4 py-2.5 border-t border-slate-100 first:border-t-0 text-sm">
              <div className="flex items-center gap-2">
                <P.icon className="w-4 h-4" style={{ color: P.color }} />
                <span className="font-medium text-slate-800">{P.label}</span>
                <StatusLabel status={t.status} />
                <span className="text-xs text-slate-500">
                  {t.status === "scheduled" ? when(t.scheduled_for) : t.status === "published" ? when(t.published_at) : ""}
                </span>
                {t.url ? <a href={t.url} target="_blank" rel="noreferrer" className="ml-auto text-xs text-red-700 hover:underline inline-flex items-center gap-1">Open <ExternalLink className="w-3 h-3" /></a> : null}
                {t.status === "failed" && canApprove ? <Button size="sm" variant="outline" className="ml-auto h-7 rounded-sm" onClick={() => onRetry(k)}>Try again</Button> : null}
              </div>
              {t.error && t.status !== "published" ? <div className={`text-xs mt-1 ${t.status === "failed" ? "text-red-700" : "text-slate-500"}`}>{t.error}</div> : null}
              {t.status === "published" && Object.keys(m).length ? (
                <div className="text-xs text-slate-600 mt-1 flex flex-wrap gap-x-4">
                  {m.views !== undefined ? <span>{n(m.views)} views</span> : null}
                  {m.impressions !== undefined ? <span>{n(m.impressions)} impressions</span> : null}
                  {m.reach !== undefined ? <span>{n(m.reach)} reached</span> : null}
                  <span>{n(m.likes || 0)} likes</span>
                  <span>{n(m.comments || 0)} comments</span>
                  {m.shares !== undefined ? <span>{n(m.shares)} shares</span> : null}
                  {m.saves !== undefined ? <span>{n(m.saves)} saves</span> : null}
                </div>
              ) : t.status === "published" ? <div className="text-xs text-slate-400 mt-1">Results appear within a few hours.</div> : null}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
