import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ChevronLeft } from "lucide-react";
import api from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useUploads } from "@/lib/mediaUpload";
import { Chips, PullToRefresh, SkeletonList, haptic } from "./mobileKit";
import { readSaved } from "./MobileDataContext";
import { PickMedia, PostRow, useNewPost } from "./marketingKit";

const GROUPS = {
  "": () => true,
  draft: (s) => s === "draft" || s === "cancelled",
  scheduled: (s) => ["scheduled", "publishing", "processing"].includes(s),
  published: (s) => s === "published" || s === "partly_published",
  failed: (s) => s === "failed" || s === "partly_published",
};
const LABEL = { "": "All", draft: "Drafts", scheduled: "Scheduled", published: "Posted", failed: "Needs a look" };

/** Every post made in the ERP, newest first. */
export default function MobilePosts() {
  const nav = useNavigate();
  const { user } = useAuth();
  const [data, setData] = useState(() => readSaved(user, "marketing_posts"));   // the last copy at once, then the fresh one
  const [error, setError] = useState("");
  const [f, setF] = useState("");
  const [busy, setBusy] = useState(false);
  const { start, busy: starting } = useNewPost();
  const uploads = useUploads();

  const load = useCallback(async () => {
    try { setData((await api.get("/marketing/posts", { silent: true })).data); setError(""); }
    catch (e) { setError(e?.response?.data?.detail || "Couldn't load your posts. Pull down to try again."); }
  }, []);
  useEffect(() => { load(); const t = setInterval(() => { if (!document.hidden) load(); }, 30000); return () => clearInterval(t); }, [load]);

  const all = data?.posts || [];
  const shown = all.filter((p) => GROUPS[f](p.status));
  return (
    <PullToRefresh onRefresh={async () => { setBusy(true); await load(); setBusy(false); }} refreshing={busy}>
      <div className="px-3 pt-2 pb-4" data-testid="m-posts">
        <div className="flex items-center gap-1 mb-2">
          <button type="button" aria-label="Back to Marketing" onClick={() => { haptic(); nav("/m/marketing"); }} className="h-11 w-9 -ml-2 flex items-center justify-center text-neutral-700"><ChevronLeft className="h-5 w-5" /></button>
          <h1 className="font-display text-lg font-bold text-neutral-900">Posts</h1>
        </div>
        <div className="bg-white rounded-xl border border-neutral-200 p-2 mb-3"><PickMedia onFiles={start} busy={starting} /></div>
        <Chips value={f} onChange={setF} options={Object.keys(GROUPS).map((k) => ({ key: k, label: LABEL[k], count: data ? all.filter((p) => GROUPS[k](p.status)).length : undefined }))} />
        {error ? <p className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-3 text-sm text-red-800 mb-3">{error}</p> : null}
        {!data && !error ? <SkeletonList rows={4} /> : null}
        {data ? (
          shown.length
            ? <div className="bg-white rounded-xl border border-neutral-200 divide-y divide-neutral-100 overflow-hidden">{shown.map((p) => <PostRow key={p.id} post={p} job={uploads.find((j) => j.postId === p.id && j.state !== "done")} />)}</div>
            : <p className="text-center text-sm text-neutral-500 py-12">{f ? "No posts here." : "No posts yet. Start with a reel or photo above."}</p>
        ) : null}
      </div>
    </PullToRefresh>
  );
}
