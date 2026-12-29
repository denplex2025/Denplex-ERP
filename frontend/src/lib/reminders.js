/** Grouping and wording for the Payment Reminders page. Kept apart from the page so it can be tested. */
export const AGES = [
  { key: "1-30", label: "1 to 30 days", min: 1, max: 30 },
  { key: "31-60", label: "31 to 60 days", min: 31, max: 60 },
  { key: "61-90", label: "61 to 90 days", min: 61, max: 90 },
  { key: "90+", label: "Over 90 days", min: 91, max: Infinity },
];

export const inAge = (row, key) => {
  const a = AGES.find((x) => x.key === key);
  return !a || (row.days_overdue >= a.min && row.days_overdue <= a.max);
};

/** One entry per customer: what they owe that is past due, their oldest invoice first. */
export function groupByCustomer(rows) {
  const map = new Map();
  for (const r of rows) {
    const g = map.get(r.customer_key) || {
      key: r.customer_key, id: r.customer_id, name: r.customer_name || "No name", phone: r.phone, email: r.email,
      last: r.last_reminder, invoices: [], amount: 0, oldest: 0,
    };
    g.invoices.push(r);
    g.amount += Number(r.outstanding) || 0;
    g.oldest = Math.max(g.oldest, r.days_overdue);
    map.set(r.customer_key, g);
  }
  for (const g of map.values()) g.invoices.sort((a, b) => b.days_overdue - a.days_overdue);
  return [...map.values()].sort((a, b) => b.amount - a.amount);
}

/** The words of the reminder. Always every overdue invoice of the customer, whatever is filtered on screen. */
export function reminderText(g, { money, date, company, max = 12 }) {
  const lines = g.invoices.slice(0, max).map((r) => `${r.code}, due ${date(r.due_date)}: ${money(r.outstanding)}`);
  if (g.invoices.length > max) lines.push(`and ${g.invoices.length - max} more`);
  return [
    `Dear ${g.name},`,
    `A gentle reminder that ${g.invoices.length === 1 ? "this invoice is" : "these invoices are"} past the due date:`,
    lines.join("\n"),
    `Total due: ${money(g.amount)}`,
    "Please arrange the payment, or tell us the date we can expect it. If you have already paid, please share the payment details so we can update our books.",
    company || "Denplex Engineering Company",
  ].join("\n\n");
}
