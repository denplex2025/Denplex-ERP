import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import api from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Factory, AlertTriangle, ClipboardCheck, Truck, PackageX,
  TrendingUp, TrendingDown, IndianRupee, ArrowRight, Gauge,
} from "lucide-react";
import {
  AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid,
  PieChart, Pie, Cell,
} from "recharts";
import WorkflowBar from "@/components/erp/WorkflowBar";
import StatusBadge from "@/components/erp/StatusBadge";
import { PageHeader, fmtDate } from "@/components/erp/Primitives";
import { todayISO } from "@/lib/dates";
import { inrShort, qty } from "@/lib/currency";

const fmtINR = (n) =>
  new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 }).format(n || 0);

// M.4b hotfix: defensive array coercion — backend may return non-arrays
const asArr = (v) => Array.isArray(v) ? v : [];

// Lightweight skeleton pieces so every section keeps its final size/position from first paint —
// nothing gets inserted or removed once its data arrives, only the skeleton fades into real
// content. This is what fixes the "dashboard loads once, then re-arranges itself" complaint:
// previously the Sales Trend and Recent Work Orders cards didn't exist in the DOM at all until
// their fetch resolved, so the whole page visibly jumped/reflowed as each of the 4 independent
// API calls landed at different times.
const Skel = ({ className = "" }) => <div className={`bg-slate-200 rounded animate-pulse ${className}`} />;

function MetricTile({ icon: Icon, label, value, sublabel, color = "slate", to, loading, failed }) {
  if (failed) { value = "—"; sublabel = "Could not load"; color = "slate"; }
  const colorMap = {
    blue:    { bg: "bg-blue-50",    text: "text-blue-700",    icon: "text-blue-600",    border: "border-l-blue-500" },
    red:     { bg: "bg-red-50",     text: "text-red-700",     icon: "text-red-600",     border: "border-l-red-600" },
    amber:   { bg: "bg-amber-50",   text: "text-amber-700",   icon: "text-amber-600",   border: "border-l-amber-500" },
    emerald: { bg: "bg-emerald-50", text: "text-emerald-700", icon: "text-emerald-600", border: "border-l-emerald-500" },
    slate:   { bg: "bg-slate-50",   text: "text-slate-700",   icon: "text-slate-600",   border: "border-l-slate-400" },
  };
  const c = colorMap[color] || colorMap.slate;
  const inner = (
    <Card className={`border-l-4 ${c.border} hover:shadow-md hover:-translate-y-0.5 transition-all duration-150`}>
      <CardContent className="p-4">
        <div className="flex items-start justify-between">
          <div className="flex-1 min-w-0">
            <div className="text-xs font-medium text-slate-500 uppercase tracking-wider leading-tight">{label}</div>
            {loading ? <Skel className="h-8 w-14 mt-1.5" /> : <div className={`text-3xl font-bold ${c.text} mt-1 leading-tight`}>{value}</div>}
            {sublabel && !loading && <div className="text-xs text-slate-500 mt-1 truncate">{sublabel}</div>}
            {loading && <Skel className="h-3 w-20 mt-1.5" />}
          </div>
          <div className={`${c.bg} ${c.icon} rounded-lg p-1.5 ml-1.5 flex-shrink-0`}>
            <Icon className="w-4 h-4" />
          </div>
        </div>
      </CardContent>
    </Card>
  );
  return to && !loading ? <Link to={to} className="block">{inner}</Link> : inner;
}

