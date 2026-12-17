import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import api from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { PageHeader, Card, Empty } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import {
  Facebook, Instagram, MessageCircle, RefreshCw, Users, Eye, UserPlus, ExternalLink,
  Heart, MessageSquare, AtSign, FileInput, Radio, AlertTriangle, Plug,
} from "lucide-react";
import {
  AreaChart, Area, BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, Legend,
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

function Kpi({ icon: Icon, color, label, value, hint, testid }) {
  return (
    <Card className="p-4" data-testid={testid}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500 truncate">{label}</div>
          <div className="font-display text-3xl font-bold text-slate-900 mt-1.5 leading-tight">{value}</div>
          {hint && <div className="text-xs text-slate-500 mt-1 truncate">{hint}</div>}
        </div>
        <div className="rounded-md p-2 shrink-0" style={{ background: `${color}14`, color }}>
          <Icon className="w-5 h-5" />
        </div>
      </div>
    </Card>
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
    <li className={`flex gap-3 px-4 py-3 border-b border-slate-100 last:border-0 transition-colors duration-700 ${fresh ? "bg-amber-50" : ""}`}>
      <div className="rounded-full p-1.5 h-fit shrink-0" style={{ background: `${ch.color}18`, color: ch.color }}>
        <Icon className="w-4 h-4" />
      </div>
      <div className="min-w-0 flex-1">
        <div className="text-sm text-slate-800">
          <span className="font-semibold">{who}</span>
          {tail ? <span className="text-slate-400 ml-1 text-xs">{tail}</span> : null}{" "}
          <span className="text-slate-600">{k.verb}</span>
          {a.kind === "lead" && a.lead_id ? <Link to="/app/leads" className="ml-1 text-red-600 text-xs font-semibold hover:underline">Open in Leads</Link> : null}
        </div>
        {showDetail ? <div className="text-sm text-slate-600 mt-0.5 line-clamp-2">“{a.detail}”</div> : null}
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
        <li key={p.id} className="flex gap-3 px-4 py-3 border-b border-slate-100 last:border-0">
          {p.image ? (
            <img src={p.image} alt="" className="w-12 h-12 rounded object-cover bg-slate-100 shrink-0" loading="lazy" />
          ) : (
            <div className="w-12 h-12 rounded shrink-0" style={{ background: `${color}18` }} />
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
    <div className="text-sm text-slate-500 px-4 py-8 text-center">
      {label} is not connected yet.{" "}
      <Link to="/app/marketing/connections" className="text-red-600 font-semibold hover:underline">See Meta connections</Link>
    </div>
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

  return (
    <div data-testid="marketing-dashboard">
      <PageHeader
        overline="Marketing"
        title="Marketing Dashboard"
        subtitle="Facebook, Instagram and WhatsApp Business in one place. Chats, comments and ad leads appear here within seconds."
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
              <RefreshCw className={`w-4 h-4 mr-1 ${refreshing ? "animate-spin" : ""}`} /> Refresh
            </Button>
          </>
        }
      />

      <div className="flex items-center gap-2 text-xs text-slate-500 -mt-3 mb-4">
        <span className="relative flex h-2 w-2">
          <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
          <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500" />
        </span>
        <Radio className="w-3 h-3" />
        <span>Live. Checked {lastPoll ? ago(new Date(lastPoll).toISOString(), now) : "…"}</span>
        {data?.fetched_at && !data?.sample ? <span>· followers and reach from Meta {ago(data.fetched_at, now)}</span> : null}
      </div>

      {data?.sample ? (
        <div className="mb-4 rounded-sm border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900 flex items-start gap-2" data-testid="mkt-sample-banner">
          <Plug className="w-4 h-4 mt-0.5 shrink-0" />
          <div>
            These are <b>sample numbers</b> so you can see the layout. Denplex's own data shows here once the Meta accounts are connected.{" "}
            <Link to="/app/marketing/connections" className="font-semibold underline">Meta connections</Link>
          </div>
        </div>
      ) : null}
      {data?.error ? (
        <div className="mb-4 rounded-sm border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800 flex items-start gap-2">
          <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
          <div>Meta didn't answer the last check, so followers and reach may be out of date. Reason: {data.error}</div>
        </div>
      ) : null}

      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 mb-4">
        <Kpi testid="kpi-fb" icon={Facebook} color={FB} label="Facebook followers" value={fb.connected ? n(fb.followers) : "—"} hint={fb.connected ? fb.name : "Not connected"} />
        <Kpi testid="kpi-ig" icon={Instagram} color={IG} label="Instagram followers" value={ig.connected ? n(ig.followers) : "—"} hint={ig.connected ? `@${ig.username}` : "Not connected"} />
        <Kpi testid="kpi-reach" icon={Eye} color="#0f172a" label={`Reach, ${data?.days || days} days`} value={fb.connected || ig.connected ? n(reach) : "—"} hint="People who saw a post, FB + IG" />
        <Kpi testid="kpi-wa" icon={MessageCircle} color={WA} label="WhatsApp enquiries" value={wa.connected ? n(wa.enquiry_chats) : "—"} hint={wa.connected ? `${n(wa.chats)} chats in 7 days, suppliers left out` : "No WhatsApp events yet"} />
        <Kpi testid="kpi-leads" icon={UserPlus} color="#dc2626" label="Leads from ads" value={n(data?.leads?.meta_ads ?? 0)} hint="Added to Sales → Leads" />
      </div>

      <div className="grid lg:grid-cols-3 gap-4 mb-4">
        <Card className="lg:col-span-2">
          <div className="px-4 pt-4 pb-1 flex items-center justify-between">
            <div className="text-sm font-semibold text-slate-800">Reach per day</div>
            <div className="text-xs text-slate-500">Facebook and Instagram</div>
          </div>
          <div className="h-64 px-2 pb-3">
            {reachSeries.length ? (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={reachSeries} margin={{ top: 10, right: 10, left: 0, bottom: 0 }}>
                  <defs>
                    <linearGradient id="gFb" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={FB} stopOpacity={0.25} /><stop offset="100%" stopColor={FB} stopOpacity={0} /></linearGradient>
                    <linearGradient id="gIg" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={IG} stopOpacity={0.25} /><stop offset="100%" stopColor={IG} stopOpacity={0} /></linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                  <XAxis dataKey="date" tickFormatter={shortDate} tick={{ fontSize: 11, fill: "#64748b" }} minTickGap={24} />
                  <YAxis tick={{ fontSize: 11, fill: "#64748b" }} width={40} />
                  <Tooltip labelFormatter={shortDate} formatter={(v) => n(v)} />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  {fb.connected ? <Area type="monotone" dataKey="facebook" name="Facebook" stroke={FB} fill="url(#gFb)" strokeWidth={2} /> : null}
                  {ig.connected ? <Area type="monotone" dataKey="instagram" name="Instagram" stroke={IG} fill="url(#gIg)" strokeWidth={2} /> : null}
                </AreaChart>
              </ResponsiveContainer>
            ) : (
              <NotConnected label="Facebook and Instagram" />
            )}
          </div>
        </Card>

        <Card>
          <div className="px-4 pt-4 pb-1 flex items-center justify-between">
            <div className="text-sm font-semibold text-slate-800">WhatsApp, last 7 days</div>
            <MessageCircle className="w-4 h-4" style={{ color: WA }} />
          </div>
          {wa.connected ? (
            <>
              <div className="h-40 px-2">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={wa.series || []} margin={{ top: 10, right: 6, left: 0, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                    <XAxis dataKey="date" tickFormatter={shortDate} tick={{ fontSize: 10, fill: "#64748b" }} />
                    <YAxis tick={{ fontSize: 10, fill: "#64748b" }} width={28} allowDecimals={false} />
                    <Tooltip labelFormatter={shortDate} />
                    <Bar dataKey="received" name="Received" fill={WA} radius={[2, 2, 0, 0]} />
                    <Bar dataKey="sent" name="Sent" fill="#94a3b8" radius={[2, 2, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <div className="grid grid-cols-3 gap-2 px-4 py-3 border-t border-slate-100 text-center">
                <div><div className="text-lg font-bold text-slate-900">{n(wa.received)}</div><div className="text-[11px] text-slate-500">received</div></div>
                <div><div className="text-lg font-bold text-slate-900">{wa.delivered_rate == null ? "—" : `${wa.delivered_rate}%`}</div><div className="text-[11px] text-slate-500">delivered</div></div>
                <div><div className="text-lg font-bold text-slate-900">{wa.read_rate == null ? "—" : `${wa.read_rate}%`}</div><div className="text-[11px] text-slate-500">read</div></div>
              </div>
            </>
          ) : (
            <NotConnected label="WhatsApp" />
          )}
        </Card>
      </div>

      <div className="grid lg:grid-cols-3 gap-4">
        <Card className="lg:col-span-1">
          <div className="px-4 py-3 border-b border-slate-100 flex items-center justify-between">
            <div className="text-sm font-semibold text-slate-800">Live activity</div>
            <div className="text-xs text-slate-500">newest first</div>
          </div>
          {data?.activity?.length ? (
            <ul className="max-h-[420px] overflow-y-auto" data-testid="mkt-activity">
              {data.activity.map((a, i) => {
                const key = `${a.channel}|${a.kind}|${a.at}|${a.who}`;
                return <ActivityRow key={key + i} a={a} now={now} fresh={freshKeys.has(key)} />;
              })}
            </ul>
          ) : (
            <Empty label={loading ? "Loading…" : "Nothing yet. Comments, chats and ad leads show up here as they happen."} />
          )}
        </Card>

        <Card>
          <div className="px-4 py-3 border-b border-slate-100 flex items-center gap-1">
            {[["instagram", "Instagram posts", IG], ["facebook", "Facebook posts", FB]].map(([k, label, c]) => (
              <button
                key={k}
                type="button"
                onClick={() => setPostTab(k)}
                className={`text-sm px-2.5 py-1 rounded-sm font-medium ${postTab === k ? "text-white" : "text-slate-600 hover:bg-slate-100"}`}
                style={postTab === k ? { background: c } : undefined}
              >
                {label}
              </button>
            ))}
          </div>
          {postTab === "instagram"
            ? (ig.connected ? <PostList posts={ig.posts} color={IG} empty="No posts found" /> : <NotConnected label="Instagram" />)
            : (fb.connected ? <PostList posts={fb.posts} color={FB} empty="No posts found" /> : <NotConnected label="The Facebook Page" />)}
        </Card>

        <Card>
          <div className="px-4 py-3 border-b border-slate-100 flex items-center justify-between">
            <div className="text-sm font-semibold text-slate-800">Leads from Facebook and Instagram ads</div>
            <Users className="w-4 h-4 text-slate-400" />
          </div>
          {data?.leads?.recent?.length ? (
            <ul>
              {data.leads.recent.map((l, i) => (
                <li key={l.id || i} className="px-4 py-3 border-b border-slate-100 last:border-0 flex justify-between gap-3">
                  <div className="min-w-0">
                    <div className="text-sm font-semibold text-slate-800 truncate">{l.name}</div>
                    {l.company ? <div className="text-xs text-slate-500 truncate">{l.company}</div> : null}
                  </div>
                  <div className="text-right shrink-0">
                    <div className="text-[11px] uppercase font-semibold text-slate-500">{l.status}</div>
                    <div className="text-xs text-slate-400">{ago(l.created_at, now)}</div>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <Empty label="No ad leads in this period." />
          )}
          <div className="px-4 py-3 border-t border-slate-100 text-xs text-slate-500">
            Every Lead Ad form becomes a new lead in{" "}
            <Link to="/app/leads" className="text-red-600 font-semibold hover:underline">Sales → Leads</Link>, ready for the sales team.
          </div>
        </Card>
      </div>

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
