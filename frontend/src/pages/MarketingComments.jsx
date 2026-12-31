import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import api from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { toast } from "sonner";
import { PageHeader, Card } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { RefreshCw, Sparkles, Send, ExternalLink, AlertTriangle, CheckCircle2, Loader2, CornerDownRight } from "lucide-react";
import { PLATFORM, when } from "@/lib/socialPosts";

// Marketing > Comments. Comments on the last 15 Facebook and Instagram posts, unanswered first.
// "Suggest a reply" writes one; nothing is posted until someone presses Reply. The reply goes up
// publicly as the Denplex Page or Instagram account. See backend/social_comments.py.

const REPLY_MAX = 2000;

export default function MarketingComments() {
  const { user } = useAuth();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [show, setShow] = useState("open");

  const load = useCallback(async (refresh = false) => {
    setBusy(true);
    try { setData((await api.get("/marketing/comments", { params: { refresh }, silent: true })).data); setError(""); }
    catch (e) { setError(e?.response?.data?.detail || "Couldn't load the comments."); }
    finally { setBusy(false); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const all = data?.comments || [];
  const rows = show === "open" ? all.filter((c) => !c.answered) : all;
  const problems = Object.entries(data?.problems || {}).filter(([, v]) => v);

  return (
    <div data-testid="marketing-comments">
      <PageHeader
        overline="Marketing"
        title="Comments"
        subtitle="Comments on your latest Facebook and Instagram posts. Check or edit the suggested reply, then press Reply to post it as Denplex."
        actions={<Button variant="outline" className="rounded-sm" onClick={() => load(true)} disabled={busy}><RefreshCw className={`w-4 h-4 mr-1.5 ${busy ? "animate-spin" : ""}`} /> Refresh</Button>}
      />

      {problems.map(([p, why]) => (
        <p key={p} className="mb-3 text-sm text-amber-900 bg-amber-50 border-l-2 border-amber-400 px-3 py-2 flex gap-2" data-testid={`comments-problem-${p}`}>
          <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
          <span><b>{PLATFORM[p]?.label}:</b> {why}{user?.role === "admin" ? <> <Link to="/app/settings?tab=meta" className="text-red-700 hover:underline">Open Settings</Link></> : null}</span>
        </p>
      ))}
      {error ? <p className="mb-3 text-sm text-red-800 bg-red-50 border-l-2 border-red-400 px-3 py-2">{error}</p> : null}

      <div className="flex gap-1 mb-3 text-sm items-center">
        {[["open", `Not answered${data ? ` (${data.open})` : ""}`], ["all", `All${data ? ` (${all.length})` : ""}`]].map(([k, label]) => (
          <button key={k} type="button" onClick={() => setShow(k)}
            className={`px-2.5 py-1 rounded-sm ${show === k ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-100"}`}>{label}</button>
        ))}
        {data?.fetched_at ? <span className="ml-auto text-xs text-slate-500">Read from Meta {when(data.fetched_at)}</span> : null}
      </div>

      {!data && !error ? <Card className="p-6 text-sm text-slate-500"><Loader2 className="w-4 h-4 inline animate-spin mr-2" />Reading comments…</Card> : null}
      {data && !rows.length ? (
        <Card className="p-6 text-sm text-slate-500">{show === "open" ? "Every comment has a reply. Nothing waits on you." : "No comments on the latest posts."}</Card>
      ) : null}
      <div className="space-y-3">
        {rows.map((c) => <CommentCard key={`${c.platform}${c.id}`} c={c} onSent={() => load(false)} />)}
      </div>
    </div>
  );
}

function CommentCard({ c, onSent }) {
  const P = PLATFORM[c.platform];
  const [text, setText] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState("");
  const [confirm, setConfirm] = useState(false);

  const suggest = async () => {
    setBusy("suggest"); setNote("");
    try {
      const r = (await api.post("/marketing/comments/suggest", { platform: c.platform, comment_id: c.id })).data;
      if (r.text) setText(r.text);
      setNote(r.note || "");
    } catch (e) { toast.error(e?.response?.data?.detail || "Couldn't write a reply"); }
    finally { setBusy(""); }
  };
  const send = async () => {
    setBusy("send");
    try {
      await api.post("/marketing/comments/reply", { platform: c.platform, comment_id: c.id, text });
      toast.success(`Reply posted on ${P.label}`);
      setText(""); setConfirm(false); onSent();
    } catch (e) { toast.error(e?.response?.data?.detail || "The reply didn't go up"); }
    finally { setBusy(""); }
  };

  return (
    <Card className="p-4" data-testid="comment-card">
      <div className="flex items-start gap-3">
        <P.icon className="w-4 h-4 mt-1 shrink-0" style={{ color: P.color }} aria-label={P.label} />
        <div className="min-w-0 flex-1">
          <div className="text-xs text-slate-500 flex flex-wrap gap-x-2">
            <span>On: {c.post_text || "a post with no caption"}</span>
            {c.link ? <a href={c.link} target="_blank" rel="noreferrer" className="text-red-700 hover:underline inline-flex items-center gap-0.5">Open <ExternalLink className="w-3 h-3" /></a> : null}
          </div>
          <div className="mt-1 text-sm text-slate-900"><b>{c.author}</b> <span className="text-xs text-slate-500 ml-1">{when(c.at)}</span></div>
          <p className="text-sm text-slate-800 whitespace-pre-wrap">{c.text}</p>
          {(c.replies || []).map((r) => (
            <div key={r.id || r.at} className="mt-2 ml-1 flex gap-1.5 text-sm text-slate-700">
              <CornerDownRight className="w-3.5 h-3.5 mt-0.5 shrink-0 text-slate-400" />
              <span><b className={r.by_us ? "text-emerald-700" : ""}>{r.by_us ? "Denplex" : r.author}</b> {r.text}</span>
            </div>
          ))}
          {c.answered ? (
            <p className="mt-2 text-xs text-emerald-700 inline-flex items-center gap-1"><CheckCircle2 className="w-3.5 h-3.5" /> Answered{c.replied_by ? ` by ${c.replied_by}` : ""}</p>
          ) : null}

          <div className="mt-3">
            <Textarea rows={2} value={text} maxLength={REPLY_MAX} onChange={(e) => { setText(e.target.value); setConfirm(false); }}
              placeholder={c.answered ? "Write another reply…" : "Write a reply, or press Suggest a reply"} className="rounded-sm text-sm" data-testid="comment-reply-text" />
            {note ? <p className="mt-1 text-xs text-slate-500">{note}</p> : null}
            <div className="mt-2 flex flex-wrap gap-2 items-center">
              <Button variant="outline" size="sm" className="rounded-sm" onClick={suggest} disabled={!!busy} data-testid="comment-suggest">
                {busy === "suggest" ? <Loader2 className="w-4 h-4 mr-1.5 animate-spin" /> : <Sparkles className="w-4 h-4 mr-1.5" />} Suggest a reply
              </Button>
              {!confirm ? (
                <Button size="sm" className="rounded-sm bg-red-600 hover:bg-red-700" disabled={!text.trim() || !!busy} onClick={() => setConfirm(true)} data-testid="comment-reply">
                  <Send className="w-4 h-4 mr-1.5" /> Reply
                </Button>
              ) : (
                <>
                  <span className="text-xs text-slate-600">Posts publicly on {P.label} as Denplex.</span>
                  <Button size="sm" className="rounded-sm bg-red-600 hover:bg-red-700" disabled={!!busy} onClick={send} data-testid="comment-reply-confirm">
                    {busy === "send" ? <Loader2 className="w-4 h-4 mr-1.5 animate-spin" /> : null} Yes, post it
                  </Button>
                  <Button size="sm" variant="ghost" className="rounded-sm" onClick={() => setConfirm(false)} disabled={!!busy}>Not yet</Button>
                </>
              )}
            </div>
          </div>
        </div>
      </div>
    </Card>
  );
}
