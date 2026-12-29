import { useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "@/lib/auth";
import { inr } from "@/lib/mobileData";
import { waPhone } from "@/lib/whatsapp";
import { canSeeMoney, MASKED_AMOUNT } from "@/lib/roleAccess";
import {
  FilePlus2, FileBarChart2, SlidersHorizontal, ChevronRight,
  Network, FileText, Settings2, UserPlus, Phone, MessageCircle, ExternalLink, AlertTriangle, ArrowDownUp,
} from "lucide-react";
import { useMobileData } from "./MobileDataContext";
import { Chips, SearchBox, SkeletonList, PullToRefresh, Sheet, Field, haptic, fmtDate, useShowMore } from "./mobileKit";

const QUICK_LINKS_TXN = [
  { label: "Add Txn", icon: FilePlus2, to: "/app/invoices/new" },
  { label: "Sale Report", icon: FileBarChart2, to: "/app/invoices" },
  { label: "Txn Settings", icon: SlidersHorizontal, to: "/app/settings" },
];
const QUICK_LINKS_PARTY = [
  { label: "Companies", icon: Network, to: "/app/customers" },
  { label: "Statement", icon: FileText, to: "/app/statements" },
  { label: "Settings", icon: Settings2, to: "/app/settings" },
];

// Where "Open in ERP" goes for each kind of transaction. Only sales have a page of their own.
const OPEN_IN_ERP = {
  "Sale": (t) => `/app/invoices/${t.id}/edit`,
  "Purchase": () => "/app/purchase-bills",
  "Payment In": () => "/app/payments-in",
  "Payment Out": () => "/app/payments-out",
};

const TXN_FILTERS = {
  all: () => true,
  sale: (t) => t.kind === "Sale",
  purchase: (t) => t.kind === "Purchase",
  payment: (t) => t.kind === "Payment In" || t.kind === "Payment Out",
  unpaid: (t) => t.balance > 0.01,
  overdue: (t) => t.overdueDays > 0,
};
const PARTY_FILTERS = {
  all: () => true,
  get: (p) => p.balance > 0.01,
  give: (p) => p.balance < -0.01,
  customer: (p) => p.type === "customer",
  supplier: (p) => p.type === "supplier",
  both: (p) => p.both,
};

export default function MobileHome() {
  const nav = useNavigate();
  const location = useLocation();
  const { user } = useAuth();
  const showMoney = canSeeMoney(user);
  const money = (n) => (showMoney ? inr(n) : MASKED_AMOUNT);
  const { data, loading, refreshing, refresh } = useMobileData();

  const [tab, setTab] = useState("txn"); // txn | party
  const [q, setQ] = useState("");
  const [txnFilter, setTxnFilter] = useState("all");
  const [partyFilter, setPartyFilter] = useState("all");
  const [partySort, setPartySort] = useState("balance"); // balance | name
  const [openTxn, setOpenTxn] = useState(null);
  const [openParty, setOpenParty] = useState(null);
  const [compactFab, setCompactFab] = useState(false);

  // Arriving from the bell: open a transaction, or show a filtered list.
  useEffect(() => {
    const st = location.state;
    if (!st) return;
    if (st.openTxn && !data) return; // wait for the data, then open it
    if (st.filter) { setTab("txn"); setTxnFilter(st.filter); }
    if (st.openTxn) {
      const t = data.transactions.find((x) => x.kind === st.openTxn.kind && x.id === st.openTxn.id);
      if (t) setOpenTxn(t);
    }
    nav(location.pathname, { replace: true, state: null });
  }, [location.key, data]); // eslint-disable-line react-hooks/exhaustive-deps

  // The big "Add New Sale" button shrinks to an icon once you start scrolling the list.
  useEffect(() => {
    const onScroll = () => setCompactFab(window.scrollY > 140);
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  const allTxns = useMemo(() => data?.transactions || [], [data]);
  const searchedTxns = useMemo(() => {
    if (!q.trim()) return allTxns;
    const s = q.toLowerCase();
    return allTxns.filter((t) => (t.party || "").toLowerCase().includes(s) || (t.code || "").toLowerCase().includes(s));
  }, [allTxns, q]);
  const txnCounts = useMemo(() => {
    const c = {};
    for (const k of Object.keys(TXN_FILTERS)) c[k] = searchedTxns.filter(TXN_FILTERS[k]).length;
    return c;
  }, [searchedTxns]);
  const transactions = useMemo(() => searchedTxns.filter(TXN_FILTERS[txnFilter]), [searchedTxns, txnFilter]);

  const allParties = useMemo(() => data?.parties || [], [data]);
  const searchedParties = useMemo(() => {
    if (!q.trim()) return allParties;
    const s = q.toLowerCase();
    return allParties.filter((p) => (p.name || "").toLowerCase().includes(s) || (p.phone || "").includes(s));
  }, [allParties, q]);
  const partyCounts = useMemo(() => {
    const c = {};
    for (const k of Object.keys(PARTY_FILTERS)) c[k] = searchedParties.filter(PARTY_FILTERS[k]).length;
    return c;
  }, [searchedParties]);
  const parties = useMemo(() => {
    const list = searchedParties.filter(PARTY_FILTERS[partyFilter]);
    return partySort === "name"
      ? [...list].sort((a, b) => String(a.name || "").localeCompare(String(b.name || "")))
      : [...list].sort((a, b) => Math.abs(b.balance) - Math.abs(a.balance));
  }, [searchedParties, partyFilter, partySort]);

  const [txnShown, moreTxns] = useShowMore(30, `${q}|${txnFilter}`);
  const [partyShown, moreParties] = useShowMore(40, `${q}|${partyFilter}|${partySort}`);

  const links = tab === "txn" ? QUICK_LINKS_TXN : QUICK_LINKS_PARTY;
  const partyById = useMemo(() => {
    const m = new Map();
    for (const p of allParties) m.set(`${p.type}:${p.id}`, p);
    return m;
  }, [allParties]);
  const partyOf = (t) => partyById.get(`${t.partyType}:${t.partyId}`) || null;

  const switchTab = (t) => { haptic(); setTab(t); };

  return (
    <PullToRefresh onRefresh={refresh} refreshing={refreshing && !loading}>
      <div className="px-3 pt-3">
        {/* Tab toggle with a sliding highlight */}
        <div className="relative grid grid-cols-2 mb-3 bg-neutral-200/70 p-1 rounded-lg">
          <span
            className="absolute top-1 bottom-1 left-1 w-[calc(50%-4px)] rounded-md bg-red-600 shadow-sm transition-transform duration-200 ease-out"
            style={{ transform: tab === "party" ? "translateX(100%)" : "translateX(0)" }}
          />
          <button onClick={() => switchTab("txn")} className={`relative z-10 py-2 text-sm font-semibold transition-colors ${tab === "txn" ? "text-white" : "text-neutral-600"}`}>
            Transactions
          </button>
          <button onClick={() => switchTab("party")} className={`relative z-10 py-2 text-sm font-semibold transition-colors ${tab === "party" ? "text-white" : "text-neutral-600"}`}>
            Companies
          </button>
        </div>

        {/* You'll Get / You'll Give at a glance on the Parties tab; tapping one filters the list */}
        {tab === "party" && data && (
          <div className="grid grid-cols-2 gap-2 mb-3">
            <button
              onClick={() => { haptic(); setPartyFilter(partyFilter === "get" ? "all" : "get"); }}
              className={`rounded-lg p-3 text-left border transition-colors ${partyFilter === "get" ? "bg-emerald-50 border-emerald-300" : "bg-white border-neutral-200"}`}
            >
              <div className="text-[10px] text-neutral-500 uppercase tracking-wide">You'll Get</div>
              <div className="font-bold text-emerald-600 tabular-nums mt-0.5">{money(data.receivableTotal)}</div>
            </button>
            <button
              onClick={() => { haptic(); setPartyFilter(partyFilter === "give" ? "all" : "give"); }}
              className={`rounded-lg p-3 text-left border transition-colors ${partyFilter === "give" ? "bg-red-50 border-red-300" : "bg-white border-neutral-200"}`}
            >
              <div className="text-[10px] text-neutral-500 uppercase tracking-wide">You'll Give</div>
              <div className="font-bold text-red-600 tabular-nums mt-0.5">{money(data.payableTotal)}</div>
            </button>
          </div>
        )}

        {/* Quick links */}
        <div className="bg-white rounded-lg p-3 mb-3 border border-neutral-200">
          <div className="grid grid-cols-4 gap-2">
            {links.map((l) => (
              <button key={l.label} onClick={() => { haptic(); nav(l.to); }} className="flex flex-col items-center gap-1.5 active:scale-95 transition-transform">
                <div className="h-11 w-11 rounded-lg bg-[#171717] text-white flex items-center justify-center"><l.icon className="h-5 w-5" /></div>
                <span className="text-[10px] text-neutral-600 text-center leading-tight">{l.label}</span>
              </button>
            ))}
            <button onClick={() => { haptic(); nav(tab === "txn" ? "/app/invoices" : "/app/customers"); }} className="flex flex-col items-center gap-1.5 active:scale-95 transition-transform">
              <div className="h-11 w-11 rounded-lg bg-neutral-100 text-neutral-600 flex items-center justify-center"><ChevronRight className="h-5 w-5" /></div>
              <span className="text-[10px] text-neutral-600 text-center leading-tight">Show All</span>
            </button>
          </div>
        </div>

        <SearchBox value={q} onChange={setQ} placeholder={tab === "txn" ? "Search company or bill number" : "Search name or phone"} />

        {tab === "txn" ? (
          <Chips
            value={txnFilter}
            onChange={setTxnFilter}
            options={[
              { key: "all", label: "All", count: txnCounts.all },
              { key: "unpaid", label: "Unpaid", count: txnCounts.unpaid },
              { key: "overdue", label: "Overdue", count: txnCounts.overdue },
              { key: "sale", label: "Sales", count: txnCounts.sale },
              { key: "purchase", label: "Purchases", count: txnCounts.purchase },
              { key: "payment", label: "Payments", count: txnCounts.payment },
            ]}
          />
        ) : (
          <div className="flex items-start gap-2">
            <div className="flex-1 min-w-0">
              <Chips
                bleed={false}
                value={partyFilter}
                onChange={setPartyFilter}
                options={[
                  { key: "all", label: "All", count: partyCounts.all },
                  { key: "get", label: "You'll Get", count: partyCounts.get },
                  { key: "give", label: "You'll Give", count: partyCounts.give },
                  { key: "customer", label: "Customers", count: partyCounts.customer },
                  { key: "supplier", label: "Suppliers", count: partyCounts.supplier },
                  { key: "both", label: "Both", count: partyCounts.both },
                ]}
              />
            </div>
            <button
              onClick={() => { haptic(); setPartySort(partySort === "balance" ? "name" : "balance"); }}
              className="flex-shrink-0 flex items-center gap-1 rounded-full px-2.5 py-1.5 text-xs font-semibold bg-white border border-neutral-200 text-neutral-600 active:bg-neutral-100"
              aria-label="Change sort order"
            >
              <ArrowDownUp className="h-3.5 w-3.5" /> {partySort === "balance" ? "Balance" : "A–Z"}
            </button>
          </div>
        )}

        {loading && !data && <SkeletonList rows={6} tall={tab === "txn"} />}
        {!loading && !data && <Empty text="Couldn't reach the ERP. Pull down to try again." />}

        {data && tab === "txn" && (
          <div className="space-y-2.5">
            {transactions.length === 0 && <Empty text={q || txnFilter !== "all" ? "Nothing matches. Try another filter." : "No transactions yet."} />}
            {transactions.slice(0, txnShown).map((t) => (
              <TxnCard key={`${t.kind}-${t.id}`} t={t} money={money} onClick={() => { haptic(); setOpenTxn(t); }} />
            ))}
            {transactions.length > txnShown && <ShowMore onClick={moreTxns} left={transactions.length - txnShown} />}
          </div>
        )}

        {data && tab === "party" && (
          <>
            {parties.length === 0 ? (
              <Empty text={q || partyFilter !== "all" ? "Nothing matches. Try another filter." : "No companies yet."} />
            ) : (
              <div className="bg-white rounded-lg border border-neutral-200 divide-y divide-neutral-100 shadow-sm overflow-hidden">
                {parties.slice(0, partyShown).map((p) => (
                  <button
                    key={`${p.type}-${p.id}`}
                    onClick={() => { haptic(); setOpenParty(p); }}
                    className="w-full flex items-center justify-between gap-3 px-3.5 py-3 text-left active:bg-neutral-50"
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      <Initials name={p.name} type={p.type} />
                      <div className="min-w-0">
                        <div className="font-semibold text-neutral-900 text-sm truncate">{p.name}</div>
                        <div className="text-[11px] text-neutral-400">{[p.phone, (p.both || !p.phone) && (p.type === "supplier" ? "Supplier" : "Customer")].filter(Boolean).join(" · ")}</div>
                      </div>
                    </div>
                    <div className="text-right flex-shrink-0">
                      <div className={`font-semibold text-sm tabular-nums ${p.balance > 0.01 ? "text-emerald-600" : p.balance < -0.01 ? "text-red-600" : "text-neutral-400"}`}>
                        {money(p.balance)}
                      </div>
                      <div className="text-[10px] text-neutral-400">{p.balance > 0.01 ? "You'll Get" : p.balance < -0.01 ? "You'll Give" : "Settled"}</div>
                    </div>
                  </button>
                ))}
              </div>
            )}
            {parties.length > partyShown && <div className="mt-2.5"><ShowMore onClick={moreParties} left={parties.length - partyShown} /></div>}
          </>
        )}

        {/* FAB */}
        <button
          onClick={() => { haptic(); nav(tab === "txn" ? "/app/invoices/new" : "/app/customers"); }}
          aria-label={tab === "txn" ? "Add New Sale" : "Add Company"}
          className={`fixed bottom-20 right-4 z-20 bg-red-600 text-white rounded-full shadow-lg flex items-center gap-2 active:bg-red-700 active:scale-95 transition-all duration-200 text-sm font-semibold ${compactFab ? "p-3.5" : "pl-4 pr-5 py-3"}`}
        >
          {tab === "txn" ? <FilePlus2 className="h-5 w-5" /> : <UserPlus className="h-5 w-5" />}
          {!compactFab && (tab === "txn" ? "Add New Sale" : "Add Company")}
        </button>
      </div>

      <TxnSheet
        t={openTxn}
        party={openTxn ? partyOf(openTxn) : null}
        money={money}
        onClose={() => setOpenTxn(null)}
        onOpenParty={(p) => { setOpenTxn(null); setTimeout(() => setOpenParty(p), 250); }}
      />
      <PartySheet
        p={openParty}
        txns={openParty ? allTxns.filter((t) => t.partyType === openParty.type && t.partyId === openParty.id) : []}
        money={money}
        onClose={() => setOpenParty(null)}
        onOpenTxn={(t) => { setOpenParty(null); setTimeout(() => setOpenTxn(t), 250); }}
      />
    </PullToRefresh>
  );
}

function TxnCard({ t, money, onClick }) {
  return (
    <button onClick={onClick} className="w-full text-left bg-white rounded-lg p-3.5 border border-neutral-200 shadow-sm active:bg-neutral-50 active:scale-[0.99] transition-transform">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="font-semibold text-neutral-900 text-sm truncate">{t.party || "—"}</div>
          <div className="flex items-center gap-1.5 mt-1 flex-wrap">
            <KindBadge t={t} />
            {t.overdueDays > 0 && (
              <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-red-50 text-red-700">{t.overdueDays}d LATE</span>
            )}
          </div>
        </div>
        <div className="text-right flex-shrink-0">
          {t.code && <div className="text-[11px] text-neutral-400">#{t.code}</div>}
          <div className="text-[11px] text-neutral-400">{fmtDate(t.date)}</div>
        </div>
      </div>
      <div className="flex items-center justify-between mt-2.5 pt-2.5 border-t border-neutral-100">
        <div><div className="text-[10px] text-neutral-400 uppercase">Total</div><div className="font-semibold text-sm tabular-nums">{money(t.total)}</div></div>
        {t.balance > 0.01 && <div className="text-right"><div className="text-[10px] text-neutral-400 uppercase">Balance</div><div className="font-semibold text-sm text-red-600 tabular-nums">{money(t.balance)}</div></div>}
      </div>
    </button>
  );
}

function KindBadge({ t }) {
  const cls = t.color === "emerald" ? "bg-emerald-50 text-emerald-700" : t.color === "amber" ? "bg-amber-50 text-amber-700" : "bg-neutral-100 text-neutral-600";
  return <span className={`inline-block text-[10px] font-bold px-2 py-0.5 rounded ${cls}`}>{t.kind.toUpperCase()} · {t.statusLabel}</span>;
}

function TxnSheet({ t, party, money, onClose, onOpenParty }) {
  const nav = useNavigate();
  const open = !!t;
  return (
    <Sheet
      open={open}
      onOpenChange={(o) => !o && onClose()}
      title={t?.party || "Transaction"}
      subtitle={t ? `${t.kind}${t.code ? ` · #${t.code}` : ""}` : undefined}
      footer={t && (
        <div className="grid grid-cols-2 gap-2">
          <button
            onClick={() => { onClose(); nav(OPEN_IN_ERP[t.kind](t)); }}
            className="flex items-center justify-center gap-1.5 rounded-lg bg-[#171717] text-white py-2.5 text-sm font-semibold active:opacity-80"
          >
            <ExternalLink className="h-4 w-4" /> Open in ERP
          </button>
          <button
            disabled={!party}
            onClick={() => party && onOpenParty(party)}
            className="flex items-center justify-center gap-1.5 rounded-lg bg-white border border-neutral-300 text-neutral-800 py-2.5 text-sm font-semibold active:bg-neutral-100 disabled:opacity-40"
          >
            View party
          </button>
        </div>
      )}
    >
      {t && (
        <div className="space-y-3">
          <div className="flex items-center gap-1.5"><KindBadge t={t} /></div>
          {t.overdueDays > 0 && (
            <div className="flex items-start gap-2 rounded-lg bg-red-50 border border-red-200 p-3 text-xs text-red-800">
              <AlertTriangle className="h-4 w-4 flex-shrink-0 mt-px" />
              <span>{t.kind === "Sale" ? "Payment" : "This bill"} was due on {fmtDate(t.dueDate)}, {t.overdueDays} day{t.overdueDays === 1 ? "" : "s"} ago.</span>
            </div>
          )}
          <div className="bg-white rounded-xl border border-neutral-200 p-3.5 grid grid-cols-2 gap-y-3 gap-x-4">
            <Field label="Total">{money(t.total)}</Field>
            <Field label="Balance" tone={t.balance > 0.01 ? "red" : "green"}>{t.balance > 0.01 ? money(t.balance) : "Nothing due"}</Field>
            <Field label="Date">{fmtDate(t.date)}</Field>
            <Field label="Due date">{t.dueDate ? fmtDate(t.dueDate) : "—"}</Field>
            {t.mode && <Field label="Mode">{t.mode}</Field>}
          </div>
          {party?.phone && <ContactRow phone={party.phone} />}
        </div>
      )}
    </Sheet>
  );
}

function PartySheet({ p, txns, money, onClose, onOpenTxn }) {
  const nav = useNavigate();
  const open = !!p;
  const [shown, more] = useShowMore(15, p?.id);
  const unpaid = txns.filter((t) => t.balance > 0.01).length;
  return (
    <Sheet
      open={open}
      onOpenChange={(o) => !o && onClose()}
      title={p?.name || "Company"}
      subtitle={p ? `${p.type === "supplier" ? "Supplier" : "Customer"}${p.phone ? ` · ${p.phone}` : ""}` : undefined}
      footer={p && (
        <div className="grid grid-cols-2 gap-2">
          <button
            onClick={() => { onClose(); nav(`/app/statements?party=${encodeURIComponent(p.id)}&show=${p.type}`); }}
            className="flex items-center justify-center gap-1.5 rounded-lg bg-[#171717] text-white py-2.5 text-sm font-semibold active:opacity-80"
          >
            <FileText className="h-4 w-4" /> Statement
          </button>
          <button
            onClick={() => { onClose(); nav(p.type === "supplier" ? "/app/purchase-bills/new" : "/app/invoices/new"); }}
            className="flex items-center justify-center gap-1.5 rounded-lg bg-red-600 text-white py-2.5 text-sm font-semibold active:bg-red-700"
          >
            <FilePlus2 className="h-4 w-4" /> {p.type === "supplier" ? "New Bill" : "New Sale"}
          </button>
        </div>
      )}
    >
      {p && (
        <div className="space-y-3">
          <div className="bg-white rounded-xl border border-neutral-200 p-3.5 grid grid-cols-2 gap-4">
            <Field label={p.balance > 0.01 ? "You'll Get" : p.balance < -0.01 ? "You'll Give" : "Balance"} tone={p.balance > 0.01 ? "green" : p.balance < -0.01 ? "red" : undefined}>
              {Math.abs(p.balance) > 0.01 ? money(p.balance) : "Settled"}
            </Field>
            <Field label="Unpaid bills">{unpaid}</Field>
          </div>
          {p.phone && <ContactRow phone={p.phone} />}
          <div>
            <div className="text-xs font-semibold text-neutral-500 mb-1.5">Transactions ({txns.length})</div>
            {txns.length === 0 ? (
              <div className="text-xs text-neutral-400 py-4 text-center bg-white rounded-xl border border-neutral-200">No transactions with this company yet.</div>
            ) : (
              <div className="bg-white rounded-xl border border-neutral-200 divide-y divide-neutral-100 overflow-hidden">
                {txns.slice(0, shown).map((t) => (
                  <button key={`${t.kind}-${t.id}`} onClick={() => { haptic(); onOpenTxn(t); }} className="w-full flex items-center justify-between gap-3 px-3.5 py-2.5 text-left active:bg-neutral-50">
                    <div className="min-w-0">
                      <div className="text-sm font-medium text-neutral-900">{t.kind}{t.code ? ` · #${t.code}` : ""}</div>
                      <div className="text-[11px] text-neutral-500">{fmtDate(t.date)}{t.overdueDays > 0 ? ` · ${t.overdueDays}d late` : ""}</div>
                    </div>
                    <div className="text-right flex-shrink-0">
                      <div className="text-sm font-semibold tabular-nums">{money(t.total)}</div>
                      {t.balance > 0.01 && <div className="text-[11px] text-red-600 tabular-nums">{money(t.balance)} due</div>}
                    </div>
                  </button>
                ))}
                {txns.length > shown && (
                  <button onClick={more} className="w-full px-3.5 py-2.5 text-xs font-semibold text-red-600 text-left active:bg-neutral-50">
                    Show {Math.min(15, txns.length - shown)} more
                  </button>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </Sheet>
  );
}

/** Call and WhatsApp buttons. WhatsApp only opens the chat; nothing is typed or sent. */
function ContactRow({ phone }) {
  const wa = waPhone(phone);
  const tel = String(phone).replace(/[^\d+]/g, "");
  return (
    <div className="grid grid-cols-2 gap-2">
      <a href={`tel:${tel}`} onClick={() => haptic()} className="flex items-center justify-center gap-1.5 rounded-lg bg-white border border-neutral-200 py-2.5 text-sm font-semibold text-neutral-800 active:bg-neutral-100">
        <Phone className="h-4 w-4 text-neutral-500" /> Call
      </a>
      {wa ? (
        <a href={`https://wa.me/${wa}`} target="_blank" rel="noopener noreferrer" onClick={() => haptic()} className="flex items-center justify-center gap-1.5 rounded-lg bg-white border border-neutral-200 py-2.5 text-sm font-semibold text-neutral-800 active:bg-neutral-100">
          <MessageCircle className="h-4 w-4 text-emerald-600" /> WhatsApp
        </a>
      ) : <span />}
    </div>
  );
}

function Initials({ name, type }) {
  const parts = String(name || "?").trim().split(/\s+/);
  const ini = ((parts[0]?.[0] || "") + (parts[1]?.[0] || "")).toUpperCase() || "?";
  return (
    <div className={`h-9 w-9 rounded-full flex items-center justify-center text-[12px] font-bold flex-shrink-0 ${type === "supplier" ? "bg-neutral-800 text-white" : "bg-red-50 text-red-700"}`}>
      {ini}
    </div>
  );
}

function Empty({ text }) {
  return <div className="text-center text-sm text-neutral-400 py-10">{text}</div>;
}

function ShowMore({ onClick, left }) {
  return (
    <button onClick={() => { haptic(); onClick(); }} className="w-full py-2.5 rounded-lg bg-white border border-neutral-200 text-sm font-semibold text-neutral-700 active:bg-neutral-100">
      Show more ({left} left)
    </button>
  );
}
