import { daysBetween, todayISO } from "@/lib/dates";

test("today is the Indian date, also before 5:30 in the morning", () => {
  expect(todayISO(new Date("2026-12-28T20:00:00Z"))).toBe("2026-12-29");   // 1:30 AM in India
  expect(todayISO(new Date("2026-12-28T18:29:00Z"))).toBe("2026-12-28");   // 11:59 PM
});
test("days between two dates", () => {
  expect(daysBetween("2026-12-24", "2026-12-29")).toBe(5);
  expect(daysBetween("2028-02-28", "2028-03-01")).toBe(2);
});
