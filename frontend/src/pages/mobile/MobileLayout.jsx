import { useState } from "react";
import { Outlet, NavLink, useNavigate } from "react-router-dom";
import { useAuth } from "@/lib/auth";
import { COMPANY_FULL } from "@/lib/brand";
import { inr } from "@/lib/mobileData";
import { canSeeMoney, MASKED_AMOUNT } from "@/lib/roleAccess";
import {
  Home, LayoutGrid, Package, Menu as MenuIcon, Bell, Settings as SettingsIcon,
  AlertTriangle, CalendarClock, PackageX, Landmark, ChevronRight, CheckCircle2, WifiOff,
} from "lucide-react";
import { MobileDataProvider, useMobileData } from "./MobileDataContext";
import { Sheet, haptic, timeAgo, useTick, fmtDate } from "./mobileKit";
import { useTiles } from "./koshixTiles";
import useNewItems, { NewItemsContext } from "@/hooks/useNewItems";

// Mobile-first shell for the Koshix app: sticky top bar + bottom tab nav.
// Kept as a separate route tree (mounted at /m) from the desktop AppLayout so it can be
// designed purpose-built for small screens rather than a responsive squeeze of the desktop UI.
//
// Visual design pass (2026-08-11): moved off the light-blue "fintech app" palette v1 borrowed
// from Vyapar toward Denplex's own red/black identity — dark header instead of white, warm
// neutral background instead of blue-tinted, neutral-toned (not slate/blue-toned) grays
// throughout.
//
// Interaction pass (2026-12-18): one shared data load for all tabs (MobileDataContext), the bell
// now opens what needs attention (overdue sales, bills falling due, low stock, cheques), and the
// header says how fresh the numbers are.
//
// Daily-job tiles (2026-12-18): the bottom bar gets a fifth tab, the tile each person picks in
// Menu (see koshixTiles.js).
const TABS = [
  { to: "/m", label: "Home", icon: Home, end: true },
  { to: "/m/dashboard", label: "Dashboard", icon: LayoutGrid },
  { to: "/m/items", label: "Items", icon: Package },
  { to: "/m/menu", label: "Menu", icon: MenuIcon },
];

export default function MobileLayout() {
  return (
    <MobileDataProvider>
      <Shell />
    </MobileDataProvider>
  );
}

