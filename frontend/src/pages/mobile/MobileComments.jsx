import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { ChevronLeft, CornerDownRight, ExternalLink, Loader2, Sparkles, TriangleAlert } from "lucide-react";
import api from "@/lib/api";
import { PLATFORM } from "@/lib/socialPosts";
import { Chips, PullToRefresh, SkeletonList, haptic, timeAgo } from "./mobileKit";

const REPLY_MAX = { facebook: 2000, instagram: 2000, linkedin: 1250, youtube: 2000 };
const DRAFT_STATUS = {
  held: { label: "Waiting for you", cls: "text-amber-700" },
  skipped: { label: "Looks like spam, no reply", cls: "text-neutral-500" },
  auto_sent: { label: "Answered automatically", cls: "text-emerald-700" },
  failed: { label: "Automatic reply failed", cls: "text-red-700" },
};

/** Comments on the latest Facebook, Instagram, LinkedIn and YouTube posts, each with its AI reply ready. Same data as Marketing, Comments. */
export default function MobileComments() {
  const nav = useNavigate();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [f, setF] = useState("open");

  const load = useCallback(async (refresh = false) => {
    try { setData((await api.get("/marketing/comments", { params: { refresh }, silent: true })).data); setError(""); }
    catch (e) { setError(e?.response?.data?.detail || "Couldn't load the comments. Pull down to try again."); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const all = data?.comments || [];
  const shown = f === "open" ? all.filter((c) => !c.answered) : all;
  const problems = Object.entries(data?.problems || {}).filter(([, v]) => v);
  return (
    <PullToRefresh onRefresh={async () => { setBusy(true); await load(true); setBusy(false); }} refreshing={busy}>
      <div className="px-3 pt-2 pb-4" data-testid="m-comments">
        <div className="flex items-center gap-1 mb-2">
          <button type="button" aria-label="Back to Marketing" onClick={() => { haptic(); nav("/m/marketing"); }} className="h-11 w-9 -ml-2 flex items-center justify-center text-neutral-700"><ChevronLeft className="h-5 w-5" /></button>
          <h1 className="font-display text-lg font-bold text-neutral-900">Comments</h1>
        </div>
        {problems.map(([p, why]) => (
          <p key={p} className="rounded-xl border border-amber-300 bg-amber-50 px-3.5 py-3 flex gap-2.5 text-sm text-amber-900 mb-3">
            <TriangleAlert className="h-4 w-4 mt-0.5 shrink-0" /><span><b>{PLATFORM[p]?.label}:</b> {why}</span>
          </p>
        ))}
        {data?.auto ? (
          <p className="text-[13px] text-neutral-600 mb-2">{data.auto.auto ? "Automatic replies are on for thanks, praise and contact asks. The rest waits here for you." : "Automatic replies are off. Nothing goes out until you press Reply."}</p>
        ) : null}
        <Chips value={f} onChange={setF} options={[
          { key: "open", label: "Not answered", count: data ? data.open : undefined },
          { key: "all", label: "All", count: data ? all.length : undefined },
        ]} />
        {error ? <p className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-3 text-sm text-red-800 mb-3">{error}</p> : null}
        {!data && !error ? <SkeletonList rows={4} tall /> : null}
        {data ? (
          shown.length
            ? <div className="space-y-2.5">{shown.map((c) => <Comment key={`${c.platform}${c.id}${c.draft?.status || ""}`} c={c} onSent={() => load(false)} />)}</div>
            : <p className="text-center text-sm text-neutral-500 py-12">{f === "open" ? "Every comment has a reply." : "No comments on the latest posts."}</p>
        ) : null}
      </div>
    </PullToRefresh>
  );
}

function Comment({ c, onSent }) {
  const P = PLATFORM[c.platform];
  const draft = c.draft || {};
  const [text, setText] = useState(c.answered ? "" : draft.text || "");
  const [kind, setKind] = useState(draft.kind_label || "");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState("");
  const [confirm, setConfirm] = useState(false);
  const ds = DRAFT_STATUS[draft.status];
  const suggest = async () => {
    haptic(); setBusy("suggest"); setNote("");
    try {
      const r = (await api.post("/marketing/comments/suggest", { platform: c.platform, comment_id: c.id })).data;
      setText(r.text || ""); setKind(r.kind_label || ""); setConfirm(false);
      setNote(r.note || "");
    } catch (e) { toast.error(e?.response?.data?.detail || "Couldn't write a reply"); }
    finally { setBusy(""); }
  };
  const send = async () => {
    haptic(); setBusy("send");
    try {
      await api.post("/marketing/comments/reply", { platform: c.platform, comment_id: c.id, text });
      toast.success(`Reply posted on ${P.label}`);
      setText(""); setConfirm(false); onSent();
    } catch (e) { toast.error(e?.response?.data?.detail || "The reply didn't go up"); }
    finally { setBusy(""); }
  };
  return (
    <section className="bg-white rounded-xl border border-neutral-200 p-3.5">
      <div className="flex items-center gap-2 text-xs text-neutral-500">
        <P.icon className="h-3.5 w-3.5 shrink-0" style={{ color: P.color }} aria-label={P.label} />
        <span className="truncate flex-1">On: {c.post_text || "a post with no caption"}</span>
        {c.link ? <a href={c.link} target="_blank" rel="noreferrer" aria-label="Open on the platform" className="p-1 -m-1 text-neutral-500"><ExternalLink className="h-3.5 w-3.5" /></a> : null}
      </div>
      <div className="mt-1.5 text-sm text-neutral-900"><b>{c.author}</b> <span className="text-xs text-neutral-500">{timeAgo(new Date(c.at).getTime())}</span></div>
      <p className="text-sm text-neutral-800 whitespace-pre-wrap">{c.text}</p>
      {(c.replies || []).map((r) => (
        <div key={r.id || r.at} className="mt-1.5 flex gap-1.5 text-sm text-neutral-700">
          <CornerDownRight className="h-3.5 w-3.5 mt-0.5 shrink-0 text-neutral-400" />
          <span><b className={r.by_us ? "text-emerald-700" : ""}>{r.by_us ? "Denplex" : r.author}</b> {r.text}</span>
        </div>
      ))}
      {!c.answered && (kind || ds) ? (
        <p className="mt-1.5 text-xs flex flex-wrap gap-x-3">
          {kind ? <span className="text-neutral-600">{kind}</span> : null}
          {ds ? <span className={ds.cls}>{ds.label}</span> : null}
        </p>
      ) : null}
      {c.answered && c.replied_by === "Automatic" ? <p className="mt-1.5 text-xs text-emerald-700">Answered automatically</p> : null}
      <textarea rows={3} value={text} maxLength={REPLY_MAX[c.platform] || 2000} onChange={(e) => { setText(e.target.value); setConfirm(false); }}
        placeholder={c.answered ? "Write another reply" : "Write a reply"} className="mt-2.5 w-full rounded-lg border border-neutral-200 px-3 py-2 text-[15px] focus:outline-none focus:ring-2 focus:ring-red-500/30" />
      {note ? <p className="mt-1 text-xs text-neutral-500">{note}</p> : null}
      {!confirm ? (
        <div className="mt-2 grid grid-cols-2 gap-2">
          <button type="button" onClick={suggest} disabled={!!busy} className="h-10 rounded-lg border border-neutral-300 text-sm font-semibold text-neutral-800 inline-flex items-center justify-center gap-1.5 disabled:opacity-50">
            {busy === "suggest" ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />} {text ? "Suggest again" : "Suggest"}
          </button>
          <button type="button" onClick={() => { haptic(); setConfirm(true); }} disabled={!text.trim() || !!busy} className="h-10 rounded-lg bg-red-600 text-white text-sm font-semibold disabled:opacity-40">Reply</button>
        </div>
      ) : (
        <div className="mt-2">
          <p className="text-xs text-neutral-600 mb-1.5">This posts publicly on {P.label} as Denplex.</p>
          <div className="grid grid-cols-2 gap-2">
            <button type="button" onClick={() => setConfirm(false)} disabled={!!busy} className="h-10 rounded-lg border border-neutral-300 text-sm font-semibold text-neutral-800">Not yet</button>
            <button type="button" onClick={send} disabled={!!busy} className="h-10 rounded-lg bg-red-600 text-white text-sm font-semibold inline-flex items-center justify-center gap-1.5">
              {busy === "send" ? <Loader2 className="h-4 w-4 animate-spin" /> : null} Yes, post it
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
