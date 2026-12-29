import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import api from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { PageHeader, Card, Empty } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import {
  Facebook, Instagram, MessageCircle, RefreshCw, ExternalLink,
  Heart, MessageSquare, AtSign, FileInput, AlertTriangle, Linkedin, Youtube, MapPin, Eye,
} from "lucide-react";
import {
  LineChart, Line, BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid,
} from "recharts";

// Marketing dashboard: live numbers from the Facebook Page, Instagram and WhatsApp Business.
//
// Two speeds, because Meta delivers two ways (see backend/meta_marketing.py):
//   - chats, comments, mentions and Lead Ads are pushed by webhook within seconds, so this page
//     asks the server again every POLL_MS and the Activity list updates on its own;
//   - followers and reach are only available by asking Meta, so the server re-reads them at most
//     every 15 minutes (Refresh forces it).
// Until Meta is connected the server returns labelled sample numbers so the layout can be seen.
const POLL_MS = 30000;

const FB = "#1877F2";
const IG = "#C13584";
const WA = "#25D366";

const n = (v) => (v === null || v === undefined ? "—" : new Intl.NumberFormat("en-IN").format(Math.round(v)));

function ago(iso, now) {
  if (!iso) return "";
  const s = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(iso).toLocaleDateString("en-IN", { day: "2-digit", month: "short" });
}

const shortDate = (d) => {
  try { return new Date(d + "T00:00:00").toLocaleDateString("en-IN", { day: "2-digit", month: "short" }); }
  catch { return d; }
};

// One figure in the strip at the top. The channel is shown by a short coloured rule, not an icon
// badge, so five numbers read as one row rather than five boxes.
function Figure({ color, label, value, hint, testid }) {
  return (
    <div className="px-4 py-3 min-w-0" data-testid={testid}>
      <div className="flex items-center gap-2 text-sm text-slate-500 truncate">
        <span className="inline-block w-3 h-[3px] rounded-full shrink-0" style={{ background: color }} />
        {label}
      </div>
      <div className="font-display text-[28px] leading-none font-semibold text-slate-900 mt-2">{value}</div>
      {hint ? <div className="text-xs text-slate-400 mt-1.5 truncate">{hint}</div> : null}
    </div>
  );
}

function Section({ title, aside, children, className = "" }) {
  return (
    <Card className={className}>
      <div className="px-4 pt-3.5 pb-2 flex items-baseline justify-between gap-3">
        <h2 className="text-[15px] font-semibold text-slate-900">{title}</h2>
        {aside ? <div className="text-xs text-slate-500">{aside}</div> : null}
      </div>
      {children}
    </Card>
  );
}

function Key({ color, label }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className="inline-block w-2.5 h-[3px] rounded-full" style={{ background: color }} />
      {label}
    </span>
  );
}

const CHANNEL = {
  facebook: { icon: Facebook, color: FB, label: "Facebook" },
  instagram: { icon: Instagram, color: IG, label: "Instagram" },
  whatsapp: { icon: MessageCircle, color: WA, label: "WhatsApp" },
};
const KIND = {
  comment: { icon: MessageSquare, verb: "commented" },
  mention: { icon: AtSign, verb: "mentioned you" },
  message: { icon: MessageCircle, verb: "sent a message" },
  wa_in: { icon: MessageCircle, verb: "sent a WhatsApp message" },
  lead: { icon: FileInput, verb: "filled a Lead Ad form" },
  reaction: { icon: Heart, verb: "reacted to a post" },
  share: { icon: ExternalLink, verb: "shared a post" },
  post: { icon: MessageSquare, verb: "posted on the Page" },
};

