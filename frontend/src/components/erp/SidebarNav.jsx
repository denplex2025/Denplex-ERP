import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { useEffect, useMemo, useRef, useState, forwardRef } from "react";
import { ChevronDown, Search, Star, X, ChevronsDownUp, ChevronsUpDown } from "lucide-react";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";

// -------------------------------------------------------------------------------------------
// Sidebar navigation: the part of the sidebar between the logo and the signed-in footer.
//
// AppLayout owns the shell (width, drag-resize, mobile drawer) and does the role gating; this
// component only ever receives groups the user is allowed to see, so nothing here can widen
// access. Everything it adds is a viewing preference kept in localStorage on this browser:
//   - groups that the user folded away           (erp_nav_closed)
//   - pages the user pinned to the top           (erp_nav_pins)
// -------------------------------------------------------------------------------------------

const LS_CLOSED = "erp_nav_closed";
const LS_PINS = "erp_nav_pins";

const readList = (key) => {
  try {
    const v = JSON.parse(localStorage.getItem(key) || "[]");
    return Array.isArray(v) ? v.filter((x) => typeof x === "string") : [];
  } catch (e) { return []; }
};
const writeList = (key, list) => { try { localStorage.setItem(key, JSON.stringify(list)); } catch (e) {} };

// Same rule NavLink uses, so a group knows it holds the current page even while folded shut.
const matches = (item, path) => (item.end ? path === item.to : path === item.to || path.startsWith(item.to + "/"));

// The most specific item wins: on /app/invoices/new both "Sale Invoices" and "New Sale Invoice"
// match, and only the longer one is the page you are on.
function findActive(groups, path) {
  let best = null;
  groups.forEach((g, gi) => g.items.forEach((it) => {
    if (matches(it, path) && (!best || it.to.length > best.item.to.length)) best = { item: it, gi };
  }));
  return best;
}

function Highlight({ text, q }) {
  if (!q) return text;
  const i = text.toLowerCase().indexOf(q.toLowerCase());
  if (i < 0) return text;
  return (
    <>
      {text.slice(0, i)}
      <mark className="rail-mark">{text.slice(i, i + q.length)}</mark>
      {text.slice(i + q.length)}
    </>
  );
}

const badgeText = (n) => (n > 99 ? "99+" : String(n));

const NavItem = forwardRef(function NavItem({ item, rail, q, pinned, onTogglePin, onNavigate, selected, activeTo, group, badge }, ref) {
  const isActive = activeTo === item.to;
  const n = badge?.count || 0;
  const link = (
    <NavLink
      ref={ref}
      to={item.to}
      end={item.end}
      onClick={onNavigate}
      data-testid={item.testid}
      // Our own active flag rather than NavLink's: NavLink would light up both "Sale Invoices"
      // and "New Sale Invoice" on /app/invoices/new.
      className={() =>
        `rail-item relative flex items-center gap-2.5 py-2 text-sm rounded-sm transition-colors duration-150 ${isActive ? "is-active" : ""} ${selected ? "is-selected" : ""} ${rail ? "justify-center px-0" : "pl-3 pr-8"}`
      }
    >
      {isActive && !rail && <span className="rail-active-bar" aria-hidden="true" />}
      <item.icon className={`${rail ? "h-5 w-5" : "h-[18px] w-[18px]"} shrink-0 transition-transform duration-150 group-hover/item:scale-110`} strokeWidth={2.1} />
      {!rail && <span className="truncate flex-1"><Highlight text={item.label} q={q} /></span>}
      {n > 0 && (
        <span className={`rail-badge is-fresh ${rail ? "rail-badge-dot" : ""}`} title={badge.title} aria-label={badge.title} data-testid={`badge-${item.testid}`}>
          {badgeText(n)}
        </span>
      )}
    </NavLink>
  );
  if (!rail) {
    // The pin sits beside the link, not inside it, so it is its own button for keyboards and
    // screen readers and never triggers the navigation.
    return (
      <div className="group/item relative">
        {link}
        {onTogglePin && (
          <button
            type="button"
            onClick={() => onTogglePin(item.to)}
            title={pinned ? "Unpin" : "Pin to top"}
            aria-label={pinned ? `Unpin ${item.label}` : `Pin ${item.label} to top`}
            aria-pressed={pinned}
            data-testid={`pin-${item.testid}`}
            className={`rail-pin absolute right-1 top-1/2 -translate-y-1/2 h-6 w-6 flex items-center justify-center rounded-sm ${pinned ? "is-pinned" : ""} ${isActive ? "on-active" : ""}`}
          >
            <Star className="h-3.5 w-3.5" fill={pinned ? "currentColor" : "none"} />
          </button>
        )}
      </div>
    );
  }
  // Icon-only mode: a real tooltip to the right instead of the browser's slow title popup, with
  // the group name so two look-alike icons (there are several cogs) can be told apart.
  return (
    <Tooltip>
      <TooltipTrigger asChild>{link}</TooltipTrigger>
      <TooltipContent side="right" sideOffset={10} className="rail-tip">
        <div className="font-medium">{item.label}</div>
        {n > 0 && <div className="text-xs mt-0.5">{badge.title}</div>}
        {group && <div className="rail-tip-sub">{group}</div>}
      </TooltipContent>
    </Tooltip>
  );
});

