import { Link, Outlet, useNavigate, useLocation } from "react-router-dom";
import { useAuth } from "@/lib/auth";
import { Button } from "@/components/ui/button";
import {
  LayoutDashboard, Boxes, Layers, ClipboardList, FileText,
  ShoppingCart, Users, UserPlus, Truck, ShieldCheck,
  FileBox, Settings as SettingsIcon, LogOut, Menu, Calculator, UsersRound, Megaphone, Wrench, ScrollText,
  ArrowDownToLine, ArrowUpFromLine, Banknote, Undo2, Cog, CalendarRange, Search, Trash2, SlidersHorizontal, AlarmClock, Webhook, Library, Landmark, FileSearch, Wallet, Sparkles, BookOpen,
  Gavel, PackageCheck, BarChart3, ChevronLeft, ChevronRight, Wand2, X, Plug, MailCheck, PackageSearch, Send,
  UserCog, Factory, Gauge, Box, PiggyBank, FileSpreadsheet, ClipboardPen, FilePlus2, Files, FileCheck2, RotateCcw, Smartphone, Award, Microscope, Ruler, Network, Contact, MessageSquare
} from "lucide-react";
import { useState, useEffect, useRef, useCallback } from "react";
import api from "@/lib/api";
import GlobalSpinner from "@/components/erp/GlobalSpinner";
import QuickActions from "@/components/erp/QuickActions";
import Aria, { AriaButton } from "@/components/erp/Aria";
import SidebarNav from "@/components/erp/SidebarNav";
import useNewItems from "@/hooks/useNewItems";
import { ReceiptIcon, hydrateCurrency } from "@/lib/currency";
import { hydrateTheme } from "@/lib/theme";

