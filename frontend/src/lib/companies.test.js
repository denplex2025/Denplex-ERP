import { inRole, isCompany, mergeCompanies } from "@/lib/companies";

const customers = [
  { id: "1", name: "Apex Tools", phone: "99", gstin: "" },
  { id: "2", name: "Bharat Forge", phone: "" },
  { id: "3", name: "Same Id Ltd", phone: "11" },
];
const suppliers = [
  { id: "9", name: " apex tools ", phone: "88", gstin: "24AAA", contract_expiry: "2027-03-31" },
  { id: "3", name: "Same Id Ltd", phone: "22" },
  { id: "8", name: "City Steel" },
];
const rows = mergeCompanies(customers, suppliers);
const get = (name) => rows.find((r) => r.name === name);

test("one row per company, in name order", () => {
  expect(rows.map((r) => [r.name, r.role])).toEqual([["Apex Tools", "both"], ["Bharat Forge", "customer"], ["City Steel", "supplier"], ["Same Id Ltd", "both"]]);
});
test("both keeps the two ids, and blanks are filled from the supplier record", () => {
  expect(get("Apex Tools")).toMatchObject({ customer_id: "1", supplier_id: "9", phone: "99", gstin: "24AAA", contract_expiry: "2027-03-31" });
  expect(isCompany(get("Apex Tools"), "9")).toBe(true);
  expect(isCompany(get("City Steel"), "")).toBe(false);
});
test("a company that is both shows under Customers, Suppliers and Both", () => {
  const names = (show) => rows.filter((r) => inRole(r, show)).map((r) => r.name);
  expect(names("customer")).toEqual(["Apex Tools", "Bharat Forge", "Same Id Ltd"]);
  expect(names("supplier")).toEqual(["Apex Tools", "City Steel", "Same Id Ltd"]);
  expect(names("both")).toEqual(["Apex Tools", "Same Id Ltd"]);
  expect(names("")).toHaveLength(4);
});
test("two customers with one name don't both take the same supplier", () => {
  const r = mergeCompanies([{ id: "a", name: "X" }, { id: "b", name: "X" }], [{ id: "b", name: "X" }]);
  expect(r.map((x) => [x.customer_id, x.role])).toEqual([["a", "customer"], ["b", "both"]]);
});
