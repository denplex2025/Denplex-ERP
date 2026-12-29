// Shared data helpers for the mobile (Koshix) screens. Composes several existing list +
// settled-summary endpoints client-side rather than requiring new backend aggregate routes —
// keeps the mobile UI v1 self-contained. If these screens get slow on large datasets, the fix
// is a dedicated /dashboard/mobile-summary endpoint that does this math server-side instead.
import api from "@/lib/api";
import { inrShort } from "@/lib/currency";

export const asArr = (v) => (Array.isArray(v) ? v : []);
export const round2 = (n) => Math.round((Number(n) || 0) * 100) / 100;
export const sum = (arr) => arr.reduce((a, b) => a + (Number(b) || 0), 0);

export function inr(n) {
  const v = Number(n) || 0;
  return "₹" + Math.abs(v).toLocaleString("en-IN", { maximumFractionDigits: 2 });
}

export { inrShort };

/** Today as YYYY-MM-DD in the phone's own time zone (toISOString would give UTC's date). */
export function todayISO() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** Whole days from a YYYY-MM-DD date to today; positive when the date has passed. */
export function daysSince(dateStr) {
  if (!dateStr) return null;
  const a = new Date(String(dateStr).slice(0, 10) + "T00:00:00");
  const b = new Date(todayISO() + "T00:00:00");
  if (isNaN(a)) return null;
  return Math.round((b - a) / 86400000);
}

/** Loads customers/suppliers + invoices/vendor-bills + their settled-summary maps once,
 * and derives everything the Home + Dashboard mobile screens need from that single fetch. */