function GlobalSearch() {
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const [results, setResults] = useState([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const boxRef = useRef(null);
  useEffect(() => {
    if (q.trim().length < 2) { setResults([]); return; }
    setLoading(true);
    const t = setTimeout(async () => {
      try { const r = await api.get(`/search?q=${encodeURIComponent(q.trim())}`); setResults(r.data?.results || []); setOpen(true); }
      catch (e) { /* ignore */ } finally { setLoading(false); }
    }, 250);
    return () => clearTimeout(t);
  }, [q]);
  useEffect(() => {
    const h = (e) => { if (boxRef.current && !boxRef.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, []);
  // Land on the record itself: a party opens its ledger, any other list opens showing just that record.
  const go = (r) => {
    setOpen(false); setQ(""); setResults([]);
    const party = r.type === "Customer" || r.type === "Supplier";
    nav(`${r.route}?${party ? "party" : "q"}=${encodeURIComponent(party ? r.id : r.label)}`);
  };
  return (
    <div ref={boxRef} className="relative w-full max-w-md">
      <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
      <input
        value={q}
        onChange={(e) => setQ(e.target.value)}
        onFocus={() => results.length && setOpen(true)}
        placeholder="Search anything: customer, invoice, WO, lead…"
        className="w-full h-9 pl-9 pr-3 rounded-sm border border-slate-200 bg-slate-50 text-sm focus:bg-white focus:border-red-300 focus:outline-none"
      />
      {open && q.trim().length >= 2 && (
        <div className="absolute z-50 mt-1 w-full bg-white border border-slate-200 rounded-sm shadow-lg max-h-96 overflow-auto">
          {loading && <div className="px-3 py-2 text-xs text-slate-400">Searching…</div>}
          {!loading && results.length === 0 && <div className="px-3 py-2 text-xs text-slate-400">No matches for "{q}"</div>}
          {results.map((r, i) => (
            <button key={i} onClick={() => go(r)} className="w-full text-left px-3 py-2 hover:bg-slate-50 flex items-center gap-2 border-b border-slate-50 last:border-0">
              <span className="text-[10px] uppercase tracking-wider text-red-600 font-semibold w-24 shrink-0">{r.type}</span>
              <span className="flex-1 truncate"><span className="font-medium">{r.label}</span>{r.sub ? <span className="text-slate-400 ml-2 text-xs">{r.sub}</span> : null}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// Shell-bar breadcrumb (Fiori shell bar / Odoo control panel): "Sales › Sale Invoices", so the
// page you are on is named in the same place on every screen. Picks the longest nav path that
// the current URL starts with, so /app/invoices/123/edit still reads "Sales › Sale Invoices".
function useCrumb(groups) {
  const { pathname } = useLocation();
  let best = null;
  for (const g of groups) {
    for (const it of g.items) {
      const hit = it.end ? pathname === it.to : (pathname === it.to || pathname.startsWith(it.to + "/"));
      if (hit && (!best || it.to.length > best.item.to.length)) best = { group: g.head, item: it };
    }
  }
  return best;
}

function Crumb({ groups }) {
  const c = useCrumb(groups);
  if (!c) return null;
  const Icon = c.item.icon;
  return (
    <nav aria-label="You are here" className="flex items-center gap-1.5 min-w-0 text-sm" data-testid="shell-crumb">
      {Icon && <Icon className="h-4 w-4 shrink-0 text-slate-500" aria-hidden="true" />}
      {c.group && <span className="text-slate-500 truncate hidden md:inline">{c.group}</span>}
      {c.group && <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-400 hidden md:inline" aria-hidden="true" />}
      <span className="font-semibold text-slate-900 truncate">{c.item.label}</span>
    </nav>
  );
}

// Phone card lists: a table marked .erp-stack shows one card per row below 640px (see the UI
// refresh block in index.css). Each cell needs its column name to print in front of the value;
// this writes it once per cell as tables render, so pages only have to add the class.
function useStackLabels(rootRef) {
  useEffect(() => {
    const root = rootRef.current;
    if (!root || typeof MutationObserver === "undefined") return;
    const label = () => {
      root.querySelectorAll("table.erp-stack td:not([data-l])").forEach((td) => {
        const table = td.closest("table");
        const head = table && table.tHead && table.tHead.rows[0];
        let i = 0; let p = td;
        while ((p = p.previousElementSibling)) i += p.colSpan || 1;
        const th = head && head.cells[i];
        // A cell spanning several columns is a message row ("No records"), not a field.
        td.setAttribute("data-l", th && (td.colSpan || 1) === 1 ? th.textContent.trim() : "");
      });
    };
    label();
    const mo = new MutationObserver(label);
    mo.observe(root, { childList: true, subtree: true });
    return () => mo.disconnect();
  }, [rootRef]);
}

// Grouped sidebar nav. To add a new department head, append a new group object below.
const NAV_GROUPS = [
  {
    head: null,
    items: [
      { to: "/app", label: "Dashboard", icon: LayoutDashboard, end: true, testid: "nav-dashboard" },
    ],
  },
  {
    // Full order-to-cash flow lives here now: every document a salesperson creates against a
    // customer, from first quote through to the invoice and the payment received for it.
    // Previously Sale Invoices/New Sale Invoice/Credit Notes were mis-filed under Accounts —
    // moved here (2026-08-19) so a "sales"-only user sees their own invoices on desktop the same
    // way they already do on mobile (MobileMenu.jsx's "My Business" group used moduleKey "sales"
    // for Sale Invoices all along; desktop was the odd one out).
    head: "Sales",
    moduleKey: "sales",
    roles: ["manager", "sales"],
    items: [
      { to: "/app/leads", label: "Leads", icon: UserPlus, testid: "nav-leads" },
      { to: "/app/customers", label: "Companies", icon: Users, testid: "nav-customers" },
      { to: "/app/quotations", label: "Estimate / Quotation", icon: FileSpreadsheet, testid: "nav-quotations" },
      { to: "/app/proforma", label: "Proforma Invoice", icon: FileCheck2, testid: "nav-proforma" },
      { to: "/app/docs/sale-orders", label: "Sale Orders", icon: Files, testid: "nav-sale-orders" },
      { to: "/app/sale-orders/new", label: "New Sale Order", icon: FilePlus2, testid: "nav-so-new", end: true },
      { to: "/app/email-docs", label: "POs & Payments Email", icon: MailCheck, testid: "nav-email-docs" },
      { to: "/app/po-tracker", label: "PO Tracker", icon: PackageSearch, testid: "nav-po-tracker" },
      { to: "/app/tenders", label: "Tenders", icon: FileSearch, testid: "nav-tenders" },
      { to: "/app/people", label: "People Directory", icon: Contact, testid: "nav-people" },
      { to: "/app/docs/delivery-challans", label: "Delivery Challans", icon: Truck, testid: "nav-delivery-challans" },
      { to: "/app/invoices", label: "Sale Invoices", icon: ReceiptIcon, testid: "nav-invoices" },
      { to: "/app/invoices/new", label: "New Sale Invoice", icon: ReceiptIcon, testid: "nav-invoice-new", end: true },
      { to: "/app/docs/credit-notes", label: "Credit Notes", icon: ReceiptIcon, testid: "nav-credit-notes" },
      { to: "/app/sale-returns", label: "Sale Returns", icon: Undo2, testid: "nav-sale-returns" },
      { to: "/app/payments-in", label: "Payment-In", icon: ArrowDownToLine, testid: "nav-payments-in" },
    ],
  },
  {
    // Backoffice bookkeeping/finance only — the sales documents themselves (invoices, credit
    // notes) now live in Sales above; this group is reports, ledgers, and money-in-the-bank.
    head: "Accounts",
    moduleKey: "accounts",
    roles: ["manager", "accountant", "ca"],
    items: [
      { to: "/app/accounting", label: "Accounting", icon: Calculator, testid: "nav-accounting" },
      { to: "/app/gst-reports", label: "GST Reports", icon: Landmark, testid: "nav-gst-reports" },
      { to: "/app/financial-statements", label: "Accounting Books", icon: BookOpen, testid: "nav-financials" },
      { to: "/app/bank-cash", label: "Cash & Bank", icon: Wallet, testid: "nav-bank-cash" },
      { to: "/app/statements", label: "Account Statements", icon: ScrollText, testid: "nav-statements" },
      { to: "/app/reminders", label: "Payment Reminders", icon: AlarmClock, testid: "nav-reminders" },
      { to: "/app/costing", label: "Costing & Profitability", icon: PiggyBank, testid: "nav-costing" },
    ],
  },
  {
    head: "Production",
    moduleKey: "production",
    roles: ["manager", "production", "design"],
    items: [
      { to: "/app/parts", label: "Part Master", icon: Box, testid: "nav-parts" },
      { to: "/app/part-library", label: "Parts Library", icon: Library, testid: "nav-part-library" },
      { to: "/app/fixture-concept", label: "AI Fixture Concept", icon: Sparkles, testid: "nav-fixture-concept" },
      { to: "/app/cad-viewer", label: "3D CAD Viewer", icon: FileBox, testid: "nav-cad-viewer" },
      { to: "/app/drawing-to-cad", label: "Drawing → 3D CAD", icon: Wand2, testid: "nav-drawing-to-cad" },
      { to: "/app/machining-quote", label: "Machining Quote", icon: Ruler, testid: "nav-machining-quote" },
      { to: "/app/bom", label: "BOM", icon: Layers, testid: "nav-bom" },
      { to: "/app/work-orders", label: "Work Orders", icon: Factory, testid: "nav-work-orders" },
      { to: "/app/machines", label: "Machines", icon: Gauge, testid: "nav-machines" },
      { to: "/app/planning", label: "Planning & Schedule", icon: CalendarRange, testid: "nav-planning" },
      { to: "/app/job-cards", label: "Job Cards", icon: ClipboardPen, testid: "nav-job-cards" },
      { to: "/app/job-work-out", label: "Job Work Out", icon: Network, testid: "nav-job-work-out" },
      { to: "/app/inventory", label: "Inventory", icon: Boxes, testid: "nav-inventory" },
      { to: "/app/bulk-items", label: "Bulk Item Update", icon: SlidersHorizontal, testid: "nav-bulk-items" },
    ],
  },
  {
    head: "Procurement",
    moduleKey: "procurement",
    roles: ["manager", "accountant", "ca", "production"],
    items: [
      { to: "/app/procurement/requisitions", label: "Purchase Requisition", icon: ClipboardList, testid: "nav-purchase-requisition" },
      { to: "/app/suppliers", label: "Suppliers", icon: Truck, testid: "nav-suppliers" },
      { to: "/app/procurement/sourcing", label: "Sourcing & Tendering", icon: Gavel, testid: "nav-sourcing-tendering" },
      { to: "/app/purchase-orders", label: "Purchase Orders", icon: ShoppingCart, testid: "nav-purchase-orders" },
      { to: "/app/purchase-orders/new", label: "New Purchase Order", icon: ShoppingCart, testid: "nav-po-new", end: true },
      { to: "/app/procurement/goods-receipt", label: "Goods Receipt", icon: PackageCheck, testid: "nav-goods-receipt" },
      { to: "/app/purchase-bills", label: "Purchase Bills", icon: ReceiptIcon, testid: "nav-vendor-bills" },
      { to: "/app/purchase-bills/new", label: "New Purchase Bill", icon: ReceiptIcon, testid: "nav-pb-new", end: true },
      { to: "/app/payments-out", label: "Payment-Out", icon: ArrowUpFromLine, testid: "nav-payments-out" },
      { to: "/app/procurement/spend-analytics", label: "Spend Analytics", icon: BarChart3, testid: "nav-spend-analytics" },
      { to: "/app/purchase-returns", label: "Purchase Returns", icon: Undo2, testid: "nav-purchase-returns" },
      { to: "/app/expenses", label: "Expenses", icon: Banknote, testid: "nav-expenses" },
    ],
  },
  {
    head: "Quality",
    moduleKey: "quality",
    roles: ["manager", "qc", "production"],
    items: [
      { to: "/app/qc", label: "QC Reports", icon: Microscope, testid: "nav-qc" },
      { to: "/app/documents", label: "Documents (ISO)", icon: FileBox, testid: "nav-documents" },
      { to: "/app/iso", label: "ISO QMS", icon: Award, testid: "nav-iso" },
    ],
  },
  {
    // Marketing is its own department (Dec 2026): its own "marketing" role, separate from Sales.
    // Sales is everything from a lead to the payment; Marketing is the social channels and the
    // content plan, and the Lead Ads it brings in land in Sales → Leads.
    head: "Marketing",
    moduleKey: "marketing",
    roles: ["manager", "marketing"],
    items: [
      { to: "/app/marketing", label: "Marketing Dashboard", icon: BarChart3, end: true, testid: "nav-marketing" },
      { to: "/app/marketing/posts", label: "Posts", icon: Send, testid: "nav-marketing-posts" },
      { to: "/app/marketing/comments", label: "Comments", icon: MessageSquare, testid: "nav-marketing-comments" },
      { to: "/app/marketing/content", label: "Content Plan", icon: Megaphone, testid: "nav-marketing-content" },
      { to: "/app/marketing/connections", label: "Connections", icon: Plug, testid: "nav-marketing-connections" },
    ],
  },
  {
    head: "HR",
    moduleKey: "hr",
    roles: ["manager"],
    items: [
      { to: "/app/hr", label: "HR", icon: UsersRound, testid: "nav-hr" },
      { to: "/app/people?kind=candidate", label: "Candidates", icon: Contact, testid: "nav-hr-candidates" },
    ],
  },
  {
    head: "Administration",
    moduleKey: "administration",
    adminOnly: true,
    items: [
      { to: "/app/users", label: "Users", icon: UserCog, testid: "nav-users" },
      { to: "/app/settings", label: "Settings", icon: SettingsIcon, testid: "nav-settings" },
      { to: "/app/doc-masters", label: "Document Masters", icon: Files, testid: "nav-doc-masters" },
      { to: "/app/audit", label: "Audit Log", icon: ScrollText, testid: "nav-audit" },
      { to: "/app/recycle-bin", label: "Recycle Bin", icon: Trash2, testid: "nav-recycle-bin" },
      { to: "/app/reset-data", label: "Reset Trial Data", icon: RotateCcw, testid: "nav-reset-data" },
      { to: "/app/webhooks", label: "Integrations / Webhooks", icon: Webhook, testid: "nav-webhooks" },
    ],
  },
];

// --- Sidebar sizing -----------------------------------------------------------------------
// The sidebar is drag-resizable, and the width is a real number rather than an open/closed
// boolean so the content area can reclaim exactly what the sidebar gives up. Below RAIL_SNAP the
// labels are dropped and it becomes an icon rail — that threshold is where the longest nav label
// stops fitting, so there is no in-between state with text cut off mid-word.
const RAIL_MIN = 64;    // icon rail
const RAIL_SNAP = 150;  // below this, labels are hidden
const RAIL_MAX = 380;
const RAIL_DEFAULT = 256;

export default function AppLayout() {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const [open, setOpen] = useState(false);
  const contentRef = useRef(null);
  useStackLabels(contentRef);
  const newItems = useNewItems(!!user);
  const [zoom, setZoom] = useState(() => { try { return parseFloat(localStorage.getItem("erp_zoom")) || 1; } catch (e) { return 1; } });
  useEffect(() => { try { document.documentElement.style.zoom = String(zoom); localStorage.setItem("erp_zoom", String(zoom)); } catch (e) {} }, [zoom]);
  const setZ = (z) => setZoom(Math.min(1.5, Math.max(0.7, Math.round(z * 100) / 100)));

  const [railW, setRailW] = useState(() => {
    try {
      const v = parseInt(localStorage.getItem("erp_rail_w"), 10);
      return Number.isFinite(v) ? Math.min(RAIL_MAX, Math.max(RAIL_MIN, v)) : RAIL_DEFAULT;
    } catch (e) { return RAIL_DEFAULT; }
  });
  const [dragging, setDragging] = useState(false);
  const rail = railW < RAIL_SNAP;   // icon-only mode
  useEffect(() => { try { localStorage.setItem("erp_rail_w", String(railW)); } catch (e) {} }, [railW]);

  // Drag on window rather than the handle, so the pointer can leave the 4px strip mid-drag
  // without the resize stopping — the usual reason a splitter feels sticky.
  useEffect(() => {
    if (!dragging) return;
    const move = (e) => {
      const x = (e.touches ? e.touches[0].clientX : e.clientX);
      setRailW(Math.min(RAIL_MAX, Math.max(RAIL_MIN, Math.round(x))));
    };
    const stop = () => setDragging(false);
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", stop);
    window.addEventListener("touchmove", move, { passive: true });
    window.addEventListener("touchend", stop);
    // Stops the cursor flickering to a text caret over every label while dragging.
    const prev = document.body.style.userSelect;
    document.body.style.userSelect = "none";
    document.body.style.cursor = "col-resize";
    return () => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", stop);
      window.removeEventListener("touchmove", move);
      window.removeEventListener("touchend", stop);
      document.body.style.userSelect = prev;
      document.body.style.cursor = "";
    };
  }, [dragging]);

  // Below Tailwind's lg breakpoint the sidebar is a slide-in drawer, always full width: an icon
  // rail chosen on a desktop would be no use on a phone.
  const [isDesktop, setIsDesktop] = useState(() => (typeof window === "undefined" ? true : window.matchMedia("(min-width: 1024px)").matches));
  useEffect(() => {
    const mq = window.matchMedia("(min-width: 1024px)");
    const h = (e) => { setIsDesktop(e.matches); if (e.matches) setOpen(false); };
    mq.addEventListener ? mq.addEventListener("change", h) : mq.addListener(h);
    return () => { mq.removeEventListener ? mq.removeEventListener("change", h) : mq.removeListener(h); };
  }, []);
  const showRail = isDesktop && rail;

  // Keyboard: "/" finds a page, Ctrl+B (Cmd+B on a Mac) folds the sidebar to icons and back,
  // Esc closes the phone drawer. "/" is ignored while typing so it can still be typed in a field.
  const filterRef = useRef(null);
  useEffect(() => {
    const typing = (el) => el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName));
    const onKey = (e) => {
      if (e.key === "Escape" && open) { setOpen(false); return; }
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && (e.key === "b" || e.key === "B")) {
        if (!isDesktop || typing(document.activeElement)) return;
        e.preventDefault();
        setRailW((w) => (w < RAIL_SNAP ? RAIL_DEFAULT : RAIL_MIN));
        return;
      }
      if (e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey && !typing(document.activeElement)) {
        e.preventDefault();
        if (!isDesktop) setOpen(true);
        else if (railW < RAIL_SNAP) setRailW(RAIL_DEFAULT);
        setTimeout(() => filterRef.current?.focus(), 180);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, isDesktop, railW]);

  // Stop the page behind the drawer scrolling under your thumb.
  useEffect(() => {
    if (!open || isDesktop) return;
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = prev; };
  }, [open, isDesktop]);

  // --- Density -----------------------------------------------------------------------------
  // "Fit first, scroll last." Pages read these variables instead of hard-coding sizes, so as the
  // content area narrows the padding and gaps give way BEFORE the text does, and the text stops
  // shrinking at a floor that is still readable (11px). Past that point nothing can give, and the
  // page scrolls — which is the intended behaviour, not a failure.
  //
  // Driven off the real available width (viewport minus the sidebar) rather than a CSS media
  // query, because dragging the sidebar changes the space without changing the viewport at all.
  const applyDensity = useCallback((w) => {
    // Below lg the sidebar is a drawer over the page, so it takes no width from the content.
    // (It used to be subtracted anyway, which pushed the fixed save bar on document forms 256px
    // to the right on a phone, half off the screen in Koshix portrait.)
    const desktop = typeof window === "undefined" || window.matchMedia("(min-width: 1024px)").matches;
    if (!desktop) w = 0;
    const avail = Math.max(320, (typeof window !== "undefined" ? window.innerWidth : 1440) - w);
    const t = Math.min(1, Math.max(0, (avail - 900) / 700));   // 0 at 900px, 1 at 1600px
    const lerp = (a, b) => (a + (b - a) * t);
    const r = document.documentElement.style;
    r.setProperty("--erp-fs", `${lerp(11, 14).toFixed(2)}px`);        // table/body text
    r.setProperty("--erp-fs-sm", `${lerp(10, 12).toFixed(2)}px`);     // labels, captions
    r.setProperty("--erp-cell-x", `${lerp(4, 12).toFixed(2)}px`);     // cell padding, horizontal
    r.setProperty("--erp-cell-y", `${lerp(3, 8).toFixed(2)}px`);      // cell padding, vertical
    r.setProperty("--erp-gap", `${lerp(6, 16).toFixed(2)}px`);        // grid gaps
    r.setProperty("--erp-pad", `${lerp(12, 32).toFixed(2)}px`);       // page padding
    r.setProperty("--erp-avail", `${avail}px`);
    // Published so fixed-position elements (the sticky save bars on document forms) can align to
    // the content area. They used to hardcode lg:left-64, which stopped being true the moment the
    // sidebar became draggable.
    r.setProperty("--erp-rail-w", `${w}px`);
  }, []);

  useEffect(() => {
    api.get("/masters").then(r => { hydrateCurrency(r.data); hydrateTheme(r.data); }).catch(() => {});
  }, []);

  useEffect(() => {
    applyDensity(railW);
    const onResize = () => applyDensity(railW);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [railW, applyDensity]);

  if (!user) {
    nav("/login");
    return null;
  }

  const _role = user.role || "admin";
  // Per-user module_access (set by an admin in Users & Permissions) overrides the role-based
  // default when present — same mechanism and same module keys as the mobile menu
  // (MobileMenu.jsx), so one toggle controls a user's access on both surfaces. Admin always sees
  // everything regardless, so an override can never lock the admin account itself out.
  const _overrides = user.module_access || {};
  const visibleGroups = NAV_GROUPS.filter(g => {
    if (_role === "admin") return true;       // admin sees everything
    if (g.moduleKey && Object.prototype.hasOwnProperty.call(_overrides, g.moduleKey)) {
      return _overrides[g.moduleKey] === true;
    }
    if (g.adminOnly) return false;            // admin-only groups hidden from others
    if (_role === "trial") return true;       // trial evaluates the full product
    if (!g.roles) return true;                // ungated groups (e.g. Dashboard) visible to all
    return g.roles.includes(_role);           // department groups gated by role
  });

  const handleLogout = () => { logout(); nav("/"); };

  return (
    <div className="min-h-screen flex" style={{ background: "var(--erp-page, #F5F6F7)" }} data-testid="app-shell">
      {/* Phone/tablet: dim the page behind the drawer; a tap on it closes the drawer. */}
      <div
        onClick={() => setOpen(false)}
        aria-hidden="true"
        data-testid="sidebar-backdrop"
        className={`lg:hidden fixed inset-0 z-30 bg-slate-900/40 transition-opacity duration-200 ${open ? "opacity-100" : "opacity-0 pointer-events-none"}`}
      />
      <aside
        style={{ width: isDesktop ? railW : "min(18rem, 85vw)" }}
        className={`rail fixed lg:sticky top-0 left-0 z-40 h-screen flex-shrink-0 flex flex-col shadow-xl lg:shadow-none transition-transform duration-200 ease-out lg:translate-x-0 ${open ? "translate-x-0" : "-translate-x-full"} ${dragging ? "" : "lg:transition-[width]"}`}
        data-rail={showRail ? "icons" : "full"}
        aria-label="Sidebar"
      >
        <div className={`rail-edge h-16 shrink-0 flex items-center border-b ${showRail ? "justify-center px-0" : "px-5"}`}>
          <Link to="/app" onClick={() => setOpen(false)} className="flex items-center gap-2.5 min-w-0" title="Denplex ERP">
            <img src="/denplex-logo.png" alt="Denplex" className="h-8 w-8 object-contain shrink-0 bg-white rounded-sm p-0.5" />
            {!showRail && <span className="font-display font-bold tracking-tight text-white truncate">DENPLEX ERP</span>}
          </Link>
          {!isDesktop && (
            <button onClick={() => setOpen(false)} aria-label="Close menu" data-testid="mobile-menu-close" className="rail-item ml-auto h-8 w-8 flex items-center justify-center rounded-sm">
              <X className="h-5 w-5" />
            </button>
          )}
        </div>
        <SidebarNav
          groups={visibleGroups}
          rail={showRail}
          onNavigate={() => setOpen(false)}
          onExpand={() => setRailW(RAIL_DEFAULT)}
          filterRef={filterRef}
          badges={newItems.badges}
        />
        <div className={`rail-foot shrink-0 ${showRail ? "p-2" : "p-3"}`}>
          <Link
            to="/app/profile"
            onClick={() => setOpen(false)}
            className={`rail-item block rounded-sm ${showRail ? "px-0 py-2 text-center" : "px-2 py-1"}`}
            data-testid="nav-profile"
            title={`${user.name} · ${user.role}`}
          >
            {showRail ? (
              <div className="mx-auto h-7 w-7 rounded-full text-xs font-semibold flex items-center justify-center" style={{ background: "var(--erp-rail-bg-dark)", color: "#fff" }}>
                {String(user.name || "?").trim().charAt(0).toUpperCase()}
              </div>
            ) : (
              <>
                <div className="rail-head text-xs uppercase tracking-wider">Signed in</div>
                <div className="text-sm font-medium text-white truncate">{user.name}</div>
                <div className="rail-head text-xs uppercase tracking-wider mt-0.5">{user.role}</div>
              </>
            )}
          </Link>
          <Button
            variant="ghost"
            onClick={handleLogout}
            className={`rail-item w-full rounded-sm mt-2 ${showRail ? "justify-center px-0" : "justify-start"}`}
            data-testid="logout-button"
            title="Sign out"
          >
            <LogOut className="h-4 w-4 shrink-0" />{!showRail && <span className="ml-2">Sign out</span>}
          </Button>
        </div>

        {/* Drag handle. Sits just outside the sidebar's right edge so it is grabbable without
            overlapping the nav items. Double-click toggles between icon rail and default width —
            the same gesture people already expect from a splitter. */}
        <div
          onMouseDown={(e) => { e.preventDefault(); setDragging(true); }}
          onTouchStart={() => setDragging(true)}
          onDoubleClick={() => setRailW(rail ? RAIL_DEFAULT : RAIL_MIN)}
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize sidebar"
          title="Drag to resize · double-click to collapse"
          data-testid="sidebar-resize"
          className="hidden lg:block absolute top-0 right-0 h-full w-1.5 translate-x-1/2 cursor-col-resize z-50 group"
        >
          <div className={`rail-grip h-full w-full transition-colors ${dragging ? "is-dragging" : ""}`} />
        </div>
        <button
          onClick={() => setRailW(rail ? RAIL_DEFAULT : RAIL_MIN)}
          title={rail ? "Expand sidebar (Ctrl+B)" : "Collapse to icons (Ctrl+B)"}
          aria-label={rail ? "Expand sidebar" : "Collapse sidebar"}
          data-testid="sidebar-toggle"
          className="rail-btn hidden lg:flex absolute top-5 -right-3 z-50 h-6 w-6 items-center justify-center rounded-full shadow"
        >
          {rail ? <ChevronRight className="h-3.5 w-3.5" /> : <ChevronLeft className="h-3.5 w-3.5" />}
        </button>
      </aside>
      <main className="flex-1 min-w-0">
        {user.role === "trial" && user.trial_expires_at && (
          <div className="bg-red-600 text-white text-xs px-4 py-2 flex items-center justify-between" data-testid="trial-banner">
            <div>
              <strong>Trial account</strong> — view + create only. Edits and deletions are disabled.
            </div>
            <a href="mailto:admin@denplex.co?subject=Denplex%20ERP%20licence" className="underline">Upgrade →</a>
          </div>
        )}
        <div className="hidden lg:flex sticky top-0 z-30 bg-white border-b border-slate-200 h-14 items-center px-6 gap-4">
          <div className="min-w-0 max-w-[40%]"><Crumb groups={visibleGroups} /></div>
          <div className="flex-1 flex justify-center min-w-0"><GlobalSearch /></div>
          <div className="flex items-center gap-2 shrink-0"><QuickActions groups={visibleGroups} /><AriaButton /></div>
          <div className="inline-flex items-center gap-1 text-xs shrink-0" title="Zoom the whole app (pages & dialogs)">
            <button onClick={() => setZ(zoom - 0.1)} className="px-2 py-1 rounded-sm border border-slate-200 hover:bg-slate-50 font-semibold">A−</button>
            <button onClick={() => setZ(1)} className="px-2 py-1 rounded-sm border border-slate-200 hover:bg-slate-50 tabular-nums w-12 text-slate-600">{Math.round(zoom * 100)}%</button>
            <button onClick={() => setZ(zoom + 0.1)} className="px-2 py-1 rounded-sm border border-slate-200 hover:bg-slate-50 font-semibold">A+</button>
          </div>
        </div>
        {/* Phone/tablet bar (this is what Koshix shows when a tile opens an ERP page in portrait):
            menu, the page name, search, and a way back to the Koshix home. Sign out stays in the
            menu drawer; it used to sit here as a bare icon right where the thumb lands. */}
        <div className="lg:hidden sticky top-0 z-30 bg-white border-b border-slate-200">
          <div className="h-14 flex items-center px-2 gap-1">
            <Button variant="ghost" size="icon" className="relative h-11 w-11 shrink-0" onClick={() => setOpen(!open)} aria-label={newItems.total ? `Open menu, ${newItems.total} new` : "Open menu"} data-testid="mobile-menu-toggle"><Menu className="h-5 w-5" />{newItems.total > 0 && <span className="menu-new-dot" aria-hidden="true" />}</Button>
            <div className="flex-1 min-w-0 px-1"><Crumb groups={visibleGroups} /></div>
            <Link to="/m" aria-label="Back to Koshix home" title="Koshix home" data-testid="mobile-koshix-home"
              className="h-11 w-11 shrink-0 inline-flex items-center justify-center rounded-md text-slate-700 hover:bg-slate-100">
              <Smartphone className="h-5 w-5" />
            </Link>
            <Link to="/app/profile" aria-label="Your profile" title={user.name} data-testid="mobile-profile"
              className="h-11 w-11 shrink-0 inline-flex items-center justify-center">
              <span className="h-8 w-8 rounded-full bg-slate-900 text-white text-xs font-semibold flex items-center justify-center">
                {String(user.name || "?").trim().charAt(0).toUpperCase()}
              </span>
            </Link>
          </div>
        </div>
        <div className="lg:hidden bg-white border-b border-slate-200 px-3 py-2 flex items-center gap-2"><div className="flex-1 min-w-0"><GlobalSearch /></div><QuickActions groups={visibleGroups} compact /><AriaButton compact /></div>
        {/* No max-width. The 1500px cap meant collapsing the sidebar bought nothing on a wide
            screen — the freed space just became margin. Padding now comes from the density
            scale, so it tightens as the window narrows instead of holding 32px either side of a
            table that no longer fits. */}
        <div ref={contentRef} data-erp-content style={{ padding: "var(--erp-pad, 24px)" }}>
          <Outlet />
        </div>
      </main>
      <GlobalSpinner />
      <Aria />
      {/* Pop-ups come from the one Toaster in App.js; a second one here showed each pop-up twice. */}
    </div>
  );
}