function Shell() {
  const nav = useNavigate();
  const { data, updatedAt, refreshing, error } = useMobileData();
  const [bellOpen, setBellOpen] = useState(false);
  useTick();
  const alertCount = data?.alerts?.count || 0;
  // The middle tab is the daily-job tile each person picks in Menu > Daily jobs > Edit.
  const { user } = useAuth();
  const { tab: picked } = useTiles(user);
  const newItems = useNewItems(!!user);
  const tabs = picked && picked.to !== "/m/items"
    ? [TABS[0], TABS[1], { to: picked.to, label: picked.label, icon: picked.icon }, TABS[2], TABS[3]]
    : TABS;

  return (
    <div className="min-h-screen bg-[#F7F6F4] flex flex-col">
      <header className="sticky top-0 z-30 bg-[#171717] px-3 h-14 flex items-center justify-between border-b-2 border-red-600">
        <div className="flex items-center gap-2.5 min-w-0">
          <img src="/denplex-logo.png" alt="" className="h-8 w-8 rounded-md object-contain bg-white p-0.5 flex-shrink-0" />
          <div className="min-w-0">
            <div className="font-display font-bold text-white text-[15px] truncate leading-tight">{COMPANY_FULL}</div>
            <div className="text-[10px] text-neutral-400 leading-tight mt-0.5 flex items-center gap-1">
              {refreshing ? (
                <><span className="h-1.5 w-1.5 rounded-full bg-red-500 animate-pulse" /> Updating…</>
              ) : error ? (
                <><WifiOff className="h-3 w-3" /> Couldn't refresh · showing {updatedAt ? `data from ${timeAgo(updatedAt)}` : "saved data"}</>
              ) : updatedAt ? (
                <>Updated {timeAgo(updatedAt)}</>
              ) : null}
            </div>
          </div>
        </div>
        <div className="flex items-center gap-1 flex-shrink-0 ml-2">
          <button
            aria-label={alertCount ? `${alertCount} things need attention` : "Notifications"}
            onClick={() => { haptic(); setBellOpen(true); }}
            className="relative h-10 w-10 flex items-center justify-center text-neutral-300 active:text-red-500"
          >
            <Bell className="h-5 w-5" />
            {alertCount > 0 && (
              <span className="absolute top-1.5 right-1 min-w-[16px] h-4 px-1 rounded-full bg-red-600 text-white text-[10px] font-bold leading-4 text-center tabular-nums">
                {alertCount > 9 ? "9+" : alertCount}
              </span>
            )}
          </button>
          <button aria-label="Settings" onClick={() => nav("/app/settings")} className="h-10 w-10 flex items-center justify-center text-neutral-300 active:text-red-500">
            <SettingsIcon className="h-5 w-5" />
          </button>
        </div>
      </header>

      <main className="flex-1 pb-24 w-full max-w-xl mx-auto">
        <NewItemsContext.Provider value={newItems}>
          <Outlet />
        </NewItemsContext.Provider>
      </main>

      <nav className={`fixed bottom-0 left-0 right-0 bg-white/95 backdrop-blur border-t border-neutral-200 grid ${tabs.length === 5 ? "grid-cols-5" : "grid-cols-4"} z-30 max-w-xl mx-auto pb-[env(safe-area-inset-bottom)]`}>
        {tabs.map((t) => (
          <NavLink
            key={t.to}
            to={t.to}
            end={t.end}
            onClick={() => { haptic(); window.scrollTo({ top: 0 }); }}
            className={({ isActive }) =>
              `flex flex-col items-center justify-center py-2 text-[11px] font-medium transition-colors ${isActive ? "text-red-600" : "text-neutral-500"}`
            }
          >
            {({ isActive }) => (
              <>
                <span className={`relative flex items-center justify-center h-7 w-12 rounded-full mb-0.5 transition-all duration-200 ${isActive ? "bg-red-50 scale-100" : "scale-90"}`}>
                  <t.icon className="h-5 w-5" strokeWidth={isActive ? 2.4 : 2} />
                  {newItems.badges[t.to]?.count > 0 && (
                    <span className="absolute -top-1.5 -right-1.5 min-w-[17px] h-[17px] px-1 rounded-full bg-red-600 text-white text-[10px] font-bold leading-[17px] text-center tabular-nums ring-2 ring-white"
                      aria-label={newItems.badges[t.to].title}>
                      {newItems.badges[t.to].count > 9 ? "9+" : newItems.badges[t.to].count}
                    </span>
                  )}
                </span>
                <span className="truncate max-w-full px-0.5">{t.label}</span>
              </>
            )}
          </NavLink>
        ))}
      </nav>

      <AlertsSheet open={bellOpen} onOpenChange={setBellOpen} />
    </div>
  );
}

