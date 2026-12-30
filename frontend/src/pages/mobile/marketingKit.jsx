import { useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { Camera, ChevronRight, Film, Images, Loader2, Video } from "lucide-react";
import api from "@/lib/api";
import { KIND, ORDER, PLATFORM, STATUS, n, supports, when } from "@/lib/socialPosts";
import { addUploads, pickable, uploadLabel } from "@/lib/mediaUpload";
import { haptic } from "./mobileKit";

// Pieces the three phone Marketing screens share.

const SOURCES = [
  { key: "gallery", label: "From gallery", icon: Images, accept: "video/*,image/*", multiple: true },
  { key: "record", label: "Record a reel", icon: Video, accept: "video/*", capture: "environment" },
  { key: "photo", label: "Take a photo", icon: Camera, accept: "image/*", capture: "environment" },
];

/** The three ways in: the phone's gallery, its video camera and its photo camera. */
export function PickMedia({ onFiles, busy, dark = false, only }) {
  const refs = useRef({});
  return (
    <div className={`grid gap-2 ${only?.length === 2 ? "grid-cols-2" : "grid-cols-3"}`}>
      {SOURCES.filter((s) => !only || only.includes(s.key)).map((s) => (
        <button
          key={s.key} type="button" disabled={busy} data-testid={`pick-${s.key}`}
          onClick={() => { haptic(); refs.current[s.key]?.click(); }}
          className={`rounded-xl min-h-[84px] px-1 py-3 flex flex-col items-center justify-center gap-2 text-[13px] font-semibold leading-tight active:scale-[0.97] transition-transform disabled:opacity-50 ${
            dark ? (s.key === "gallery" ? "bg-red-600 text-white" : "bg-white/10 text-white") : "bg-neutral-100 text-neutral-800"}`}
        >
          {busy ? <Loader2 className="h-6 w-6 animate-spin" /> : <s.icon className="h-6 w-6" />}
          {s.label}
          <input
            ref={(el) => { refs.current[s.key] = el; }} type="file" accept={s.accept} capture={s.capture} multiple={s.multiple}
            className="hidden" aria-label={s.label} onClick={(e) => e.stopPropagation()}
            onChange={(e) => { const fs = Array.from(e.target.files || []); e.target.value = ""; if (fs.length) onFiles(fs); }}
          />
        </button>
      ))}
    </div>
  );
}

/** Makes a draft, starts sending the files and opens the post. Nothing is published by this. */
export function useNewPost() {
  const nav = useNavigate();
  const [busy, setBusy] = useState(false);
  const start = async (files) => {
    const { take, note } = pickable(files);
    if (note) toast.message(note);
    if (!take.length) return;
    setBusy(true);
    try {
      const { data } = await api.post("/marketing/posts", { title: "" }, { silent: true });
      addUploads(data.id, take);
      nav(`/m/marketing/posts/${data.id}`);
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not start the post. Check your connection and try again."); }
    finally { setBusy(false); }
  };
  return { start, busy };
}

export function Status({ status }) {
  const s = STATUS[status] || STATUS.draft;
  const spin = status === "publishing" || status === "processing";
  return <span className={`inline-flex items-center gap-1 text-xs font-semibold ${s.cls}`}><s.icon className={`h-3.5 w-3.5 ${spin ? "animate-spin" : ""}`} />{s.label}</span>;
}

export function UploadBar({ job }) {
  const pct = job.state === "preparing" || job.state === "done" ? 100 : Math.floor((job.sent / (job.size || 1)) * 100);
  const bad = job.state === "failed";
  return (
    <div>
      <div className="h-1.5 rounded-full bg-neutral-200 overflow-hidden" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
        <div className={`h-full rounded-full transition-[width] duration-300 ${bad ? "bg-red-300" : job.state === "offline" ? "bg-amber-500" : "bg-red-600"} ${job.state === "preparing" ? "animate-pulse" : ""}`} style={{ width: `${Math.max(3, pct)}%` }} />
      </div>
      <div className={`text-xs mt-1.5 ${bad ? "text-red-700" : job.state === "offline" ? "text-amber-700" : "text-neutral-600"}`} aria-live="polite">{uploadLabel(job)}</div>
    </div>
  );
}

export function Thumb({ post, job, className = "h-14 w-14" }) {
  const m = (post?.media || []).find((x) => !x.removed);
  const src = m?.url || job?.preview;
  const video = m ? (m.mime || "").startsWith("video/") : job?.isVideo;
  if (!src) return <div className={`${className} rounded-lg bg-neutral-100 flex items-center justify-center shrink-0`}><Film className="h-5 w-5 text-neutral-300" /></div>;
  return video
    ? <video src={`${src}#t=0.5`} className={`${className} rounded-lg object-cover bg-neutral-900 shrink-0`} muted playsInline preload="metadata" />
    : <img src={src} alt="" className={`${className} rounded-lg object-cover bg-neutral-100 shrink-0`} loading="lazy" />;
}

/** One post in a list: picture, title, where it goes and how it stands. */
export function PostRow({ post, job }) {
  const nav = useNavigate();
  const kind = !post.media?.length && job?.isVideo ? "video" : post.kind;
  const K = KIND[kind] || KIND.image;
  const targets = ORDER.filter((k) => post.targets?.[k]?.enabled && supports(k, kind));
  const next = targets.map((k) => post.targets[k]).filter((t) => t.status === "scheduled").map((t) => t.scheduled_for).sort()[0];
  const views = targets.reduce((a, k) => a + (post.targets[k].metrics?.views || 0), 0);
  const title = post.title && post.title !== "Untitled post" ? post.title : "No title yet";
  return (
    <button type="button" data-testid="m-post-row" onClick={() => { haptic(); nav(`/m/marketing/posts/${post.id}`); }}
      className="w-full flex items-center gap-3 px-3.5 py-3 text-left active:bg-neutral-50">
      <Thumb post={post} job={job} />
      <div className="min-w-0 flex-1">
        <div className={`text-sm font-semibold truncate ${title === "No title yet" ? "text-neutral-400" : "text-neutral-900"}`}>{title}</div>
        <div className="flex items-center gap-2 mt-1 min-w-0">
          <Status status={post.status} />
          <span className="text-xs text-neutral-500 truncate">{next ? when(next) : views ? `${n(views)} views` : K.label}</span>
        </div>
        {job && job.state !== "done"
          ? <div className="mt-1.5"><UploadBar job={job} /></div>
          : (
            <div className="flex gap-1.5 mt-1.5">
              {targets.map((k) => { const P = PLATFORM[k]; return <P.icon key={k} aria-label={P.label} className="h-3.5 w-3.5" style={{ color: P.color }} />; })}
            </div>
          )}
      </div>
      <ChevronRight className="h-4 w-4 text-neutral-300 shrink-0" />
    </button>
  );
}
