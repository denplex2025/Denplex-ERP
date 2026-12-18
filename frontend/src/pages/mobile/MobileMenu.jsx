import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "@/lib/auth";
import {
  ShoppingCart, Truck, Receipt, FileText, ClipboardList,
  Boxes, SlidersHorizontal,
  Factory, ClipboardCheck, LayoutList, Gauge, Cog,
  Landmark, Wallet, FileSpreadsheet,
  BarChart3, FileBarChart, History,
  Settings, Users, FolderOpen, LifeBuoy, LogOut, ChevronRight, Clock,
} from "lucide-react";
import { clearMobileCache } from "./MobileDataContext";
import { SearchBox, haptic } from "./mobileKit";

const RECENT_KEY = "koshix_recent_pages";
const readRecent = () => { try { return JSON.parse(localStorage.getItem(RECENT_KEY)) || []; } catch { return []; } };

// Groups are role-gated the same way as the desktop sidebar (AppLayout.jsx NAV_GROUPS):
// admin/trial see everything, adminOnly groups are hidden from everyone else, groups with no
// `roles` array are visible to all, otherwise the signed-in user's role must be listed.
const GROUPS = [
  {
    title: "My Business",
    moduleKey: "sales",
    roles: ["manager", "sales", "accountant", "ca"],
    items: [
      { label: "Sale", icon: ShoppingCart, to: "/app/invoices" },
      { label: "Purchase", icon: Truck, to: "/app/purchase-bills" },
      { label: "Expenses", icon: Receipt, to: "/app/expenses" },
      { label: "Quotations", icon: FileText, to: "/app/quotations" },
      { label: "Purchase Orders", icon: ClipboardList, to: "/app/purchase-orders" },
      { label: "Items", icon: Boxes, to: "/app/inventory" },
    ],
  },
  {
    title: "Manufacturing",
    moduleKey: "production",
    roles: ["manager", "production", "design"],
    items: [
      { label: "Work Orders", icon: Factory, to: "/app/work-orders" },
      { label: "Job Cards", icon: LayoutList, to: "/app/job-cards" },
      { label: "Planning", icon: Gauge, to: "/app/planning" },
      { label: "Machines", icon: Cog, to: "/app/machines" },
      { label: "Items", icon: Boxes, to: "/app/inventory" },
    ],
  },
  {
    title: "Quality",
    moduleKey: "quality",
    roles: ["manager", "qc", "production"],
    items: [
      { label: "QC Reports", icon: ClipboardCheck, to: "/app/qc" },
      { label: "Documents (ISO)", icon: FolderOpen, to: "/app/documents" },
    ],
  },
  {
    title: "Cash & Bank",
    moduleKey: "accounts",
    roles: ["manager", "accountant", "ca"],
    items: [
      { label: "Bank Accounts / Cash", icon: Landmark, to: "/app/bank-cash" },
      { label: "Payments In", icon: Wallet, to: "/app/payments-in" },
      { label: "Payments Out", icon: Wallet, to: "/app/payments-out" },
    ],
  },
  {
    title: "Reports",
    moduleKey: "accounts",
    roles: ["manager", "accountant", "ca"],
    items: [
      { label: "GST Reports", icon: FileSpreadsheet, to: "/app/gst-reports" },
      { label: "Financial Statements", icon: BarChart3, to: "/app/financial-statements" },
      { label: "Party Statements", icon: FileBarChart, to: "/app/statements" },
    ],
  },
  {
    title: "Administration",
    moduleKey: "administration",
    adminOnly: true,
    items: [
      { label: "Settings", icon: Settings, to: "/app/settings" },
      { label: "Users & Permissions", icon: Users, to: "/app/users" },
      { label: "Audit Log", icon: History, to: "/app/audit" },
    ],
  },
  {
    title: "Others",
    items: [
      { label: "Documents", icon: FolderOpen, to: "/app/documents" },
      { label: "Help & Support", icon: LifeBuoy, to: "/app" },
    ],
  },
];

