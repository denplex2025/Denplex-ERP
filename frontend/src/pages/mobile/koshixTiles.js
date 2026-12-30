import { useCallback, useEffect, useState } from "react";
import {
  FilePlus2, Wallet, HandCoins, Receipt, FileText, UserPlus, Factory, LayoutList,
  ClipboardCheck, Boxes, ClipboardList, FileBarChart, Users, Truck, Cog, Gauge, Megaphone,
} from "lucide-react";

// The Koshix menu's "daily jobs" tiles.
//
// These are Koshix's own list, chosen for what people do from a phone on the shop floor or on
// the road, not a copy of the desktop sidebar. Each tile is gated the same way as the desktop
// sidebar's group it belongs to (moduleKey + roles, admin sees all, per-user module_access
// overrides), so nobody gets a tile for a page they can't open.
//
// Everyone can reorder their tiles, hide the ones they don't use, and pick one to sit in the
// bottom bar. That choice is saved on the phone, per signed-in user.
export const TILES = [
  { key: "new-sale", label: "New Sale", icon: FilePlus2, to: "/app/invoices/new", moduleKey: "sales", roles: ["manager", "sales", "accountant", "ca"] },
  { key: "payment-in", label: "Payment In", icon: HandCoins, to: "/app/payments-in", moduleKey: "accounts", roles: ["manager", "accountant", "ca"] },
  { key: "leads", label: "Leads", icon: UserPlus, to: "/app/leads", moduleKey: "sales", roles: ["manager", "sales"] },
  { key: "marketing", label: "Marketing", icon: Megaphone, to: "/m/marketing", moduleKey: "marketing", roles: ["manager", "marketing"] },
  { key: "quotation", label: "Quotation", icon: FileText, to: "/app/quotations", moduleKey: "sales", roles: ["manager", "sales"] },
  { key: "work-orders", label: "Work Orders", icon: Factory, to: "/app/work-orders", moduleKey: "production", roles: ["manager", "production", "design"] },
  { key: "job-cards", label: "Job Cards", icon: LayoutList, to: "/app/job-cards", moduleKey: "production", roles: ["manager", "production", "design"] },
  { key: "qc", label: "QC Report", icon: ClipboardCheck, to: "/app/qc", moduleKey: "quality", roles: ["manager", "qc", "production"] },
  { key: "stock", label: "Stock", icon: Boxes, to: "/m/items" },
  { key: "expense", label: "Expense", icon: Receipt, to: "/app/expenses", moduleKey: "sales", roles: ["manager", "sales", "accountant", "ca"] },
  { key: "payment-out", label: "Payment Out", icon: Wallet, to: "/app/payments-out", moduleKey: "accounts", roles: ["manager", "accountant", "ca"] },
  { key: "purchase-order", label: "Purchase Order", icon: ClipboardList, to: "/app/purchase-orders/new", moduleKey: "procurement", roles: ["manager", "accountant", "ca", "production"] },
  { key: "purchase-bill", label: "Purchase Bill", icon: Truck, to: "/app/purchase-bills/new", moduleKey: "sales", roles: ["manager", "sales", "accountant", "ca"] },
  { key: "customers", label: "Companies", icon: Users, to: "/app/customers", moduleKey: "sales", roles: ["manager", "sales"] },
  { key: "statement", label: "Statement", icon: FileBarChart, to: "/app/statements", moduleKey: "accounts", roles: ["manager", "accountant", "ca"] },
  { key: "machines", label: "Machines", icon: Cog, to: "/app/machines", moduleKey: "production", roles: ["manager", "production", "design"] },
  { key: "planning", label: "Planning", icon: Gauge, to: "/app/planning", moduleKey: "production", roles: ["manager", "production", "design"] },
];

/** Same rule as the desktop sidebar and the Koshix menu groups. */
export function canUse(tile, user) {
  const role = user?.role || "employee";
  if (role === "admin") return true;
  const overrides = user?.module_access || {};
  if (tile.moduleKey && Object.prototype.hasOwnProperty.call(overrides, tile.moduleKey)) return overrides[tile.moduleKey] === true;
  if (role === "trial") return true;
  if (!tile.roles) return true;
  return tile.roles.includes(role);
}

const DEFAULT_TAB = ["leads", "work-orders", "qc", "new-sale", "marketing", "stock"];
const EVENT = "koshix-tiles-changed";
const keyFor = (user) => `koshix_tiles_${user?.id || user?.email || "anon"}`;

function read(user) {
  try { return JSON.parse(localStorage.getItem(keyFor(user))) || {}; } catch { return {}; }
}

/**
 * The signed-in user's tiles, in their order, with hidden ones left out, plus the tile they put
 * in the bottom bar. Changes made in the menu show in the bottom bar straight away.
 */
export function useTiles(user) {
  const [prefs, setPrefs] = useState(() => read(user));
  const userKey = keyFor(user);

  useEffect(() => {
    const sync = () => setPrefs(read(user));
    sync();
    window.addEventListener(EVENT, sync);
    return () => window.removeEventListener(EVENT, sync);
  }, [userKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const allowed = TILES.filter((t) => canUse(t, user));
  const order = Array.isArray(prefs.order) ? prefs.order : [];
  const ordered = [
    ...order.map((k) => allowed.find((t) => t.key === k)).filter(Boolean),
    ...allowed.filter((t) => !order.includes(t.key)),
  ];
  const hidden = new Set(Array.isArray(prefs.hidden) ? prefs.hidden : []);
  const shown = ordered.filter((t) => !hidden.has(t.key));
  const tab =
    allowed.find((t) => t.key === prefs.tab) ||
    DEFAULT_TAB.map((k) => allowed.find((t) => t.key === k)).find(Boolean) ||
    null;

  const save = useCallback((next) => {
    try { localStorage.setItem(keyFor(user), JSON.stringify(next)); } catch { /* ignore */ }
    window.dispatchEvent(new Event(EVENT));
  }, [userKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const move = (key, dir) => {
    const keys = ordered.map((t) => t.key);
    const i = keys.indexOf(key);
    const j = i + dir;
    if (i < 0 || j < 0 || j >= keys.length) return;
    [keys[i], keys[j]] = [keys[j], keys[i]];
    save({ ...prefs, order: keys });
  };
  const toggleHidden = (key) => {
    const next = new Set(hidden);
    if (next.has(key)) next.delete(key); else next.add(key);
    save({ ...prefs, hidden: [...next] });
  };
  const setTab = (key) => save({ ...prefs, tab: key });
  const reset = () => save({});

  return { ordered, shown, hidden, tab, move, toggleHidden, setTab, reset };
}
