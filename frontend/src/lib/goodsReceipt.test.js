import { acceptedQty, stockQty, overBy, sameUnit, stockSummary } from "./goodsReceipt";

const bar = { name: "Bar", sku: "B1", uom: "pcs", secondary_unit: "Box", conversion_factor: 12 };
const line = (x) => ({ ordered_qty: 10, already_accepted: 0, received_qty: 6, quality_status: "accepted", unit: "Nos", item: bar, ...x });

test("only accepted goods count", () => {
  expect(acceptedQty(line())).toBe(6);
  expect(acceptedQty(line({ quality_status: "rejected" }))).toBe(0);
  expect(acceptedQty(line({ quality_status: "partial", accepted_qty: "4" }))).toBe(4);
  expect(acceptedQty(line({ quality_status: "partial", accepted_qty: "9" }))).toBe(6);
});

test("stock follows the item's own unit", () => {
  expect(stockQty(line({ unit: "Box", received_qty: 2 }))).toBe(24);
  expect(stockQty(line({ item: null }))).toBe(0);
  expect(sameUnit(line())).toBe(true);
  expect(sameUnit(line({ unit: "Kg" }))).toBe(false);
});

test("more than ordered counts earlier deliveries", () => {
  expect(overBy(line({ already_accepted: 8 }))).toBe(4);
  expect(overBy(line({ already_accepted: 4 }))).toBe(0);
  expect(overBy(line({ already_accepted: 12, received_qty: 0 }))).toBe(0);
});

test("old receipts say they were not counted", () => {
  expect(stockSummary({ lines: [{ received_qty: 5 }] })).toBe("Not counted, saved earlier");
  expect(stockSummary({ stock_added: true, lines: [{ received_qty: 5, stock_qty: 5 }, { received_qty: 2, stock_qty: 0 }] })).toBe("1 of 2 lines added to stock");
});
