import { tableMin } from "@/components/erp/ColumnResize";

test("a list's smallest width counts its fixed columns and leaves the stretching one to the caller", () => {
  expect(tableMin({ date: 108, party: null, total: 108 }, 100)).toBe(316);
  expect(tableMin({ date: 108, party: 200, total: 108 }, 0)).toBe(416);
});
