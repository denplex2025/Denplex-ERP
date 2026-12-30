// The sums behind the Goods Receipt form. The server works them out again when it saves
// (_grn_accepted and create_goods_receipt); these only show the person what will happen.

const num = (v) => Number(v || 0);
const PIECES = new Set(["nos", "nos.", "no", "no.", "pcs", "pcs.", "pc", "piece", "pieces"]);
const unit = (u) => { const t = String(u || "").trim().toLowerCase(); return PIECES.has(t) ? "nos" : t; };

export const itemLabel = (it) => (it ? `${it.name} · ${it.sku}` : "");

export function acceptedQty(l) {
  if (l.quality_status === "rejected") return 0;
  if (l.quality_status === "partial") return Math.min(Math.max(num(l.accepted_qty), 0), num(l.received_qty));
  return num(l.received_qty);
}

// An item can be ordered in its second unit, such as a box of 12, and counted in pieces.
const perUnit = (l) => {
  const second = String(l.item?.secondary_unit || "").trim().toLowerCase();
  return second && second === String(l.unit || "").trim().toLowerCase() && num(l.item.conversion_factor) > 0 ? num(l.item.conversion_factor) : 1;
};

export const stockQty = (l) => (l.item ? Math.round(acceptedQty(l) * perUnit(l) * 1e6) / 1e6 : 0);
export const sameUnit = (l) => !l.item || !l.unit || perUnit(l) !== 1 || unit(l.unit) === unit(l.item.uom);

/** How many more have come than were ordered, counting earlier deliveries but not rejected goods. */
export const overBy = (l) => (num(l.received_qty) > 0
  ? Math.max(0, Math.round((num(l.already_accepted) + num(l.received_qty) - num(l.ordered_qty)) * 1000) / 1000) : 0);

export function stockSummary(g) {
  if (!g?.stock_added) return "Not counted, saved earlier";
  const came = (g.lines || []).filter((l) => num(l.received_qty) > 0);
  const added = came.filter((l) => num(l.stock_qty) > 0).length;
  if (!added) return "Nothing added to stock";
  return added === came.length ? "Added to stock" : `${added} of ${came.length} lines added to stock`;
}
