import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from "recharts";
import { ChevronRight, Heart, MessageSquare, TriangleAlert } from "lucide-react";
import api from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ORDER, PLATFORM, n } from "@/lib/socialPosts";
import { useUploads } from "@/lib/mediaUpload";
import { PullToRefresh, SkeletonList, haptic, timeAgo, useTick } from "./mobileKit";
import { readSaved, writeSaved } from "./MobileDataContext";
import { PickMedia, PostRow, useNewPost } from "./marketingKit";

// Marketing on the phone: post something first, then how things are going. The same numbers as the
// laptop's Marketing Dashboard (GET /marketing/dashboard), in the order a phone is used.

const FB = "#1877F2";
const IG = "#C13584";
const WA = "#25D366";
const POLL_MS = 60000;

const day = (d) => { try { return new Date(`${d}T00:00:00`).toLocaleDateString("en-IN", { day: "2-digit", month: "short" }); } catch { return d; } };
const VERB = {
  comment: "commented", mention: "mentioned you", message: "sent a message", wa_in: "sent a WhatsApp message", lead: "filled an ad form",
  reaction: "reacted to a post", share: "shared a post", post: "posted on the Page",
};
const CHANNEL = { facebook: PLATFORM.facebook, instagram: PLATFORM.instagram, whatsapp: { label: "WhatsApp", icon: MessageSquare, color: "#128C4A" } };

function Card({ title, aside, children, testid }) {
  return (
    <section className="bg-white rounded-xl border border-neutral-200 overflow-hidden" data-testid={testid}>
      {title ? (
        <div className="px-3.5 pt-3 pb-2 flex items-center justify-between gap-3">
          <h2 className="text-[15px] font-semibold text-neutral-900">{title}</h2>
          {aside}
        </div>
      ) : null}
      {children}
    </section>
  );
}
const More = ({ onClick, children }) => (
  <button type="button" onClick={() => { haptic(); onClick(); }} className="text-[13px] font-semibold text-red-600 inline-flex items-center gap-0.5 py-1 -my-1 active:opacity-70">
    {children}<ChevronRight className="h-3.5 w-3.5" />
  </button>
);
const Nothing = ({ children }) => <p className="px-3.5 pb-4 pt-1 text-sm text-neutral-500">{children}</p>;

function Figure({ color, label, value, hint }) {
  return (
    <div className="p-3.5 min-w-0">
      <div className="flex items-center gap-1.5 text-[13px] text-neutral-600"><span className="h-[3px] w-3 rounded-full shrink-0" style={{ background: color }} /><span className="truncate">{label}</span></div>
      <div className="font-display text-2xl leading-none font-semibold text-neutral-900 mt-2 tabular-nums">{value}</div>
      <div className="text-xs text-neutral-500 mt-1.5 leading-snug">{hint}</div>
    </div>
  );
}

