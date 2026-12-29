/** A company can be a customer, a supplier, or both. The ERP keeps customers and suppliers as two
 * lists, so a company that is both has a record in each: the same id, or at least the same name.
 * This joins the two lists into one row per company. */
export const ROLES = [
  { key: "customer", label: "Customer" },
  { key: "supplier", label: "Supplier" },
  { key: "both", label: "Both" },
];
export const roleLabel = (role) => (role === "both" ? "Customer and supplier" : role === "supplier" ? "Supplier" : "Customer");

const norm = (s) => String(s || "").trim().toLowerCase();

export function mergeCompanies(customers, suppliers) {
  const byId = new Map(suppliers.map((s) => [s.id, s]));
  const byName = new Map();
  for (const s of suppliers) if (norm(s.name) && !byName.has(norm(s.name))) byName.set(norm(s.name), s);
  const used = new Set();
  // Same id first, so a second record with the same name can't take its partner.
  const pair = new Map();
  for (const c of customers) if (byId.has(c.id)) { pair.set(c, byId.get(c.id)); used.add(c.id); }
  for (const c of customers) {
    const s = !pair.has(c) && byName.get(norm(c.name));
    if (s && !used.has(s.id)) { pair.set(c, s); used.add(s.id); }
  }
  const rows = customers.map((c) => {
    const s = pair.get(c);
    if (!s) return { ...c, customer_id: c.id, supplier_id: "", role: "customer" };
    const filled = Object.fromEntries(Object.entries(c).filter(([, v]) => v !== "" && v !== null && v !== undefined));
    return { ...s, ...filled, customer_id: c.id, supplier_id: s.id, role: "both" };   // the customer's details win, the supplier's fill the gaps
  });
  for (const s of suppliers) if (!used.has(s.id)) rows.push({ ...s, customer_id: "", supplier_id: s.id, role: "supplier" });
  return rows.sort((a, b) => String(a.name || "").localeCompare(String(b.name || ""), "en", { sensitivity: "base", numeric: true }));
}

/** The filter: a company that is both shows under Customers and under Suppliers too. */
export const inRole = (row, show) => !show || row.role === show || (row.role === "both" && show !== "both");

export const isCompany = (row, id) => !!id && (row.customer_id === id || row.supplier_id === id);