function ActivityRow({ a, now, fresh }) {
  const ch = CHANNEL[a.channel] || CHANNEL.facebook;
  const k = KIND[a.kind] || KIND.comment;
  const Icon = ch.icon;
  const tail = a.extra?.phone_tail;
  const who = a.who || (a.kind === "lead" ? "Someone" : a.kind === "wa_in" ? "A contact" : "Someone");
  const showDetail = a.detail && !["Message received (text)", "Lead Ad form filled", "The account was mentioned", "New direct message"].includes(a.detail);
  return (
    <li className={`flex gap-3 px-4 py-2.5 border-t border-slate-100 transition-colors duration-1000 ${fresh ? "bg-amber-50" : ""}`}>
      <Icon className="w-4 h-4 mt-0.5 shrink-0" style={{ color: ch.color }} aria-label={ch.label} />
      <div className="min-w-0 flex-1">
        <div className="text-sm text-slate-800">
          <span className="font-semibold">{who}</span>
          {tail ? <span className="text-slate-400 ml-1 text-xs">{tail}</span> : null}{" "}
          <span className="text-slate-600">{k.verb}</span>
          {a.kind === "lead" && a.lead_id ? <Link to="/app/leads" className="ml-1.5 text-red-700 hover:underline">open lead</Link> : null}
        </div>
        {showDetail ? <div className="text-sm text-slate-500 mt-0.5 line-clamp-2">{a.detail}</div> : null}
      </div>
      <div className="text-xs text-slate-400 shrink-0 whitespace-nowrap">{ago(a.at, now)}</div>
    </li>
  );
}