export default function Dashboard() {
  const [shopfloor, setShopfloor] = useState(null);
  const [failed, setFailed] = useState({});   // parts that did not load: shown as such, never as zero
  const [stats, setStats] = useState({
    receivable: 0, payable: 0, today_sales: 0, month_sales: 0,
    recent_wo: [], low_stock: [], sales_trend: [],
  });
  // Each of the 4 dashboard endpoints resolves independently and at a different speed — these
  // flags let each section show its own skeleton until its own data is in, instead of the whole
  // page flashing zeros then popping to real numbers.
  const [loadingRP, setLoadingRP] = useState(true);
  const [loadingTrend, setLoadingTrend] = useState(true);
  const [loadingWO, setLoadingWO] = useState(true);

  useEffect(() => {
    // Each part loads on its own; one that takes longer than this is shown as not loaded.
    const withTimeout = (p, ms = 25000) =>
      Promise.race([p, new Promise((_, rej) => setTimeout(() => rej(new Error("timeout")), ms))]);

    const miss = (part) => (e) => { console.warn(`${part} slow/failed:`, e.message); setFailed((f) => ({ ...f, [part]: true })); };

    withTimeout(api.get("/dashboard/shopfloor", { silent: true }))
      .then((r) => setShopfloor(r.data))
      .catch(miss("shopfloor"));

    // BUG FIX (2026-08-18): this used to call a single /dashboard/summary endpoint that was never
    // implemented in the backend — it always 404'd, silently swallowed by the .catch() below, so
    // the entire Financial Snapshot section (Receivable/Payable/Today Sales/Month Sales) and the
    // Sales Trend chart sat at their hardcoded zero/empty defaults forever. Replaced with the three
    // real endpoints that already exist and cover the same data, and derived today/month sales from
    // the trend series client-side since no endpoint computes those directly.
    withTimeout(api.get("/dashboard/stats", { silent: true }))
      .then((r) => setStats((s) => ({
        ...s,
        recent_wo: r.data?.recent_wo || [],
        low_stock: r.data?.low_stock_items || [],
      })))
      .catch(miss("wo"))
      .finally(() => setLoadingWO(false));

    withTimeout(api.get("/dashboard/receivable-payable", { silent: true }))
      .then((r) => setStats((s) => ({
        ...s,
        receivable: r.data?.receivable_total || 0,
        payable: r.data?.payable_total || 0,
      })))
      .catch(miss("rp"))
      .finally(() => setLoadingRP(false));

    withTimeout(api.get("/dashboard/sales-trend", { silent: true, params: { days: 30 } }))
      .then((r) => {
        const series = Array.isArray(r.data?.series) ? r.data.series : [];
        const todayIso = todayISO();
        const monthPrefix = todayIso.slice(0, 7);
        const today_sales = series.find((d) => d.date === todayIso)?.total || 0;
        const month_sales = series.filter((d) => (d.date || "").startsWith(monthPrefix))
          .reduce((sum, d) => sum + (Number(d.total) || 0), 0);
        setStats((s) => ({
          ...s,
          today_sales,
          month_sales,
          sales_trend: series.map((d) => ({ date: d.date, amount: d.total })),
        }));
      })
      .catch(miss("trend"))
      .finally(() => setLoadingTrend(false));
  }, []);

  const shopfloorLoading = shopfloor === null && !failed.shopfloor;
  const m = shopfloor || {};
  const late = asArr(m.delayed_list);
  const low = asArr(m.low_stock_top);
  const stages = asArr(m.workflow_stages);
  const activeWO =
    (stages.find((s) => s.key === "in_progress")?.count || 0) +
    (stages.find((s) => s.key === "planned")?.count || 0);
  const qcPending = stages.find((s) => s.key === "qc")?.count || 0;
  const completedToday = m.completed_today ?? stages.find((s) => s.key === "completed")?.count ?? 0;

  const rpTotal = (stats.receivable || 0) + (stats.payable || 0);
  const rpPie = rpTotal > 0
    ? [
        { name: "Receivable", value: stats.receivable, fill: "#10b981" },
        { name: "Payable", value: stats.payable, fill: "#ef4444" },
      ]
    : [];

  return (
    <div className="space-y-6">
      <PageHeader
        overline={new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" })}
        title="Dashboard"
        subtitle="Shop floor, money in and out, and what needs attention today."
      />
      {shopfloorLoading ? <Skel className="h-[118px] w-full" /> : <WorkflowBar stages={stages} />}

      <div>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-sm font-semibold text-slate-600 uppercase tracking-wider">Shop Floor</h2>
          <Link to="/app/work-orders" className="text-xs text-blue-600 hover:underline flex items-center gap-1">
            All work orders <ArrowRight className="w-3 h-3" />
          </Link>
        </div>
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
          <MetricTile icon={Factory} label="Active WO" value={activeWO} loading={shopfloorLoading} failed={failed.shopfloor}
            sublabel={`${stages.find((s) => s.key === "in_progress")?.count || 0} running`}
            color="blue" to="/app/work-orders" />
          <MetricTile icon={AlertTriangle} label="Delayed Jobs" loading={shopfloorLoading} failed={failed.shopfloor}
            value={m.delayed_jobs || 0}
            sublabel={m.delayed_jobs ? "Past due date" : "On schedule"}
            color={m.delayed_jobs ? "red" : "slate"}
            to="/app/work-orders?show=late" />
          <MetricTile icon={ClipboardCheck} label="QC Pending" value={qcPending} loading={shopfloorLoading} failed={failed.shopfloor}
            sublabel={qcPending ? "Awaiting inspection" : "Clear"}
            color={qcPending ? "amber" : "slate"} to="/app/qc" />
          <MetricTile icon={Truck} label="Today Dispatches" loading={shopfloorLoading} failed={failed.shopfloor}
            value={m.today_dispatches || 0}
            sublabel={completedToday ? `${completedToday} completed today` : "—"}
            color="emerald" to="/app/docs/delivery-challans" />
          <MetricTile icon={PackageX} label="Material Shortage" loading={shopfloorLoading} failed={failed.shopfloor}
            value={m.material_shortage || 0}
            sublabel={m.material_shortage ? "Below reorder" : "Adequate"}
            color={m.material_shortage ? "red" : "slate"}
            to="/app/inventory?show=low" />
          <MetricTile icon={Gauge} label="Machine Util" loading={shopfloorLoading} failed={failed.shopfloor}
            value={m.machine_utilization_pct == null ? "—" : `${m.machine_utilization_pct}%`}
            sublabel={m.machines_total ? `${m.machines_running || 0}/${m.machines_total} running` : "Add machines"}
            color={m.machine_utilization_pct == null ? "slate" : (m.machine_utilization_pct >= 70 ? "emerald" : (m.machine_utilization_pct >= 40 ? "amber" : "red"))}
            to="/app/planning" />
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-semibold flex items-center justify-between">
              <span>Delayed Jobs</span>
              {!shopfloorLoading && m.delayed_jobs > 0 && (
                <StatusBadge status="delayed" label={`${m.delayed_jobs} ${m.delayed_jobs === 1 ? "job" : "jobs"}`} />
              )}
            </CardTitle>
          </CardHeader>
          <CardContent>
            {shopfloorLoading ? (
              <div className="space-y-2">
                {[0, 1, 2].map((i) => <Skel key={i} className="h-6 w-full" />)}
              </div>
            ) : late.length === 0 ? (
              <div className="text-xs text-slate-400 py-6 text-center">{failed.shopfloor ? "Could not load" : "No delayed jobs"}</div>
            ) : (
              <div className="space-y-2">
                {late.map((j, i) => (
                  <div key={i} className="flex items-center justify-between text-xs border-b border-slate-100 pb-1">
                    <div className="flex-1 min-w-0">
                      <div className="font-medium text-slate-700 truncate">{j.code}</div>
                      <div className="text-slate-500 truncate">{[j.product, j.customer_name, j.due_date && `due ${fmtDate(j.due_date)}`].filter(Boolean).join(" · ")}</div>
                    </div>
                    <StatusBadge status={j.status || "delayed"} />
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-semibold flex items-center justify-between">
              <span>Material Shortage</span>
              {!shopfloorLoading && m.material_shortage > 0 && (
                <StatusBadge status="overdue" label={`${m.material_shortage} ${m.material_shortage === 1 ? "item" : "items"}`} />
              )}
            </CardTitle>
          </CardHeader>
          <CardContent>
            {shopfloorLoading ? (
              <div className="space-y-2">
                {[0, 1, 2].map((i) => <Skel key={i} className="h-6 w-full" />)}
              </div>
            ) : low.length === 0 ? (
              <div className="text-xs text-slate-400 py-6 text-center">{failed.shopfloor ? "Could not load" : "No shortages"}</div>
            ) : (
              <div className="space-y-2">
                {low.map((it, i) => (
                  <div key={i} className="flex items-center justify-between text-xs border-b border-slate-100 pb-1">
                    <div className="flex-1 min-w-0">
                      <div className="font-medium text-slate-700 truncate">{it.name || it.sku}</div>
                      <div className="text-slate-500">Stock: {qty(it.qty_on_hand)} / Reorder: {it.reorder_level ?? "—"}</div>
                    </div>
                    <StatusBadge status="rejected" label="LOW" />
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Sales Trend now always renders in place (used to only mount once data arrived, which was
          part of the page-reflow complaint) — a skeleton fills the exact h-56 chart area until the
          fetch resolves, then either the real chart or a stable "no data" state takes its place. */}
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-sm font-semibold">Sales Trend (last 30 days)</CardTitle>
        </CardHeader>
        <CardContent className="h-56">
          {loadingTrend ? (
            <Skel className="h-full w-full" />
          ) : asArr(stats.sales_trend).length > 0 ? (
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={asArr(stats.sales_trend)}>
                <defs>
                  <linearGradient id="salesG" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#3b82f6" stopOpacity={0.4} />
                    <stop offset="95%" stopColor="#3b82f6" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="date" fontSize={10} stroke="#64748b" />
                <YAxis fontSize={10} stroke="#64748b" tickFormatter={inrShort} />
                <Tooltip formatter={(v) => `₹${fmtINR(v)}`} />
                <Area type="monotone" dataKey="amount" stroke="#3b82f6" fill="url(#salesG)" />
              </AreaChart>
            </ResponsiveContainer>
          ) : (
            <div className="h-full flex items-center justify-center text-xs text-slate-400">{failed.trend ? "Could not load" : "No sales in the last 30 days"}</div>
          )}
        </CardContent>
      </Card>

      <div>
        <h2 className="text-sm font-semibold text-slate-600 uppercase tracking-wider mb-3">Financial Snapshot</h2>
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
          <div className="lg:col-span-2 grid grid-cols-1 md:grid-cols-2 gap-3">
            <Card className="border-l-4 border-l-emerald-500">
              <CardContent className="p-4">
                <div className="flex items-center justify-between mb-1">
                  <div className="text-xs font-medium text-slate-500 uppercase tracking-wider">Receivable</div>
                  <TrendingUp className="w-4 h-4 text-emerald-600" />
                </div>
                {loadingRP ? <Skel className="h-8 w-28 mb-1" /> : (
                  <div className="text-2xl font-bold text-emerald-700 flex items-center">
                    {failed.rp ? "—" : <><IndianRupee className="w-5 h-5" />{fmtINR(stats.receivable)}</>}
                  </div>
                )}
                <Link to="/app/payments-in" className="text-xs text-blue-600 hover:underline">Manage payments →</Link>
              </CardContent>
            </Card>

            <Card className="border-l-4 border-l-red-500">
              <CardContent className="p-4">
                <div className="flex items-center justify-between mb-1">
                  <div className="text-xs font-medium text-slate-500 uppercase tracking-wider">Payable</div>
                  <TrendingDown className="w-4 h-4 text-red-600" />
                </div>
                {loadingRP ? <Skel className="h-8 w-28 mb-1" /> : (
                  <div className="text-2xl font-bold text-red-700 flex items-center">
                    {failed.rp ? "—" : <><IndianRupee className="w-5 h-5" />{fmtINR(stats.payable)}</>}
                  </div>
                )}
                <Link to="/app/payments-out" className="text-xs text-blue-600 hover:underline">Manage payments →</Link>
              </CardContent>
            </Card>

            <Card>
              <CardContent className="p-4">
                <div className="text-xs font-medium text-slate-500 uppercase tracking-wider mb-1">Today Sales</div>
                {loadingTrend ? <Skel className="h-8 w-28 mb-1" /> : (
                  <div className="text-2xl font-bold text-slate-700 flex items-center">
                    {failed.trend ? "—" : <><IndianRupee className="w-5 h-5" />{fmtINR(stats.today_sales)}</>}
                  </div>
                )}
                <div className="text-xs text-slate-400 mt-1">Invoices issued today</div>
              </CardContent>
            </Card>

            <Card>
              <CardContent className="p-4">
                <div className="text-xs font-medium text-slate-500 uppercase tracking-wider mb-1">Month Sales</div>
                {loadingTrend ? <Skel className="h-8 w-28 mb-1" /> : (
                  <div className="text-2xl font-bold text-slate-700 flex items-center">
                    {failed.trend ? "—" : <><IndianRupee className="w-5 h-5" />{fmtINR(stats.month_sales)}</>}
                  </div>
                )}
                <div className="text-xs text-slate-400 mt-1">This month to date</div>
              </CardContent>
            </Card>
          </div>

          {/* Receivable vs Payable split, at a glance — the one spot on this page that was pure
              numbers with no visual, per the "use charts wherever needed" ask. */}
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm font-semibold">Receivable vs Payable</CardTitle>
            </CardHeader>
            <CardContent className="h-[calc(100%-2.5rem)] flex items-center justify-center">
              {loadingRP ? (
                <Skel className="h-28 w-28 rounded-full" />
              ) : rpPie.length === 0 ? (
                <div className="text-xs text-slate-400 text-center py-6">{failed.rp ? "Could not load" : "No receivable or payable on record"}</div>
              ) : (
                <div className="w-full h-40 flex items-center gap-3">
                  <ResponsiveContainer width="60%" height="100%">
                    <PieChart>
                      <Pie data={rpPie} dataKey="value" nameKey="name" innerRadius={35} outerRadius={60} paddingAngle={3}>
                        {rpPie.map((entry, i) => <Cell key={i} fill={entry.fill} />)}
                      </Pie>
                      <Tooltip formatter={(v) => `₹${fmtINR(v)}`} />
                    </PieChart>
                  </ResponsiveContainer>
                  <div className="space-y-2 text-xs">
                    <div className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-full bg-emerald-500 inline-block" /> Receivable <span className="text-slate-400">({Math.round((stats.receivable / rpTotal) * 100)}%)</span></div>
                    <div className="flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded-full bg-red-500 inline-block" /> Payable <span className="text-slate-400">({Math.round((stats.payable / rpTotal) * 100)}%)</span></div>
                  </div>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      </div>

      {/* Recent Work Orders — same treatment as Sales Trend, always mounted so it doesn't pop the
          page layout down once /dashboard/stats resolves. */}
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-sm font-semibold flex items-center justify-between">
            <span>Recent Work Orders</span>
            <Link to="/app/work-orders" className="text-xs text-blue-600 hover:underline">See all</Link>
          </CardTitle>
        </CardHeader>
        <CardContent>
          {loadingWO ? (
            <div className="space-y-2">
              {[0, 1, 2, 3].map((i) => <Skel key={i} className="h-5 w-full" />)}
            </div>
          ) : asArr(stats.recent_wo).length === 0 ? (
            <div className="text-xs text-slate-400 py-6 text-center">{failed.wo ? "Could not load" : "No recent work orders"}</div>
          ) : (
            <div className="space-y-1">
              {asArr(stats.recent_wo).slice(0, 6).map((wo, i) => (
                <div key={i} className="flex items-center justify-between text-xs border-b border-slate-100 pb-1">
                  <div className="flex-1 min-w-0 grid grid-cols-3 gap-2">
                    <span className="font-medium text-slate-700 truncate">{wo.code}</span>
                    <span className="text-slate-500 truncate">{wo.product || "—"}</span>
                    <span className="text-slate-400 truncate">{wo.customer_name || ""}</span>
                  </div>
                  <StatusBadge status={wo.status} />
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
