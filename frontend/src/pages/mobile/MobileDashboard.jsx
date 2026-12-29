import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "@/lib/auth";
import { inr, inrShort } from "@/lib/mobileData";
import { qty } from "@/lib/currency";
import { canSeeMoney, MASKED_AMOUNT } from "@/lib/roleAccess";
import { BarChart, Bar, XAxis, ResponsiveContainer, Cell } from "recharts";
import { TrendingDown, TrendingUp, ChevronRight, ChevronDown, PackageX } from "lucide-react";
import { useMobileData } from "./MobileDataContext";
import { PullToRefresh, SkeletonList, haptic } from "./mobileKit";

export default function MobileDashboard() {
  const nav = useNavigate();
  const { user } = useAuth();
  const showMoney = canSeeMoney(user);
  const money = (n) => (showMoney ? inr(n) : MASKED_AMOUNT);
  const { data: d, loading, refreshing, refresh } = useMobileData();

  // Which of the last six months the sale overview shows. Starts on this month; tap a bar to change.
  const [sel, setSel] = useState(null);
  const [stockOpen, setStockOpen] = useState(false);
  const trend = d?.trend || [];
  useEffect(() => { if (sel === null && trend.length) setSel(trend.length - 1); }, [trend.length, sel]);

  if (loading && !d) return <div className="px-3 pt-3"><SkeletonList rows={4} tall /></div>;
  if (!d) return <div className="text-center text-sm text-neutral-400 py-16">Couldn't load the dashboard. Pull down to try again.</div>;

  const i = sel === null ? trend.length - 1 : Math.min(sel, trend.length - 1);
  const cur = trend[i];
  const prev = i > 0 ? trend[i - 1] : null;
  const pctChange = prev && prev.amount ? Math.round(((cur.amount - prev.amount) / prev.amount) * 100) : null;
  const isThisMonth = i === trend.length - 1;
  const overdue = d.transactions.filter((t) => t.overdueDays > 0);

  const pick = (raw) => {
    const idx = Number(raw);
    if (raw == null || raw === "" || Number.isNaN(idx) || idx < 0 || idx >= trend.length) return;
    haptic(); setSel(idx);
  };

  return (
    <PullToRefresh onRefresh={refresh} refreshing={refreshing && !loading}>
      <div className="px-3 pt-3 space-y-3">
        {/* You'll Get / You'll Give — amounts only for admin/accountant/ca */}
        <div className="grid grid-cols-2 gap-3">
          <Tile label="You'll Get" value={money(d.receivableTotal)} icon={<TrendingUp className="h-4 w-4 text-emerald-600" />} onClick={() => nav("/app/payments-in")} />
          <Tile label="You'll Give" value={money(d.payableTotal)} icon={<TrendingDown className="h-4 w-4 text-red-600" />} onClick={() => nav("/app/payments-out")} tone="red" />
        </div>

        {/* Sale overview — purely financial, hidden outright for roles that shouldn't see revenue
            figures rather than shown with masked numbers. Tap a month's bar to see that month. */}
        {showMoney && cur && (
          <div className="bg-white rounded-xl p-4 border border-neutral-200">
            <div className="flex items-baseline justify-between">
              <div className="text-sm font-semibold text-neutral-700">Sales · {cur.month}{isThisMonth ? " (this month)" : ""}</div>
              {!isThisMonth && (
                <button onClick={() => pick(trend.length - 1)} className="text-[11px] font-semibold text-red-600">This month</button>
              )}
            </div>
            <div className="mt-2">
              <div className="text-2xl font-bold text-neutral-900 tabular-nums">{inr(cur.amount)}</div>
              <div className="flex items-center gap-2 mt-0.5 text-xs">
                <span className="text-neutral-500">{cur.count} invoice{cur.count === 1 ? "" : "s"}</span>
                {pctChange !== null && (
                  <span className={`inline-flex items-center gap-0.5 font-medium ${pctChange >= 0 ? "text-emerald-600" : "text-red-500"}`}>
                    {pctChange >= 0 ? <TrendingUp className="h-3 w-3" /> : <TrendingDown className="h-3 w-3" />}
                    {Math.abs(pctChange)}% vs {prev.month}
                  </span>
                )}
              </div>
            </div>
            <div className="h-32 mt-3 -mx-1">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={trend} margin={{ top: 14, right: 4, left: 4, bottom: 0 }} onClick={(e) => pick(e?.activeTooltipIndex ?? e?.activeIndex)}>
                  <XAxis dataKey="month" fontSize={10} stroke="#a3a3a3" axisLine={false} tickLine={false} />
                  <Bar
                    dataKey="amount"
                    radius={[4, 4, 0, 0]}
                    onClick={(_, idx) => pick(idx)}
                    label={{ position: "top", fontSize: 9, fill: "#737373", formatter: (v) => (v ? inrShort(v) : "") }}
                  >
                    {trend.map((_, idx) => (
                      <Cell key={idx} cursor="pointer" fill={idx === i ? "#dc2626" : "#e5e5e5"} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div className="grid grid-cols-2 gap-3 mt-2 pt-3 border-t border-neutral-100">
              <button onClick={() => nav("/app/purchase-bills")} className="text-left">
                <div className="text-[10px] text-neutral-400 uppercase">Purchases ({cur.month})</div>
                <div className="font-semibold text-sm tabular-nums">{inr(cur.purchases)}</div>
              </button>
              <button onClick={() => nav("/app/expenses")} className="text-left">
                <div className="text-[10px] text-neutral-400 uppercase">Expenses ({cur.month})</div>
                <div className="font-semibold text-sm tabular-nums">{inr(cur.expenses)}</div>
              </button>
            </div>
          </div>
        )}

        {/* Stock — item counts stay visible to everyone (production/QC need this); stock valuation
            (₹) is a financial figure and stays masked for non-finance roles. */}
        <div className="bg-white rounded-xl border border-neutral-200 overflow-hidden">
          <button onClick={() => nav("/m/items")} className="w-full p-4 grid grid-cols-2 gap-3 text-left active:bg-neutral-50">
            <div><div className="text-[10px] text-neutral-400 uppercase">Stock Value</div><div className="font-bold text-emerald-600 tabular-nums">{money(d.stockValue)}</div></div>
            <div className="flex items-start justify-between">
              <div><div className="text-[10px] text-neutral-400 uppercase">No. of Items</div><div className="font-bold text-neutral-900 tabular-nums">{d.items.length}</div></div>
              <ChevronRight className="h-4 w-4 text-neutral-300 mt-2" />
            </div>
          </button>
          {d.lowStock.length > 0 && (
            <div className="border-t border-neutral-100">
              <button
                onClick={() => { haptic(); setStockOpen((o) => !o); }}
                className="w-full flex items-center justify-between px-4 py-2.5 text-xs font-semibold text-amber-700 active:bg-neutral-50"
              >
                <span className="flex items-center gap-1.5"><PackageX className="h-3.5 w-3.5" /> Low Stock Items ({d.lowStock.length})</span>
                <ChevronDown className={`h-4 w-4 transition-transform ${stockOpen ? "rotate-180" : ""}`} />
              </button>
              <div className="px-4 pb-2">
                {d.lowStock.slice(0, stockOpen ? 25 : 3).map((it, idx) => (
                  <div key={it.id || idx} className="flex items-center justify-between text-xs py-1">
                    <span className="text-neutral-600 truncate mr-2">{it.name}</span>
                    <span className="text-red-500 font-medium flex-shrink-0 tabular-nums">{qty(it.stock)} {it.uom} <span className="text-neutral-400 font-normal">of {qty(it.level)}</span></span>
                  </div>
                ))}
                {stockOpen && d.lowStock.length > 25 && (
                  <button onClick={() => nav("/m/items", { state: { filter: "low" } })} className="text-xs font-semibold text-red-600 py-1.5">
                    See all {d.lowStock.length} in Items
                  </button>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Open Sale / Purchase Transactions — counts visible to everyone; ₹ masked for non-finance roles */}
        <Section title="Open Transactions">
          <Row label="Unpaid sales" count={d.openInvoices.length} amount={money(sumOf(d.openInvoices, "balance"))} onClick={() => nav("/app/invoices")} />
          <Row label="Unpaid purchases" count={d.openBills.length} amount={money(sumOf(d.openBills, "balance"))} tone="red" onClick={() => nav("/app/purchase-bills")} />
          {overdue.length > 0 && (
            <Row label="Past due date (sales and bills)" count={overdue.length} amount={money(sumOf(overdue, "balance"))} tone="red" onClick={() => nav("/m", { state: { filter: "overdue" } })} />
          )}
        </Section>

        {/* Open Cheques */}
        {(d.receivedCheques.length > 0 || d.paidCheques.length > 0) && (
          <Section title="Open Cheques">
            <Row label="Received Cheques" count={d.receivedCheques.length} amount={money(sumOf(d.receivedCheques, "amount"))} onClick={() => nav("/app/bank-cash")} />
            <Row label="Paid Cheques" count={d.paidCheques.length} amount={money(sumOf(d.paidCheques, "amount"))} tone="red" onClick={() => nav("/app/bank-cash")} />
          </Section>
        )}

        {/* Expenses — purely financial line items, hidden outright for non-finance roles. The bar
            under each category shows its share of the top category. */}
        {showMoney && d.expenseBreakdown.length > 0 && (
          <div className="bg-white rounded-xl p-4 border border-neutral-200 mb-4">
            <div className="flex items-center justify-between mb-2">
              <div className="text-sm font-semibold text-neutral-700">Top expenses</div>
              <button onClick={() => nav("/app/expenses")} className="text-xs text-red-600 font-semibold">See All</button>
            </div>
            {d.expenseBreakdown.map((e, idx) => {
              const max = d.expenseBreakdown[0].amount || 1;
              return (
                <div key={idx} className="py-1.5">
                  <div className="flex items-center justify-between text-sm">
                    <span className="text-neutral-600 truncate mr-2">{e.name}</span>
                    <span className="font-semibold text-neutral-900 tabular-nums">{inr(e.amount)}</span>
                  </div>
                  <div className="h-1.5 rounded-full bg-neutral-100 mt-1 overflow-hidden">
                    <div className="h-full rounded-full bg-red-500" style={{ width: `${Math.max(4, (e.amount / max) * 100)}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </PullToRefresh>
  );
}

function Tile({ label, value, icon, tone, onClick }) {
  return (
    <button onClick={() => { haptic(); onClick(); }} className="bg-white rounded-xl p-3.5 border border-neutral-200 text-left active:scale-[0.98] transition-transform">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1.5 text-[11px] text-neutral-500">{icon}{label}</div>
        <ChevronRight className="h-3.5 w-3.5 text-neutral-300" />
      </div>
      <div className={`font-bold text-lg mt-1 tabular-nums ${tone === "red" ? "text-red-600" : "text-emerald-600"}`}>{value}</div>
    </button>
  );
}

function Section({ title, children }) {
  return (
    <div className="bg-white rounded-xl p-4 border border-neutral-200">
      <div className="text-sm font-semibold text-neutral-700 mb-2">{title}</div>
      <div className="space-y-2">{children}</div>
    </div>
  );
}

function Row({ label, count, amount, tone, onClick }) {
  return (
    <button onClick={() => { haptic(); onClick(); }} className="w-full flex items-center justify-between bg-neutral-50 rounded-lg px-3 py-2.5 text-left active:bg-neutral-100">
      <div>
        <div className="text-xs text-neutral-500">{label}</div>
        <div className="font-semibold text-sm text-neutral-900 tabular-nums">{count}</div>
      </div>
      <div className="flex items-center gap-1">
        <div className={`font-semibold text-sm tabular-nums ${tone === "red" ? "text-red-600" : "text-emerald-600"}`}>{amount}</div>
        <ChevronRight className="h-4 w-4 text-neutral-300" />
      </div>
    </button>
  );
}

function sumOf(arr, key) {
  return arr.reduce((a, b) => a + (Number(b[key]) || 0), 0);
}
