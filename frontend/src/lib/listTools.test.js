import { applyFilters, matchesSearch, periodRange, sortRows, statusCounts, toCSV } from "@/lib/listTools";

const rows = [
  { code: "WO-2", name: "Apex Fabricators", status: "planned", due: "2026-12-20", total: 50 },
  { code: "WO-10", name: "Surya Pumps & Valves", status: "completed", due: "2026-11-30", total: 200 },
  { code: "WO-1", name: "Apex Hub", status: "planned", due: "", total: 0 },
];
const cfg = {
  text: (r) => `${r.code} ${r.name}`, status: (r) => r.status, date: (r) => r.due,
  quick: [{ key: "open", label: "Open", test: (r) => r.status !== "completed" }],
};
const codes = (list) => list.map((r) => r.code).join(" ");

test("every word typed must match, in any order and any case", () => {
  expect(matchesSearch("Apex Fabricators WO-2", "wo-2 apex")).toBe(true);
  expect(matchesSearch("Apex Fabricators WO-2", "apex surya")).toBe(false);
  expect(matchesSearch("anything", "")).toBe(true);
  expect(matchesSearch(null, "x")).toBe(false);
});

test("search, status and quick buttons narrow the list", () => {
  expect(codes(applyFilters(rows, { q: "apex" }, cfg))).toBe("WO-2 WO-1");
  expect(codes(applyFilters(rows, { show: "completed" }, cfg))).toBe("WO-10");
  expect(codes(applyFilters(rows, { show: "open" }, cfg))).toBe("WO-2 WO-1");
  expect(codes(applyFilters(rows, {}, cfg))).toBe("WO-2 WO-10 WO-1");
});

test("periods follow the calendar month and the April to March year", () => {
  expect(periodRange("month", "2026-12-29")).toEqual({ from: "2026-12-01", to: "2026-12-31" });
  expect(periodRange("last-month", "2027-01-05")).toEqual({ from: "2026-12-01", to: "2026-12-31" });
  expect(periodRange("month", "2028-02-10")).toEqual({ from: "2028-02-01", to: "2028-02-29" });
  expect(periodRange("fy", "2027-03-31")).toEqual({ from: "2026-04-01", to: "2027-03-31" });
  expect(periodRange("fy", "2027-04-01")).toEqual({ from: "2027-04-01", to: "2028-03-31" });
  expect(periodRange("last-fy", "2027-04-01")).toEqual({ from: "2026-04-01", to: "2027-03-31" });
  expect(periodRange("", "2027-04-01")).toBeNull();
});

test("sorting reads numbers inside codes and keeps blanks last both ways", () => {
  const sorts = { code: (r) => r.code, due: (r) => r.due, total: (r) => r.total };
  expect(codes(sortRows(rows, "code", sorts))).toBe("WO-1 WO-2 WO-10");
  expect(codes(sortRows(rows, "-total", sorts))).toBe("WO-10 WO-2 WO-1");
  expect(codes(sortRows(rows, "due", sorts))).toBe("WO-10 WO-2 WO-1");
  expect(codes(sortRows(rows, "-due", sorts))).toBe("WO-2 WO-10 WO-1");
  expect(sortRows(rows, "nothing", sorts)).toBe(rows);
});

test("counts per status", () => expect([...statusCounts(rows, cfg)]).toEqual([["planned", 2], ["completed", 1]]));

test("the export keeps commas, quotes and rupee signs, and never becomes a formula", () => {
  const out = toCSV([{ label: "Name", value: (r) => r.n }, { label: "Total", value: (r) => r.t }], [{ n: 'Shaft, 20"', t: -5 }, { n: "=1+1", t: "₹5" }]);
  expect(out).toBe('\uFEFFName,Total\r\n"Shaft, 20""",-5\r\n\'=1+1,₹5');
});
