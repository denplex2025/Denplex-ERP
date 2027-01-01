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
  ArrowUp, ArrowDown, Eye, EyeOff, Pencil, RotateCcw,
  PackageSearch, Megaphone, Send, CalendarDays, Plug,
} from "lucide-react";
import { clearMobileCache } from "./MobileDataContext";
import { SearchBox, Sheet, haptic } from "./mobileKit";
import { useTiles } from "./koshixTiles";
import { useNewItemsBadges } from "@/hooks/useNewItems";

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
      { label: "PO Tracker", icon: PackageSearch, to: "/app/po-tracker" },
      { label: "Purchase Orders", icon: ClipboardList, to: "/app/purchase-orders" },
      { label: "Items", icon: Boxes, to: "/app/inventory" },
    ],
  },
  {
    title: "Marketing",
    moduleKey: "marketing",
    roles: ["manager", "marketing"],
    items: [
      { label: "Marketing Dashboard", icon: Megaphone, to: "/m/marketing" },
      { label: "Posts", icon: Send, to: "/m/marketing/posts" },
      { label: "Content Plan", icon: CalendarDays, to: "/app/marketing/content" },
      { label: "Connections", icon: Plug, to: "/app/marketing/connections" },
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
      { label: "Account Statements", icon: FileBarChart, to: "/app/statements" },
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

  const tiles = useTiles(user);
  const { badges } = useNewItemsBadges();
  const [editing, setEditing] = useState(false);
  const openTile = (t) => { haptic(); nav(t.to); };

  return (
    <div className="px-3 pt-3 pb-6 space-y-3">
      {/* Daily jobs: Koshix's own tiles, in the order each person sets */}
      {tiles.ordered.length > 0 && (
        <div>
          <div className="flex items-center justify-between mb-2 px-0.5">
            <div className="text-xs font-semibold text-neutral-500 uppercase tracking-wide">Daily jobs</div>
            <button onClick={() => { haptic(); setEditing(true); }} className="flex items-center gap-1 text-xs font-semibold text-red-600 active:opacity-70">
              <Pencil className="h-3.5 w-3.5" /> Edit
            </button>
          </div>
          {tiles.shown.length === 0 ? (
            <button onClick={() => setEditing(true)} className="w-full bg-white rounded-xl border border-dashed border-neutral-300 py-6 text-sm text-neutral-500">
              All tiles are hidden. Tap to choose some.
            </button>
          ) : (
            <div className="grid grid-cols-3 gap-2.5">
              {tiles.shown.map((t) => (
                <button
                  key={t.key}
                  onClick={() => openTile(t)}
                  className="relative bg-white rounded-xl border border-neutral-200 aspect-[1/0.9] flex flex-col items-center justify-center gap-2 px-1 active:scale-95 active:bg-neutral-50 transition-transform"
                >
                  <span className="h-11 w-11 rounded-xl bg-[#171717] text-white flex items-center justify-center">
                    <t.icon className="h-5 w-5" />
                  </span>
                  <span className="text-[12px] font-semibold text-neutral-800 text-center leading-tight">{t.label}</span>
                  {tiles.tab?.key === t.key && !badges[t.to]?.count && <span className="absolute top-1.5 right-1.5 h-1.5 w-1.5 rounded-full bg-red-600" aria-label="In the bottom bar" />}
                  {badges[t.to]?.count > 0 && (
                    <span className="absolute top-2 right-2 min-w-[20px] h-5 px-1.5 rounded-full bg-red-600 text-white text-[11px] font-bold leading-5 text-center tabular-nums ring-2 ring-white shadow-sm"
                      aria-label={badges[t.to].title}>
                      {badges[t.to].count > 99 ? "99+" : badges[t.to].count}
                    </span>
                  )}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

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

      {!matches && visibleGroups.length > 0 && (
        <div className="text-xs font-semibold text-neutral-500 uppercase tracking-wide px-0.5 pt-1">All pages</div>
      )}
      {!matches && visibleGroups.map((g) => (
        <MenuGroup key={g.title} title={g.title}>
          {g.items.map((it) => <MenuItem key={it.label} it={it} onClick={() => open({ ...it, group: g.title })} />)}
        </MenuGroup>
      ))}

      <button onClick={() => { haptic(); nav("/app/profile"); }} className="w-full bg-white rounded-xl p-4 border border-neutral-200 flex items-center gap-3 text-left active:bg-neutral-50">
        <div className="h-11 w-11 rounded-full bg-[#171717] text-white flex items-center justify-center font-bold text-sm flex-shrink-0">{initials}</div>
        <div className="min-w-0 flex-1">
          <div className="font-semibold text-neutral-900 truncate">{user?.name || "User"}</div>
          <div className="text-xs text-neutral-500 mt-0.5 truncate">{user?.email}</div>
          <div className="text-[10px] uppercase font-semibold text-red-600 mt-1">{user?.role || ""}</div>
        </div>
        <ChevronRight className="h-4 w-4 text-neutral-300" />
      </button>

      <button
        onClick={() => { clearMobileCache(); logout(); nav("/login"); }}
        className="w-full flex items-center justify-center gap-2 bg-white rounded-xl border border-neutral-200 py-3 text-sm font-semibold text-red-600 active:bg-red-50"
      >
        <LogOut className="h-4 w-4" /> Log Out
      </button>

      <div className="text-center text-[11px] text-neutral-400 pt-1">Koshix · Denplex ERP</div>

      <TileEditor open={editing} onOpenChange={setEditing} tiles={tiles} />
    </div>
  );
}

/** Reorder, hide and pick the bottom-bar tile. Every change saves at once. */
function TileEditor({ open, onOpenChange, tiles }) {
  return (
    <Sheet
      open={open}
      onOpenChange={onOpenChange}
      title="Edit daily jobs"
      subtitle="Move tiles up or down, hide the ones you don't use, and pick one for the bottom bar."
      footer={
        <div className="grid grid-cols-2 gap-2">
          <button onClick={() => { haptic(); tiles.reset(); }} className="flex items-center justify-center gap-1.5 rounded-lg bg-white border border-neutral-300 text-neutral-800 py-2.5 text-sm font-semibold active:bg-neutral-100">
            <RotateCcw className="h-4 w-4" /> Reset
          </button>
          <button onClick={() => onOpenChange(false)} className="rounded-lg bg-red-600 text-white py-2.5 text-sm font-semibold active:bg-red-700">
            Done
          </button>
        </div>
      }
    >
      <div className="bg-white rounded-xl border border-neutral-200 divide-y divide-neutral-100 overflow-hidden">
        {tiles.ordered.map((t, i) => {
          const isHidden = tiles.hidden.has(t.key);
          const isTab = tiles.tab?.key === t.key;
          return (
            <div key={t.key} className={`flex items-center gap-2 px-3 py-2.5 ${isHidden ? "opacity-50" : ""}`}>
              <span className="h-8 w-8 rounded-lg bg-neutral-100 flex items-center justify-center flex-shrink-0"><t.icon className="h-4 w-4 text-neutral-600" /></span>
              <div className="flex-1 min-w-0">
                <div className="text-sm font-medium text-neutral-900 truncate">{t.label}</div>
                {t.to !== "/m/items" ? (
                  <button
                    onClick={() => { haptic(); tiles.setTab(t.key); }}
                    className={`text-[11px] font-semibold ${isTab ? "text-red-600" : "text-neutral-400"}`}
                  >
                    {isTab ? "● In bottom bar" : "Put in bottom bar"}
                  </button>
                ) : (
                  <div className="text-[11px] text-neutral-400">Already in the bottom bar as Items</div>
                )}
              </div>
              <IconBtn label="Move up" disabled={i === 0} onClick={() => tiles.move(t.key, -1)}><ArrowUp className="h-4 w-4" /></IconBtn>
              <IconBtn label="Move down" disabled={i === tiles.ordered.length - 1} onClick={() => tiles.move(t.key, 1)}><ArrowDown className="h-4 w-4" /></IconBtn>
              <IconBtn label={isHidden ? "Show tile" : "Hide tile"} onClick={() => tiles.toggleHidden(t.key)}>
                {isHidden ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </IconBtn>
            </div>
          );
        })}
      </div>
    </Sheet>
  );
}

function IconBtn({ label, disabled, onClick, children }) {
  return (
    <button
      aria-label={label}
      disabled={disabled}
      onClick={() => { haptic(); onClick(); }}
      className="h-8 w-8 rounded-lg flex items-center justify-center text-neutral-600 active:bg-neutral-100 disabled:opacity-25 flex-shrink-0"
    >
      {children}
    </button>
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