function AlertsSheet({ open, onOpenChange }) {
  const nav = useNavigate();
  const { user } = useAuth();
  const showMoney = canSeeMoney(user);
  const { data } = useMobileData();
  const a = data?.alerts;
  const go = (to, state) => { onOpenChange(false); nav(to, state ? { state } : undefined); };
  const money = (n) => (showMoney ? inr(n) : MASKED_AMOUNT);

  const empty = !a || a.count === 0;
  return (
    <Sheet open={open} onOpenChange={onOpenChange} title="Needs attention" subtitle={empty ? undefined : "Tap anything to open it"}>
      {empty && (
        <div className="flex flex-col items-center text-center py-10">
          <CheckCircle2 className="h-10 w-10 text-emerald-500" />
          <div className="font-semibold text-neutral-800 mt-3">All clear</div>
          <div className="text-xs text-neutral-500 mt-1">No overdue sales, bills due this week, low stock or pending cheques.</div>
        </div>
      )}

      {!empty && (
        <div className="space-y-3">
          {a.overdueSales.length > 0 && (
            <Group icon={AlertTriangle} tone="red" title={`Overdue payments to collect (${a.overdueSales.length})`}>
              {a.overdueSales.slice(0, 8).map((t) => (
                <AlertRow
                  key={t.id}
                  title={t.party || "—"}
                  sub={`#${t.code || "—"} · due ${fmtDate(t.dueDate)} · ${t.overdueDays} day${t.overdueDays === 1 ? "" : "s"} late`}
                  right={money(t.balance)}
                  onClick={() => go("/m", { openTxn: { kind: t.kind, id: t.id } })}
                />
              ))}
              {a.overdueSales.length > 8 && <More onClick={() => go("/m", { filter: "overdue" })} label="See all overdue" />}
            </Group>
          )}

          {a.billsDue.length > 0 && (
            <Group icon={CalendarClock} tone="amber" title={`Bills due within a week (${a.billsDue.length})`}>
              {a.billsDue.slice(0, 6).map((t) => (
                <AlertRow
                  key={t.id}
                  title={t.party || "—"}
                  sub={`#${t.code || "—"} · ${t.overdueDays > 0 ? `${t.overdueDays} days past due` : `due ${fmtDate(t.dueDate)}`}`}
                  right={money(t.balance)}
                  onClick={() => go("/m", { openTxn: { kind: t.kind, id: t.id } })}
                />
              ))}
            </Group>
          )}

          {a.lowStock > 0 && (
            <Group icon={PackageX} tone="amber" title="Stock">
              <AlertRow
                title={`${a.lowStock} item${a.lowStock === 1 ? "" : "s"} at or below reorder level`}
                sub="Open the list in Items"
                onClick={() => go("/m/items", { filter: "low" })}
              />
            </Group>
          )}

          {a.pendingCheques > 0 && (
            <Group icon={Landmark} tone="neutral" title="Cheques">
              <AlertRow
                title={`${a.pendingCheques} cheque${a.pendingCheques === 1 ? "" : "s"} still to clear`}
                sub="Open Bank & Cash"
                onClick={() => go("/app/bank-cash")}
              />
            </Group>
          )}
        </div>
      )}
    </Sheet>
  );
}

function Group({ icon: Icon, tone, title, children }) {
  const toneCls = tone === "red" ? "text-red-600" : tone === "amber" ? "text-amber-600" : "text-neutral-500";
  return (
    <div className="bg-white rounded-xl border border-neutral-200 overflow-hidden">
      <div className={`px-3.5 pt-3 pb-1.5 text-xs font-semibold flex items-center gap-1.5 ${toneCls}`}>
        <Icon className="h-3.5 w-3.5" /> {title}
      </div>
      <div className="divide-y divide-neutral-100">{children}</div>
    </div>
  );
}

function AlertRow({ title, sub, right, onClick }) {
  return (
    <button onClick={() => { haptic(); onClick(); }} className="w-full flex items-center justify-between gap-3 px-3.5 py-2.5 text-left active:bg-neutral-50">
      <div className="min-w-0">
        <div className="text-sm font-medium text-neutral-900 truncate">{title}</div>
        {sub && <div className="text-[11px] text-neutral-500 truncate">{sub}</div>}
      </div>
      <div className="flex items-center gap-1 flex-shrink-0">
        {right && <span className="text-sm font-semibold text-neutral-900 tabular-nums">{right}</span>}
        <ChevronRight className="h-4 w-4 text-neutral-300" />
      </div>
    </button>
  );
}

function More({ onClick, label }) {
  return (
    <button onClick={onClick} className="w-full px-3.5 py-2.5 text-xs font-semibold text-red-600 text-left active:bg-neutral-50">
      {label}
    </button>
  );
}