export default function MobileMenu() {
  const nav = useNavigate();
  const { user, logout } = useAuth();

  const _role = user?.role || "employee";
  // Per-user module_access (set by an admin in Users & Permissions) overrides the role-based
  // default when present: true forces a module visible even if the role wouldn't normally get it,
  // false forces it hidden even if the role would. Admin always sees everything regardless, so an
  // override can never lock the admin account itself out.
  const _overrides = user?.module_access || {};
  const visibleGroups = GROUPS.filter((g) => {
    if (_role === "admin") return true;
    if (g.moduleKey && Object.prototype.hasOwnProperty.call(_overrides, g.moduleKey)) {
      return _overrides[g.moduleKey] === true;
    }
    if (g.adminOnly) return false;
    if (_role === "trial") return true;
    if (!g.roles) return true;
    return g.roles.includes(_role);
  });

  // Search across every page you can open, and keep the last four you opened at the top.
  const [q, setQ] = useState("");
  const [recent, setRecent] = useState(readRecent);
  const allowed = useMemo(() => {
    const m = new Map();
    for (const g of visibleGroups) for (const it of g.items) if (!m.has(it.to + it.label)) m.set(it.to + it.label, { ...it, group: g.title });
    return [...m.values()];
  }, [visibleGroups]);
  const recentItems = recent
    .map((r) => allowed.find((a) => a.to === r.to && a.label === r.label))
    .filter(Boolean);
  const matches = q.trim()
    ? allowed.filter((a) => `${a.label} ${a.group}`.toLowerCase().includes(q.trim().toLowerCase()))
    : null;

  const open = (it) => {
    haptic();
    const next = [{ to: it.to, label: it.label }, ...recent.filter((r) => !(r.to === it.to && r.label === it.label))].slice(0, 4);
    setRecent(next);
    try { localStorage.setItem(RECENT_KEY, JSON.stringify(next)); } catch { /* ignore */ }
    nav(it.to);
  };

  const initials = String(user?.name || "U").trim().split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();

  return (
    <div className="px-3 pt-3 pb-6 space-y-3">
      <button onClick={() => { haptic(); nav("/app/profile"); }} className="w-full bg-white rounded-xl p-4 border border-neutral-200 flex items-center gap-3 text-left active:bg-neutral-50">
        <div className="h-11 w-11 rounded-full bg-[#171717] text-white flex items-center justify-center font-bold text-sm flex-shrink-0">{initials}</div>
        <div className="min-w-0 flex-1">
          <div className="font-semibold text-neutral-900 truncate">{user?.name || "User"}</div>
          <div className="text-xs text-neutral-500 mt-0.5 truncate">{user?.email}</div>
          <div className="text-[10px] uppercase font-semibold text-red-600 mt-1">{user?.role || ""}</div>
        </div>
        <ChevronRight className="h-4 w-4 text-neutral-300" />
      </button>

      <SearchBox value={q} onChange={setQ} placeholder="Find a page" />

      {matches && (
        <MenuGroup title={`Results (${matches.length})`}>
          {matches.length === 0 && <div className="px-4 py-3 text-sm text-neutral-400">No page matches “{q}”.</div>}
          {matches.map((it) => <MenuItem key={it.group + it.label} it={it} sub={it.group} onClick={() => open(it)} />)}
        </MenuGroup>
      )}

      {!matches && recentItems.length > 0 && (
        <MenuGroup title="Recent" icon={Clock}>
          {recentItems.map((it) => <MenuItem key={"r" + it.to + it.label} it={it} onClick={() => open(it)} />)}
        </MenuGroup>
      )}

      {!matches && visibleGroups.map((g) => (
        <MenuGroup key={g.title} title={g.title}>
          {g.items.map((it) => <MenuItem key={it.label} it={it} onClick={() => open({ ...it, group: g.title })} />)}
        </MenuGroup>
      ))}

      <button
        onClick={() => { clearMobileCache(); logout(); nav("/login"); }}
        className="w-full flex items-center justify-center gap-2 bg-white rounded-xl border border-neutral-200 py-3 text-sm font-semibold text-red-600 active:bg-red-50"
      >
        <LogOut className="h-4 w-4" /> Log Out
      </button>

      <div className="text-center text-[11px] text-neutral-400 pt-1">Koshix · Denplex ERP</div>
    </div>
  );
}

function MenuGroup({ title, icon: Icon, children }) {
  return (
    <div className="bg-white rounded-xl border border-neutral-200 overflow-hidden">
      <div className="px-4 pt-3 pb-1 text-xs font-semibold text-neutral-500 flex items-center gap-1.5">{Icon && <Icon className="h-3.5 w-3.5" />}{title}</div>
      <div className="divide-y divide-neutral-100">{children}</div>
    </div>
  );
}

function MenuItem({ it, sub, onClick }) {
  const Icon = it.icon;
  return (
    <button onClick={onClick} className="w-full flex items-center justify-between px-4 py-3 active:bg-neutral-50">
      <span className="flex items-center gap-3 text-sm text-neutral-700 min-w-0">
        <span className="h-8 w-8 rounded-lg bg-neutral-100 flex items-center justify-center flex-shrink-0"><Icon className="h-4 w-4 text-neutral-600" /></span>
        <span className="truncate">{it.label}</span>
        {sub && <span className="text-[11px] text-neutral-400 truncate">· {sub}</span>}
      </span>
      <ChevronRight className="h-4 w-4 text-neutral-300 flex-shrink-0" />
    </button>
  );
}