export default function SidebarNav({ groups, rail, onNavigate, onExpand, filterRef, badges = {} }) {
  const { pathname } = useLocation();
  const nav = useNavigate();
  const [closed, setClosed] = useState(() => readList(LS_CLOSED));
  const [pins, setPins] = useState(() => readList(LS_PINS));
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const activeRef = useRef(null);
  const selRef = useRef(null);

  useEffect(() => writeList(LS_CLOSED, closed), [closed]);
  useEffect(() => writeList(LS_PINS, pins), [pins]);

  const active = useMemo(() => findActive(groups, pathname), [groups, pathname]);
  const activeTo = active?.item.to;
  const activeHead = active ? groups[active.gi].head : null;

  // Arriving on a page inside a folded group (from search, a link, the back button) unfolds
  // that group, so the highlight is never hidden.
  useEffect(() => {
    if (activeHead && closed.includes(activeHead)) setClosed((c) => c.filter((h) => h !== activeHead));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTo]);

  // Keep the current page in view. With 60-odd entries, Expenses or Webhooks otherwise sit below
  // the fold after a reload.
  useEffect(() => {
    const t = setTimeout(() => activeRef.current?.scrollIntoView({ block: "nearest" }), 60);
    return () => clearTimeout(t);
  }, [activeTo, rail]);

  const toggleGroup = (head) => setClosed((c) => (c.includes(head) ? c.filter((h) => h !== head) : [...c, head]));
  const togglePin = (to) => setPins((p) => (p.includes(to) ? p.filter((x) => x !== to) : [...p, to]));

  const heads = groups.map((g) => g.head).filter(Boolean);
  const allClosed = heads.length > 0 && heads.every((h) => closed.includes(h));
  const toggleAll = () => setClosed(allClosed ? [] : heads);

  // Pins are looked up in the groups the user can see, so a pin left over from a wider role (or
  // another person on this browser) simply does not show.
  const itemByTo = useMemo(() => {
    const m = new Map();
    groups.forEach((g) => g.items.forEach((it) => m.set(it.to, { ...it, group: g.head })));
    return m;
  }, [groups]);
  const pinnedItems = pins.map((to) => itemByTo.get(to)).filter(Boolean);

  // --- Filter ------------------------------------------------------------------------------
  const query = q.trim();
  const filtered = useMemo(() => {
    if (!query) return null;
    const s = query.toLowerCase();
    return groups
      .map((g) => ({
        ...g,
        items: g.items.filter((it) => it.label.toLowerCase().includes(s) || (g.head || "").toLowerCase().includes(s)),
      }))
      .filter((g) => g.items.length);
  }, [groups, query]);
  const flat = filtered ? filtered.flatMap((g) => g.items) : [];
  useEffect(() => setSel(0), [query]);
  useEffect(() => { selRef.current?.scrollIntoView({ block: "nearest" }); }, [sel]);

  const onFilterKey = (e) => {
    if (e.key === "Escape") { e.preventDefault(); if (q) setQ(""); else e.currentTarget.blur(); return; }
    if (!flat.length) return;
    if (e.key === "ArrowDown") { e.preventDefault(); setSel((i) => (i + 1) % flat.length); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setSel((i) => (i - 1 + flat.length) % flat.length); }
    else if (e.key === "Enter") {
      e.preventDefault();
      const it = flat[Math.min(sel, flat.length - 1)];
      setQ("");
      onNavigate && onNavigate();
      nav(it.to);
    }
  };

  const shown = filtered || groups;
  let flatIndex = -1;

  const itemProps = (it, groupHead) => {
    const isSel = !!filtered && (flatIndex += 1) === sel;
    return {
      item: it,
      rail,
      q: query,
      group: groupHead,
      pinned: pins.includes(it.to),
      onTogglePin: togglePin,
      onNavigate: () => { setQ(""); onNavigate && onNavigate(); },
      activeTo,
      badge: badges[it.to],
      selected: isSel,
      ref: isSel ? selRef : it.to === activeTo ? activeRef : undefined,
    };
  };

  return (
    <TooltipProvider delayDuration={80} skipDelayDuration={200}>
      {/* Find a page */}
      <div className={`rail-edge border-b ${rail ? "p-2" : "px-3 py-2.5"}`}>
        {rail ? (
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                type="button"
                onClick={() => { onExpand && onExpand(); setTimeout(() => filterRef?.current?.focus(), 180); }}
                className="rail-item w-full flex justify-center py-2 rounded-sm"
                aria-label="Find a page"
                data-testid="nav-filter-open"
              >
                <Search className="h-5 w-5" />
              </button>
            </TooltipTrigger>
            <TooltipContent side="right" sideOffset={10} className="rail-tip">
              <div className="font-medium">Find a page</div>
              <div className="rail-tip-sub">Press / anywhere</div>
            </TooltipContent>
          </Tooltip>
        ) : (
          <div className="flex items-center gap-1.5">
            <div className="relative flex-1 min-w-0">
              <Search className="rail-filter-icon h-4 w-4 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                ref={filterRef}
                value={q}
                onChange={(e) => setQ(e.target.value)}
                onKeyDown={onFilterKey}
                placeholder="Find a page…"
                aria-label="Find a page in the menu"
                data-testid="nav-filter"
                className="rail-filter w-full h-8 pl-8 pr-7 rounded-sm text-sm focus:outline-none"
              />
              {q ? (
                <button type="button" onClick={() => { setQ(""); filterRef?.current?.focus(); }} aria-label="Clear" className="rail-filter-icon absolute right-1.5 top-1/2 -translate-y-1/2 h-5 w-5 flex items-center justify-center rounded-sm hover:opacity-100">
                  <X className="h-3.5 w-3.5" />
                </button>
              ) : (
                <kbd className="rail-kbd absolute right-2 top-1/2 -translate-y-1/2">/</kbd>
              )}
            </div>
            {heads.length > 1 && (
              <button
                type="button"
                onClick={toggleAll}
                title={allClosed ? "Open all sections" : "Fold all sections"}
                aria-label={allClosed ? "Open all sections" : "Fold all sections"}
                data-testid="nav-toggle-all"
                className="rail-item h-8 w-8 shrink-0 flex items-center justify-center rounded-sm"
              >
                {allClosed ? <ChevronsUpDown className="h-4 w-4" /> : <ChevronsDownUp className="h-4 w-4" />}
              </button>
            )}
          </div>
        )}
      </div>

      <nav className={`flex-1 min-h-0 overflow-y-auto overflow-x-hidden rail-scroll ${rail ? "p-2" : "p-3"}`} aria-label="Main menu">
        {filtered && filtered.length === 0 && (
          <div className="rail-head px-3 py-6 text-center text-xs">
            No page called “{query}”.
            <div className="mt-1 opacity-80">The search bar at the top looks inside records.</div>
          </div>
        )}

        {/* Pinned pages */}
        {!filtered && pinnedItems.length > 0 && (
          <div className="mb-4" data-testid="nav-group-pinned">
            {rail ? <div className="rail-divider mx-2 mb-1" /> : (
              <div className="rail-head flex items-center gap-1.5 px-3 pb-1 text-[10px] font-semibold uppercase tracking-wider">
                <Star className="h-3 w-3" fill="currentColor" /> Pinned
              </div>
            )}
            <div className="space-y-0.5">
              {pinnedItems.map((it) => <NavItem key={it.to} {...itemProps(it, it.group)} />)}
            </div>
          </div>
        )}

        {shown.map((group, gi) => {
          const head = group.head;
          // While filtering every matching group is open; in icon mode headings cannot be
          // clicked, so groups never hide their icons there.
          const isOpen = !head || !!filtered || rail || !closed.includes(head);
          const holdsActive = !!head && activeHead === head;
          const newInGroup = group.items.reduce((sum, it) => sum + (badges[it.to]?.count || 0), 0);
          return (
            <div key={head || `group-${gi}`} className={gi > 0 ? "mt-3" : ""} data-testid={head ? `nav-group-${head.toLowerCase()}` : undefined}>
              {head && (
                rail
                  // In rail mode a heading would just be clipped text, so it becomes a divider.
                  ? <div className="rail-divider mx-2 mb-1" />
                  : (
                    <button
                      type="button"
                      onClick={() => !filtered && toggleGroup(head)}
                      aria-expanded={isOpen}
                      data-testid={`nav-head-${head.toLowerCase()}`}
                      className={`rail-head-btn w-full flex items-center gap-1.5 px-3 py-1 rounded-sm text-[10px] font-semibold uppercase tracking-wider ${holdsActive ? "holds-active" : ""}`}
                    >
                      <span className="truncate">{head}</span>
                      {holdsActive && !isOpen && <span className="rail-dot" aria-label="current page is in here" />}
                      <span className="ml-auto flex items-center gap-1">
                        {!isOpen && (newInGroup > 0
                          ? <span className="rail-badge" title={`${newInGroup} new in ${head}`}>{badgeText(newInGroup)}</span>
                          : <span className="rail-count">{group.items.length}</span>)}
                        {!filtered && <ChevronDown className={`h-3.5 w-3.5 transition-transform duration-200 ${isOpen ? "" : "-rotate-90"}`} />}
                      </span>
                    </button>
                  )
              )}
              {/* grid-rows 0fr → 1fr animates to the content's real height, no measuring. */}
              <div className={`rail-fold grid transition-[grid-template-rows] duration-200 ease-out ${isOpen ? "grid-rows-[1fr]" : "grid-rows-[0fr]"}`} data-open={isOpen ? "true" : "false"}>
                <div className="overflow-hidden">
                  <div className="space-y-0.5 pt-0.5">
                    {group.items.map((it) => <NavItem key={it.to} {...itemProps(it, head)} />)}
                  </div>
                </div>
              </div>
            </div>
          );
        })}
      </nav>
    </TooltipProvider>
  );
}