export async function loadMobileFinancials() {
  // Each list fails on its own (a missing module shouldn't blank the app), but if every one of
  // them fails the phone is offline or signed out: throw, so the saved copy stays on screen
  // instead of being replaced by zeros.
  let failed = 0;
  const get = (url, empty) => api.get(url, { silent: true })
    .then((r) => (Array.isArray(empty) ? asArr(r.data) : (r.data || {})))
    .catch(() => { failed += 1; return empty; });
  const urls = [
    ["/customers", []], ["/suppliers", []], ["/invoices", []], ["/invoices/settled-summary", {}],
    ["/vendor-bills", []], ["/vendor-bills/settled-summary", {}], ["/payments-in", []], ["/payments-out", []],
    ["/inventory/items", []], ["/expenses", []], ["/cheques", []], ["/dashboard/receivable-payable", {}],
  ];
  const [customers, suppliers, invoices, invSettled, bills, billSettled, paymentsIn, paymentsOut, items, expenses, cheques, totals] =
    await Promise.all(urls.map(([u, e]) => get(u, e)));
  if (failed === urls.length) throw new Error("Couldn't reach the ERP");

  // Older Vyapar imports left customer_id / supplier_id blank, so resolve each document's party
  // by id first and then by exact, case-insensitive name (the same rule as findParty in
  // lib/whatsapp.js, but with lookup maps so it stays quick on a phone with thousands of rows).
  // Without this, those parties showed a zero balance and their sheet listed no transactions.
  const resolver = (list) => {
    const byId = new Map(list.map((p) => [p.id, p.id]));
    const byName = new Map(list.map((p) => [String(p.name || "").trim().toLowerCase(), p.id]));
    return (id, name) => byId.get(id) || byName.get(String(name || "").trim().toLowerCase()) || id || "";
  };
  const custOf = resolver(customers);
  const suppOf = resolver(suppliers);
  const custIdOf = (r) => custOf(r.customer_id, r.customer_name);
  const suppIdOf = (r) => suppOf(r.supplier_id, r.supplier_name);
  const payCustIdOf = (r) => custOf(r.party_id, r.party_name);
  const paySuppIdOf = (r) => suppOf(r.party_id, r.party_name);

  // Balance per customer (You'll Get) / per supplier (You'll Give)
  const recvByCustomer = {};
  for (const inv of invoices) {
    const bal = Number(inv.total || 0) - Number(invSettled[inv.id] || 0);
    const k = custIdOf(inv);
    recvByCustomer[k] = (recvByCustomer[k] || 0) + bal;
  }
  const payBySupplier = {};
  for (const b of bills) {
    const bal = Number(b.total || 0) - Number(billSettled[b.id] || 0);
    const k = suppIdOf(b);
    payBySupplier[k] = (payBySupplier[k] || 0) + bal;
  }

  // A company we both sell to and buy from has a row for each side, marked "both".
  const nameKey = (p) => String(p.name || "").trim().toLowerCase();
  const custNames = new Set(customers.map(nameKey)), suppNames = new Set(suppliers.map(nameKey));
  const parties = [
    ...customers.map((c) => ({
      id: c.id, name: c.name, phone: c.phone, type: "customer", both: suppNames.has(nameKey(c)),
      balance: round2((recvByCustomer[c.id] || 0) + Number(c.opening_balance || 0)), // positive = You'll Get
    })),
    ...suppliers.map((s) => ({
      id: s.id, name: s.name, phone: s.phone, type: "supplier", both: custNames.has(nameKey(s)),
      balance: -round2((payBySupplier[s.id] || 0) + Number(s.opening_balance || 0)), // negative = You'll Give
    })),
  ];

  // The two totals come from the server, so Koshix and the laptop dashboard always agree.
  const opening = (list) => sum(list.map((p) => Number(p.opening_balance || 0)));
  const receivableTotal = totals.receivable_total ?? round2(sum(Object.values(recvByCustomer)) + opening(customers));
  const payableTotal = totals.payable_total ?? round2(sum(Object.values(payBySupplier)) + opening(suppliers));

  // Unified transaction feed (Home > Transaction Details tab)
  const transactions = [
    ...invoices.map((i) => ({
      id: i.id, kind: "Sale", statusLabel: i.status === "paid" ? "PAID" : "UNPAID",
      party: i.customer_name, partyId: custIdOf(i), partyType: "customer",
      code: i.code, date: i.date, dueDate: i.due_date,
      total: Number(i.total || 0), balance: round2(Number(i.total || 0) - Number(invSettled[i.id] || 0)),
      color: i.status === "paid" ? "emerald" : "amber",
    })),
    ...bills.map((b) => ({
      id: b.id, kind: "Purchase", statusLabel: b.status === "paid" ? "PAID" : "UNPAID",
      party: b.supplier_name, partyId: suppIdOf(b), partyType: "supplier",
      code: b.code, date: b.date, dueDate: b.due_date,
      total: Number(b.total || 0), balance: round2(Number(b.total || 0) - Number(billSettled[b.id] || 0)),
      color: b.status === "paid" ? "emerald" : "amber",
    })),
    ...paymentsIn.map((p) => ({
      id: p.id, kind: "Payment In", statusLabel: (p.status || "").toUpperCase() || "RECEIVED",
      party: p.party_name, partyId: payCustIdOf(p), partyType: "customer",
      code: p.code, date: p.date, dueDate: "", mode: p.mode || p.payment_mode || "",
      total: Number(p.amount || 0), balance: 0, color: "emerald",
    })),
    ...paymentsOut.map((p) => ({
      id: p.id, kind: "Payment Out", statusLabel: (p.status || "").toUpperCase() || "PAID",
      party: p.party_name, partyId: paySuppIdOf(p), partyType: "supplier",
      code: p.code, date: p.date, dueDate: "", mode: p.mode || p.payment_mode || "",
      total: Number(p.amount || 0), balance: 0, color: "slate",
    })),
  ]
    .map((t) => {
      const late = t.balance > 0.01 && t.dueDate ? daysSince(t.dueDate) : null;
      return { ...t, overdueDays: late !== null && late > 0 ? late : 0 };
    })
    .sort((a, b) => String(b.date || "").localeCompare(String(a.date || "")));

  // Stock value + low stock
  const stockValue = round2(sum(items.map((it) => (Number(it.unit_cost || it.purchase_price || 0)) * Number(it.qty_on_hand || 0))));
  const lowStock = items.filter((it) => Number(it.reorder_level || 0) > 0 && Number(it.qty_on_hand || 0) <= Number(it.reorder_level || 0))
    .map((it) => ({ id: it.id, name: it.name, uom: it.uom, stock: Number(it.qty_on_hand || 0), level: Number(it.reorder_level), shortfall: round2(Number(it.qty_on_hand || 0) - Number(it.reorder_level || 0)) }))
    .sort((a, b) => a.shortfall - b.shortfall);

  // Open sale / purchase transactions — map in the computed balance, since the raw invoice/bill
  // objects only carry `total`, not a settled-adjusted `balance` field. Kept to the few fields
  // the screens use, so the copy saved on the phone stays small.
  const openInvoices = invoices
    .map((i) => ({ id: i.id, code: i.code, balance: round2(Number(i.total || 0) - Number(invSettled[i.id] || 0)) }))
    .filter((i) => i.balance > 0.01);
  const openBills = bills
    .map((b) => ({ id: b.id, code: b.code, balance: round2(Number(b.total || 0) - Number(billSettled[b.id] || 0)) }))
    .filter((b) => b.balance > 0.01);

  // Cheques
  const slimCheque = (c) => ({ id: c.id, amount: Number(c.amount || 0) });
  const receivedCheques = cheques.filter((c) => c.direction === "in" && c.cheque_status === "Pending").map(slimCheque);
  const paidCheques = cheques.filter((c) => c.direction === "out" && c.cheque_status === "Pending").map(slimCheque);

  // Month-to-date sales / purchases / expenses
  const ym = todayISO().slice(0, 7);
  const monthSales = round2(sum(invoices.filter((i) => String(i.date || "").slice(0, 7) === ym).map((i) => i.total)));
  const monthPurchases = round2(sum(bills.filter((b) => String(b.date || "").slice(0, 7) === ym).map((b) => b.total)));
  const monthExpenses = round2(sum(expenses.filter((e) => String(e.date || "").slice(0, 7) === ym).map((e) => e.amount)));

  // Last 6 months sales trend (for the small area chart)
  const trend = [];
  for (let i = 5; i >= 0; i--) {
    const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - i);
    const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
    const label = d.toLocaleDateString("en-IN", { month: "short" });
    trend.push({
      key, month: label,
      amount: round2(sum(invoices.filter((inv) => String(inv.date || "").slice(0, 7) === key).map((inv) => inv.total))),
      purchases: round2(sum(bills.filter((b) => String(b.date || "").slice(0, 7) === key).map((b) => b.total))),
      expenses: round2(sum(expenses.filter((e) => String(e.date || "").slice(0, 7) === key).map((e) => e.amount))),
      count: invoices.filter((inv) => String(inv.date || "").slice(0, 7) === key).length,
    });
  }

  // Expense breakdown by category (top 5)
  const byCat = {};
  for (const e of expenses) {
    const key = e.category_name || "Other";
    byCat[key] = (byCat[key] || 0) + Number(e.amount || 0);
  }
  const expenseBreakdown = Object.entries(byCat).map(([name, amount]) => ({ name, amount: round2(amount) }))
    .sort((a, b) => b.amount - a.amount).slice(0, 5);

  // Things worth a tap on the bell: sales past their due date, bills due within a week or
  // already past due, items at or below reorder level, and cheques still waiting to clear.
  const overdueSales = transactions.filter((t) => t.kind === "Sale" && t.overdueDays > 0)
    .sort((a, b) => b.overdueDays - a.overdueDays);
  const billsDue = transactions.filter((t) => {
    if (t.kind !== "Purchase" || t.balance <= 0.01 || !t.dueDate) return false;
    const d = daysSince(t.dueDate);
    return d !== null && d >= -7;
  }).sort((a, b) => String(a.dueDate).localeCompare(String(b.dueDate)));
  const alerts = {
    overdueSales, billsDue,
    lowStock: lowStock.length,
    pendingCheques: receivedCheques.length + paidCheques.length,
    count: overdueSales.length + billsDue.length + (lowStock.length ? 1 : 0) + (receivedCheques.length + paidCheques.length ? 1 : 0),
  };

  return {
    alerts,
    parties, transactions, receivableTotal, payableTotal,
    items, stockValue, lowStock,
    openInvoices, openBills, receivedCheques, paidCheques,
    monthSales, monthPurchases, monthExpenses, trend, expenseBreakdown,
  };
}