function PostList({ posts, color, empty }) {
  if (!posts || !posts.length) return <Empty label={empty} />;
  return (
    <ul>
      {posts.map((p) => (
        <li key={p.id} className="flex gap-3 px-4 py-2.5 border-t border-slate-100">
          {p.image ? (
            <img src={p.image} alt="" className="w-12 h-12 rounded object-cover bg-slate-100 shrink-0" loading="lazy" />
          ) : (
            <div className="w-12 h-12 rounded bg-slate-100 shrink-0" />
          )}
          <div className="min-w-0 flex-1">
            <div className="text-sm text-slate-800 line-clamp-2">{p.text || "(no caption)"}</div>
            <div className="text-xs text-slate-500 mt-1 flex gap-3">
              <span className="inline-flex items-center gap-1"><Heart className="w-3 h-3" />{n(p.likes)}</span>
              <span className="inline-flex items-center gap-1"><MessageSquare className="w-3 h-3" />{n(p.comments)}</span>
              {p.at ? <span>{new Date(p.at).toLocaleDateString("en-IN", { day: "2-digit", month: "short" })}</span> : null}
            </div>
          </div>
          {p.link ? (
            <a href={p.link} target="_blank" rel="noreferrer" className="text-slate-400 hover:text-slate-700 shrink-0" aria-label="Open post">
              <ExternalLink className="w-4 h-4" />
            </a>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

function NotConnected({ label }) {
  return (
    <div className="text-sm text-slate-500 px-4 py-8">
      {label} isn't connected yet.{" "}
      <Link to="/app/marketing/connections" className="text-red-700 hover:underline">Connect it</Link>
    </div>
  );
}


// Results of the posts approved and sent from Marketing, Posts, on every platform.
const POSTED = [
  ["instagram", "Instagram", Instagram, IG],
  ["facebook", "Facebook", Facebook, FB],
  ["linkedin", "LinkedIn", Linkedin, "#0A66C2"],
  ["youtube", "YouTube", Youtube, "#FF0000"],
  ["google_business", "Google Business", MapPin, "#34A853"],
];

function PostedResults({ days, now }) {
  const [sum, setSum] = useState(null);
  useEffect(() => {
    let live = true;
    api.get("/marketing/posts-summary", { params: { days }, silent: true })
      .then((r) => { if (live) setSum(r.data); })
      .catch(() => { if (live) setSum({ posts: [], platforms: {} }); });
    return () => { live = false; };
  }, [days]);
  if (!sum) return null;
  const shown = POSTED.filter(([k]) => (sum.platforms?.[k]?.posts || 0) > 0 || ["instagram", "facebook", "linkedin", "youtube"].includes(k));
  return (
    <Section
      className="mb-4"
      title="Posts sent from the ERP"
      aside={<span>{sum.metrics_at ? `results read ${ago(sum.metrics_at, now)}` : "results are read every few hours"} · <Link to="/app/marketing/posts" className="text-red-700 hover:underline">All posts</Link></span>}
    >
      <div className="grid grid-cols-2 lg:grid-cols-4 divide-x divide-y lg:divide-y-0 divide-slate-100 border-t border-slate-100">
        {shown.slice(0, 4).map(([k, label, Icon, color]) => {
          const p = sum.platforms?.[k] || {};
          const eng = (p.likes || 0) + (p.comments || 0) + (p.shares || 0) + (p.saves || 0);
          return (
            <div key={k} className="px-4 py-3 min-w-0">
              <div className="flex items-center gap-2 text-sm text-slate-500"><Icon className="w-4 h-4" style={{ color }} />{label}</div>
              <div className="font-display text-[26px] leading-none font-semibold text-slate-900 mt-2">{p.posts ? n(p.views) : "—"}</div>
              <div className="text-xs text-slate-400 mt-1.5">{p.posts ? `views from ${p.posts} post${p.posts === 1 ? "" : "s"}, ${n(eng)} likes, comments, shares and saves` : "No posts yet"}</div>
            </div>
          );
        })}
      </div>
      {sum.posts?.length ? (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-xs text-slate-500 border-t border-slate-100">
                <th className="text-left font-normal px-4 py-2">Post</th>
                {POSTED.map(([k, label, Icon, color]) => (
                  <th key={k} className="text-right font-normal px-3 py-2" title={label}><Icon className="w-4 h-4 inline" style={{ color }} /></th>
                ))}
              </tr>
            </thead>
            <tbody>
              {sum.posts.slice(0, 10).map((r) => (
                <tr key={r.id} className="border-t border-slate-100">
                  <td className="px-4 py-2 max-w-[280px]">
                    <div className="truncate text-slate-800">{r.title}</div>
                    <div className="text-xs text-slate-400">{r.approved_at ? new Date(r.approved_at).toLocaleDateString("en-IN", { day: "2-digit", month: "short" }) : ""}</div>
                  </td>
                  {POSTED.map(([k]) => {
                    const t = r.platforms?.[k];
                    if (!t) return <td key={k} className="px-3 py-2 text-right text-slate-300">·</td>;
                    if (t.status !== "published") {
                      return <td key={k} className={`px-3 py-2 text-right text-xs ${t.status === "failed" ? "text-red-700" : "text-slate-500"}`}>{t.status === "failed" ? "failed" : t.status === "scheduled" ? "scheduled" : "posting"}</td>;
                    }
                    const m = t.metrics || {};
                    const views = m.views ?? m.impressions;
                    const body = (
                      <>
                        <div className="text-slate-800 inline-flex items-center gap-1 justify-end"><Eye className="w-3 h-3 text-slate-400" />{views === undefined ? "—" : n(views)}</div>
                        <div className="text-xs text-slate-400">{n((m.likes || 0) + (m.comments || 0))} likes and comments</div>
                      </>
                    );
                    return (
                      <td key={k} className="px-3 py-2 text-right whitespace-nowrap">
                        {t.url ? <a href={t.url} target="_blank" rel="noreferrer" className="hover:underline">{body}</a> : body}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <Empty label="Nothing posted from the ERP yet. Approve a post in Marketing, Posts and its results show here." />
      )}
      {sum.metrics_errors?.length ? <p className="px-4 py-2 text-xs text-amber-700 border-t border-slate-100">{sum.metrics_errors.join(" ")}</p> : null}
    </Section>
  );
}

export default function MarketingDashboard() {
  const { user } = useAuth();
  const [data, setData] = useState(null);
  const [days, setDays] = useState(28);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [now, setNow] = useState(Date.now());
  const [lastPoll, setLastPoll] = useState(null);
  const [freshKeys, setFreshKeys] = useState(new Set());
  const [postTab, setPostTab] = useState("instagram");
  const seen = useRef(null);

  const load = useCallback(async (opts = {}) => {
    try {
      const r = await api.get("/marketing/dashboard", { params: { days, refresh: !!opts.refresh }, silent: !!opts.silent });
      const d = r.data || {};
      // Highlight activity that arrived since the last poll.
      const keys = (d.activity || []).map((a) => `${a.channel}|${a.kind}|${a.at}|${a.who}`);
      if (seen.current) {
        const fresh = new Set(keys.filter((k) => !seen.current.has(k)));
        setFreshKeys(fresh);
        if (fresh.size) setTimeout(() => setFreshKeys(new Set()), 6000);
      }
      seen.current = new Set(keys);
      setData(d);
      setLastPoll(Date.now());
    } catch (e) {
      if (!opts.silent) setData((p) => p || { error: e?.response?.data?.detail || "Could not load marketing data" });
    } finally {
      setLoading(false);
    }
  }, [days]);

  useEffect(() => { seen.current = null; setLoading(true); load(); }, [load]);
  useEffect(() => {
    const t = setInterval(() => { if (!document.hidden) load({ silent: true }); }, POLL_MS);
    const c = setInterval(() => setNow(Date.now()), 5000);
    return () => { clearInterval(t); clearInterval(c); };
  }, [load]);

  const refresh = async () => { setRefreshing(true); await load({ refresh: true }); setRefreshing(false); };

  const fb = data?.facebook || {};
  const ig = data?.instagram || {};
  const wa = data?.whatsapp || {};
  const igReach = ig.totals?.reach ?? null;
  const reach = (fb.reach ?? 0) + (igReach ?? 0);
  const reachSeries = (() => {
    const map = {};
    (fb.series || []).forEach((r) => { map[r.date] = { date: r.date, facebook: r.reach || 0 }; });
    (ig.series || []).forEach((r) => { map[r.date] = { ...(map[r.date] || { date: r.date }), instagram: r.reach || 0 }; });
    return Object.values(map).sort((a, b) => a.date.localeCompare(b.date));
  })();
  const canManage = ["admin", "manager"].includes(user?.role);

  const period = data?.days || days;
  const statusLine = [
    `Updated ${lastPoll ? ago(new Date(lastPoll).toISOString(), now) : "just now"}`,
    data?.fetched_at && !data?.sample ? `followers and reach read from Meta ${ago(data.fetched_at, now)}` : null,
  ].filter(Boolean).join(", ");

  return (
    <div data-testid="marketing-dashboard">
      <PageHeader
        title="Marketing"
        subtitle={statusLine}
        actions={
          <>
            <select
              value={days}
              onChange={(e) => setDays(Number(e.target.value))}
              className="h-9 rounded-sm border border-slate-300 bg-white px-2 text-sm"
              aria-label="Period"
              data-testid="mkt-range"
            >
              <option value={7}>Last 7 days</option>
              <option value={28}>Last 28 days</option>
            </select>
            <Button variant="outline" className="rounded-sm" onClick={refresh} disabled={refreshing} data-testid="mkt-refresh">
              <RefreshCw className={`w-4 h-4 mr-1.5 ${refreshing ? "animate-spin" : ""}`} /> Refresh
            </Button>
          </>
        }
      />

      {data?.sample ? (
        <p className="mb-4 -mt-2 text-sm text-amber-800 bg-amber-50 border-l-2 border-amber-400 px-3 py-2" data-testid="mkt-sample-banner">
          Sample numbers, to show the layout. Denplex's own figures appear once the Meta accounts are{" "}
          <Link to="/app/marketing/connections" className="underline">connected</Link>.
        </p>
      ) : null}
      {data?.error ? (
        <p className="mb-4 -mt-2 text-sm text-red-800 bg-red-50 border-l-2 border-red-400 px-3 py-2 flex gap-2">
          <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
          Meta didn't answer the last check, so followers and reach may be out of date. {data.error}
        </p>
      ) : null}

      <Card className="mb-4 grid grid-cols-2 lg:grid-cols-5 divide-x divide-y lg:divide-y-0 divide-slate-100">
        <Figure testid="kpi-fb" color={FB} label="Facebook followers" value={fb.connected ? n(fb.followers) : "—"} hint={data ? (fb.connected ? fb.name : "Not connected") : "Loading…"} />
        <Figure testid="kpi-ig" color={IG} label="Instagram followers" value={ig.connected ? n(ig.followers) : "—"} hint={data ? (ig.connected ? `@${ig.username}` : "Not connected") : "Loading…"} />
        <Figure testid="kpi-reach" color="#475569" label={`People reached, ${period} days`} value={fb.connected || ig.connected ? n(reach) : "—"} hint="Facebook and Instagram together" />
        <Figure testid="kpi-wa" color={WA} label="WhatsApp enquiries" value={wa.connected ? n(wa.enquiry_chats) : "—"} hint={wa.connected ? `of ${n(wa.chats)} chats this week, suppliers left out` : "No chats counted yet"} />
        <Figure testid="kpi-leads" color="#b91c1c" label="Leads from ads" value={n(data?.leads?.meta_ads ?? 0)} hint="Added to Sales, Leads" />
      </Card>

      <div className="grid lg:grid-cols-3 gap-4 mb-4">
        <Section
          className="lg:col-span-2"
          title="People reached each day"
          aside={<span className="flex gap-3">{fb.connected ? <Key color={FB} label="Facebook" /> : null}{ig.connected ? <Key color={IG} label="Instagram" /> : null}</span>}
        >
          <div className="h-60 px-2 pb-3">
            {reachSeries.length ? (
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={reachSeries} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                  <CartesianGrid stroke="#f1f5f9" vertical={false} />
                  <XAxis dataKey="date" tickFormatter={shortDate} tick={{ fontSize: 11, fill: "#94a3b8" }} tickLine={false} axisLine={{ stroke: "#e2e8f0" }} minTickGap={28} />
                  <YAxis tick={{ fontSize: 11, fill: "#94a3b8" }} tickLine={false} axisLine={false} width={40} />
                  <Tooltip labelFormatter={shortDate} formatter={(v) => n(v)} contentStyle={{ borderRadius: 2, borderColor: "#e2e8f0", fontSize: 12 }} />
                  {fb.connected ? <Line type="monotone" dataKey="facebook" name="Facebook" stroke={FB} strokeWidth={2} dot={false} /> : null}
                  {ig.connected ? <Line type="monotone" dataKey="instagram" name="Instagram" stroke={IG} strokeWidth={2} dot={false} /> : null}
                </LineChart>
              </ResponsiveContainer>
            ) : (
              <NotConnected label="Facebook and Instagram" />
            )}
          </div>
        </Section>

        <Section title="WhatsApp this week" aside={wa.connected ? <span className="flex gap-3"><Key color={WA} label="Received" /><Key color="#cbd5e1" label="Sent" /></span> : null}>
          {wa.connected ? (
            <>
              <div className="h-36 px-2">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={wa.series || []} margin={{ top: 8, right: 8, left: 0, bottom: 0 }} barGap={2}>
                    <CartesianGrid stroke="#f1f5f9" vertical={false} />
                    <XAxis dataKey="date" tickFormatter={shortDate} tick={{ fontSize: 10, fill: "#94a3b8" }} tickLine={false} axisLine={{ stroke: "#e2e8f0" }} />
                    <YAxis tick={{ fontSize: 10, fill: "#94a3b8" }} tickLine={false} axisLine={false} width={26} allowDecimals={false} />
                    <Tooltip labelFormatter={shortDate} contentStyle={{ borderRadius: 2, borderColor: "#e2e8f0", fontSize: 12 }} />
                    <Bar dataKey="received" name="Received" fill={WA} />
                    <Bar dataKey="sent" name="Sent" fill="#cbd5e1" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <dl className="grid grid-cols-3 px-4 py-3 mt-1 border-t border-slate-100 text-sm">
                <div><dt className="text-slate-500">Received</dt><dd className="font-semibold text-slate-900">{n(wa.received)}</dd></div>
                <div><dt className="text-slate-500">Delivered</dt><dd className="font-semibold text-slate-900">{wa.delivered_rate == null ? "—" : `${wa.delivered_rate}%`}</dd></div>
                <div><dt className="text-slate-500">Read</dt><dd className="font-semibold text-slate-900">{wa.read_rate == null ? "—" : `${wa.read_rate}%`}</dd></div>
              </dl>
            </>
          ) : (
            <NotConnected label="WhatsApp" />
          )}
        </Section>
      </div>

      <div className="grid lg:grid-cols-3 gap-4 mb-4">
        <Section className="lg:col-span-2" title="What's happening now" aside="chats, comments and ad forms as they arrive">
          {data?.activity?.length ? (
            <ul className="max-h-[440px] overflow-y-auto" data-testid="mkt-activity">
              {data.activity.map((a, i) => {
                const key = `${a.channel}|${a.kind}|${a.at}|${a.who}`;
                return <ActivityRow key={key + i} a={a} now={now} fresh={freshKeys.has(key)} />;
              })}
            </ul>
          ) : (
            <Empty label={loading ? "Loading…" : "Nothing yet. New chats, comments and ad leads appear here as they happen."} />
          )}
        </Section>

        <Section title="Leads from ads" aside={<Link to="/app/leads" className="text-red-700 hover:underline">All leads</Link>}>
          {data?.leads?.recent?.length ? (
            <ul>
              {data.leads.recent.map((l, i) => (
                <li key={l.id || i} className="px-4 py-2.5 border-t border-slate-100 flex justify-between gap-3">
                  <div className="min-w-0">
                    <div className="text-sm font-medium text-slate-900 truncate">{l.name}</div>
                    {l.company ? <div className="text-xs text-slate-500 truncate">{l.company}</div> : null}
                  </div>
                  <div className="text-right shrink-0 text-xs">
                    <div className="text-slate-600 capitalize">{l.status}</div>
                    <div className="text-slate-400">{ago(l.created_at, now)}</div>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <Empty label="No ad leads in this period. Each Lead Ad form filled on Facebook or Instagram becomes a lead in Sales." />
          )}
        </Section>
      </div>

      <PostedResults days={days} now={now} />

      <Section
        title="Recent posts"
        aside={
          <span className="inline-flex rounded-sm border border-slate-200 overflow-hidden">
            {[["instagram", "Instagram"], ["facebook", "Facebook"]].map(([k, label]) => (
              <button
                key={k}
                type="button"
                onClick={() => setPostTab(k)}
                aria-pressed={postTab === k}
                className={`text-xs px-2.5 py-1 ${postTab === k ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-50"}`}
              >
                {label}
              </button>
            ))}
          </span>
        }
      >
        {postTab === "instagram"
          ? (ig.connected ? <PostList posts={ig.posts} color={IG} empty="No posts found" /> : <NotConnected label="Instagram" />)
          : (fb.connected ? <PostList posts={fb.posts} color={FB} empty="No posts found" /> : <NotConnected label="The Facebook Page" />)}
      </Section>

      {canManage && (fb.unavailable?.length || ig.unavailable?.length) && !data?.sample ? (
        <details className="mt-4 text-xs text-slate-500">
          <summary className="cursor-pointer">Some numbers Meta didn't give ({(fb.unavailable?.length || 0) + (ig.unavailable?.length || 0)})</summary>
          <ul className="mt-2 space-y-1">
            {[...(fb.unavailable || []).map((u) => ["Facebook", u]), ...(ig.unavailable || []).map((u) => ["Instagram", u])].map(([c, u], i) => (
              <li key={i}>{c}: {u.metric}: {u.reason}</li>
            ))}
          </ul>
        </details>
      ) : null}
    </div>
  );
}
