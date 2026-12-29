import { groupByCustomer, inAge, reminderText } from "@/lib/reminders";

const row = (key, code, outstanding, days) => ({ customer_key: key, customer_id: key, customer_name: `Party ${key}`, code, outstanding, days_overdue: days, due_date: "2026-11-01" });
const rows = [row("a", "INV-1", 100, 5), row("b", "INV-2", 900, 40), row("a", "INV-3", 50.5, 120)];

test("one line per customer, largest amount first, oldest invoice first inside", () => {
  const g = groupByCustomer(rows);
  expect(g.map((x) => [x.key, x.amount, x.oldest])).toEqual([["b", 900, 40], ["a", 150.5, 120]]);
  expect(g[1].invoices.map((r) => r.code)).toEqual(["INV-3", "INV-1"]);
});
test("each invoice falls in exactly one age group", () => {
  for (const d of [1, 30, 31, 60, 61, 90, 91, 400]) expect(["1-30", "31-60", "61-90", "90+"].filter((k) => inAge({ days_overdue: d }, k))).toHaveLength(1);
});
test("the message names every invoice and the total", () => {
  const t = reminderText(groupByCustomer(rows)[1], { money: (n) => `₹${n}`, date: (d) => d, company: "Test Co" });
  expect(t).toContain("INV-1, due 2026-11-01: ₹100");
  expect(t).toContain("Total due: ₹150.5");
  expect(t.endsWith("Test Co")).toBe(true);
});
test("a long list is cut, and says how many are left out", () => {
  const many = groupByCustomer(Array.from({ length: 15 }, (_, i) => row("a", `INV-${i}`, 10, i + 1)))[0];
  expect(reminderText(many, { money: String, date: String })).toContain("and 3 more");
});