export default function MobileMarketing() {
  const nav = useNavigate();
  const { user } = useAuth();
  const who = useRef(user);
  who.current = user;
  // The last copy shows at once; Meta can take many seconds to answer.
  const [data, setData] = useState(() => readSaved(user, "marketing_28"));
  const [posts, setPosts] = useState(() => readSaved(user, "marketing_posts"));
  const [error, setError] = useState("");
  const [days, setDays] = useState(28);
  const [busy, setBusy] = useState(false);
  const [channel, setChannel] = useState("instagram");
  const { start, busy: starting } = useNewPost();
  const uploads = useUploads();
  useTick(30000);
  const asked = useRef(0);

  const load = useCallback(async (fresh = false) => {
    asked.current += 1;
    const mine = asked.current;
    const latest = () => mine === asked.current;         // false once the period was changed meanwhile
    // Each part shows as it arrives: the posts are the ERP's own and don't wait for Meta.
    const figures = api.get("/marketing/dashboard", { params: { days, refresh: fresh }, silent: true }).then((r) => {
      if (!latest()) return;
      const got = { ...r.data, at: Date.now() };
      setData(got); setError("");
      writeSaved(who.current, `marketing_${days}`, got);
    }).catch((e) => { if (latest()) setError(e?.response?.data?.detail || "Couldn't load the numbers. Pull down to try again."); });
    const list = api.get("/marketing/posts", { params: { limit: 50 }, silent: true }).then((r) => {
      if (!latest()) return;
      setPosts(r.data);
      writeSaved(who.current, "marketing_posts", r.data);
    }).catch(() => { if (latest()) setPosts((x) => x || { posts: [], failed: true }); });
    await Promise.all([figures, list]);
  }, [days]);
  useEffect(() => { load(); const t = setInterval(() => { if (!document.hidden) load(); }, POLL_MS); return () => clearInterval(t); }, [load]);
  const refresh = async () => { setBusy(true); await load(true); setBusy(false); };

  const fb = data?.facebook || {};
  const ig = data?.instagram || {};
  const wa = data?.whatsapp || {};
  const reach = (fb.reach ?? 0) + (ig.totals?.reach ?? 0);
  const series = (() => {
    const m = {};
    (fb.series || []).forEach((r) => { m[r.date] = { date: r.date, facebook: r.reach || 0 }; });
    (ig.series || []).forEach((r) => { m[r.date] = { ...(m[r.date] || { date: r.date }), instagram: r.reach || 0 }; });
    return Object.values(m).sort((a, b) => a.date.localeCompare(b.date));
  })();
  const all = posts?.posts || [];
  const waiting = posts?.can_approve ? all.filter((p) => p.status === "draft" && Object.keys(p.captions || {}).length && p.media?.length).length : 0;
  const conn = posts?.connections || {};
  const notReady = ORDER.filter((k) => (posts?.default_platforms || []).includes(k) && conn[k] && !conn[k].ok);
  const live = channel === "instagram" ? ig : fb;

  return (
    <PullToRefresh onRefresh={refresh} refreshing={busy}>
      <div className="px-3 pt-3 pb-4 space-y-3" data-testid="m-marketing">
        <section className="bg-[#171717] rounded-xl p-3.5 text-white">
          <h1 className="font-display text-lg font-bold leading-tight">Post a reel or photo</h1>
          <p className="text-[13px] text-neutral-300 mt-0.5 mb-3">Pick it, check the text, approve. Nothing goes out before you approve.</p>
          <PickMedia dark onFiles={start} busy={starting} />
        </section>

        {notReady.length ? (
          <button type="button" onClick={() => nav("/app/marketing/connections")} className="w-full text-left rounded-xl border border-amber-300 bg-amber-50 px-3.5 py-3 flex gap-2.5 text-sm text-amber-900">
            <TriangleAlert className="h-4 w-4 mt-0.5 shrink-0" />
            <span><b>{notReady.map((k) => PLATFORM[k].label).join(" and ")}</b> can't be posted to yet. {conn[notReady[0]].why}</span>
          </button>
        ) : null}

        <Card title="Your posts" aside={all.length ? <More onClick={() => nav("/m/marketing/posts")}>All posts</More> : null} testid="m-marketing-posts">
          {waiting ? <p className="mx-3.5 mb-2 text-sm text-neutral-800 bg-amber-50 border-l-2 border-amber-400 px-3 py-2">{waiting === 1 ? "1 post is ready for your approval." : `${waiting} posts are ready for your approval.`}</p> : null}
          {!posts ? <div className="px-3 pb-3"><SkeletonList rows={2} /></div>
            : all.length ? <div className="divide-y divide-neutral-100 border-t border-neutral-100">{all.slice(0, 4).map((p) => <PostRow key={p.id} post={p} job={uploads.find((j) => j.postId === p.id && j.state !== "done")} />)}</div>
              : <Nothing>{posts.failed ? "Couldn't load your posts. Pull down to try again." : "No posts yet. Start with a reel or photo above."}</Nothing>}
        </Card>

        {error && !data ? <p className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-3 text-sm text-red-800">{error}</p> : null}
        {!data && !error ? <SkeletonList rows={3} tall /> : null}

        {data ? (
          <>
            {data.sample ? <p className="text-sm text-amber-900 bg-amber-50 border-l-2 border-amber-400 px-3 py-2">These are sample numbers. Your own show once Facebook and Instagram are connected.</p> : null}
            {data.error ? <p className="text-sm text-red-800 bg-red-50 border-l-2 border-red-400 px-3 py-2">Meta didn't answer the last check, so these numbers may be old.</p> : null}

            <Card
              title="How it's going" testid="m-marketing-figures"
              aside={(
                <div className="inline-flex rounded-lg bg-neutral-100 p-0.5 text-[13px] font-semibold">
                  {[7, 28].map((d) => (
                    <button key={d} type="button" aria-pressed={days === d} onClick={() => { haptic(); setDays(d); }}
                      className={`px-2.5 py-1 rounded-md ${days === d ? "bg-white text-neutral-900 shadow-sm" : "text-neutral-500"}`}>{d} days</button>
                  ))}
                </div>
              )}
            >
              <div className="grid grid-cols-2 border-t border-neutral-100 [&>*]:border-neutral-100 [&>*:nth-child(even)]:border-l [&>*:nth-child(n+3)]:border-t">
                <Figure color={IG} label="Instagram followers" value={ig.connected ? n(ig.followers) : "—"} hint={ig.connected ? `@${ig.username}` : "Not connected"} />
                <Figure color={FB} label="Facebook followers" value={fb.connected ? n(fb.followers) : "—"} hint={fb.connected ? fb.name : "Not connected"} />
                <Figure color="#525252" label="People reached" value={fb.connected || ig.connected ? n(reach) : "—"} hint={`Last ${data.days || days} days, both together`} />
                <Figure color={WA} label="WhatsApp enquiries" value={wa.connected ? n(wa.enquiry_chats) : "—"} hint={wa.connected ? `Of ${n(wa.chats)} chats this week` : "No chats counted yet"} />
              </div>
              {series.length ? (
                <div className="border-t border-neutral-100 pt-3">
                  <div className="px-3.5 flex items-center justify-between text-[13px] text-neutral-600">
                    <span>People reached each day</span>
                    <span className="flex gap-3">{ig.connected ? <Key color={IG} label="Instagram" /> : null}{fb.connected ? <Key color={FB} label="Facebook" /> : null}</span>
                  </div>
                  <div className="h-44 pr-2 pb-2 mt-1">
                    <ResponsiveContainer width="100%" height="100%">
                      <LineChart data={series} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                        <CartesianGrid stroke="#f0efed" vertical={false} />
                        <XAxis dataKey="date" tickFormatter={day} tick={{ fontSize: 11, fill: "#737373" }} tickLine={false} axisLine={{ stroke: "#e5e5e5" }} minTickGap={32} />
                        <YAxis tick={{ fontSize: 11, fill: "#737373" }} tickLine={false} axisLine={false} width={40} />
                        <Tooltip labelFormatter={day} formatter={(v) => n(v)} contentStyle={{ borderRadius: 8, borderColor: "#e5e5e5", fontSize: 12 }} />
                        {ig.connected ? <Line type="monotone" dataKey="instagram" name="Instagram" stroke={IG} strokeWidth={2} dot={false} /> : null}
                        {fb.connected ? <Line type="monotone" dataKey="facebook" name="Facebook" stroke={FB} strokeWidth={2} dot={false} /> : null}
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              ) : null}
            </Card>

            <Card title="What's happening now" aside={data.leads?.meta_ads ? <More onClick={() => nav("/app/leads")}>{n(data.leads.meta_ads)} ad leads</More> : null}>
              {data.activity?.length ? (
                <ul className="divide-y divide-neutral-100 border-t border-neutral-100">
                  {data.activity.slice(0, 8).map((a, i) => {
                    const C = CHANNEL[a.channel] || CHANNEL.facebook;
                    return (
                      <li key={`${a.at}${i}`} className="flex gap-3 px-3.5 py-2.5">
                        <C.icon className="h-4 w-4 mt-0.5 shrink-0" style={{ color: C.color }} aria-label={C.label} />
                        <div className="min-w-0 flex-1 text-sm text-neutral-800">
                          <b className="font-semibold">{a.who || "Someone"}</b> {VERB[a.kind] || "wrote"}
                          {a.detail && a.kind === "comment" ? <div className="text-neutral-600 line-clamp-2 mt-0.5">{a.detail}</div> : null}
                        </div>
                        <span className="text-xs text-neutral-500 shrink-0">{timeAgo(new Date(a.at).getTime())}</span>
                      </li>
                    );
                  })}
                </ul>
              ) : <Nothing>Nothing yet. Comments, chats and ad forms show here as they arrive.</Nothing>}
              <div className="border-t border-neutral-100 px-3.5 py-2.5"><More onClick={() => nav("/m/marketing/comments")}>Reply to comments</More></div>
            </Card>

            <Card
              title="Latest on your pages"
              aside={(
                <div className="inline-flex rounded-lg bg-neutral-100 p-0.5 text-[13px] font-semibold">
                  {["instagram", "facebook"].map((k) => (
                    <button key={k} type="button" aria-pressed={channel === k} onClick={() => { haptic(); setChannel(k); }}
                      className={`px-2.5 py-1 rounded-md ${channel === k ? "bg-white text-neutral-900 shadow-sm" : "text-neutral-500"}`}>{PLATFORM[k].label}</button>
                  ))}
                </div>
              )}
            >
              {live.posts?.length ? (
                <div className="flex gap-2.5 overflow-x-auto no-scrollbar px-3.5 pb-3.5 pt-1">
                  {live.posts.slice(0, 10).map((p) => (
                    <a key={p.id} href={p.link || undefined} target="_blank" rel="noreferrer" className="w-32 shrink-0">
                      {p.image ? <img src={p.image} alt="" loading="lazy" className="h-40 w-32 rounded-lg object-cover bg-neutral-100" /> : <div className="h-40 w-32 rounded-lg bg-neutral-100" />}
                      <div className="text-xs text-neutral-700 line-clamp-2 mt-1.5 leading-snug">{p.text || "No caption"}</div>
                      <div className="text-xs text-neutral-500 mt-1 flex gap-2.5">
                        <span className="inline-flex items-center gap-1"><Heart className="h-3 w-3" aria-label="Likes" />{n(p.likes)}</span>
                        <span className="inline-flex items-center gap-1"><MessageSquare className="h-3 w-3" aria-label="Comments" />{n(p.comments)}</span>
                      </div>
                    </a>
                  ))}
                </div>
              ) : <Nothing>{live.connected ? "No posts found." : `${PLATFORM[channel].label} isn't connected yet.`}</Nothing>}
            </Card>

            <p className="text-xs text-neutral-500 text-center">Followers and reach read from Meta {data.fetched_at ? timeAgo(new Date(data.fetched_at).getTime()) : timeAgo(data.at)}</p>
          </>
        ) : null}
      </div>
    </PullToRefresh>
  );
}

function Key({ color, label }) {
  return <span className="inline-flex items-center gap-1 text-xs"><span className="h-[3px] w-2.5 rounded-full" style={{ background: color }} />{label}</span>;
}
