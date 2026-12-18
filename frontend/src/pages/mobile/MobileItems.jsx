import { useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { inr } from "@/lib/mobileData";
import { Store, PackageSearch, Settings2, ChevronRight, PackagePlus, Share2, ExternalLink, ArrowDownUp, MapPin } from "lucide-react";
import { useMobileData } from "./MobileDataContext";
import { Chips, SearchBox, SkeletonList, PullToRefresh, Sheet, Field, haptic, useShowMore } from "./mobileKit";

const QUICK_LINKS = [
  { label: "Online Store", icon: Store, to: "/app/inventory" },
  { label: "Stock Summary", icon: PackageSearch, to: "/app/inventory" },
  { label: "Item Settings", icon: Settings2, to: "/app/settings" },
];

const qty = (it) => Number(it.qty_on_hand || 0);
const isLow = (it) => Number(it.reorder_level || 0) > 0 && qty(it) <= Number(it.reorder_level || 0);
const FILTERS = {
  all: () => true,
  low: isLow,
  out: (it) => qty(it) <= 0,
  instock: (it) => qty(it) > 0,
};
const CATEGORY_LABEL = { raw: "Raw material", wip: "Work in progress", finished: "Finished goods", tool: "Tool", consumable: "Consumable" };

export default function MobileItems() {
  const nav = useNavigate();
  const location = useLocation();
  const { data, loading, refreshing, refresh } = useMobileData();
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState("all");
  const [sort, setSort] = useState("name"); // name | stock
  const [open, setOpen] = useState(null);

  // Arriving from the bell or the dashboard with "low stock".
  useEffect(() => {
    if (location.state?.filter) {
      setFilter(location.state.filter);
      nav(location.pathname, { replace: true, state: null });
    }
  }, [location.key]); // eslint-disable-line react-hooks/exhaustive-deps

  const items = useMemo(() => data?.items || [], [data]);
  const searched = useMemo(() => {
    if (!q.trim()) return items;
    const s = q.toLowerCase();
    return items.filter((it) => (it.name || "").toLowerCase().includes(s) || (it.sku || "").toLowerCase().includes(s) || (it.hsn || "").includes(s));
  }, [items, q]);
  const counts = useMemo(() => {
    const c = {};
    for (const k of Object.keys(FILTERS)) c[k] = searched.filter(FILTERS[k]).length;
    return c;
  }, [searched]);
  const filtered = useMemo(() => {
    const list = searched.filter(FILTERS[filter]);
    return sort === "stock"
      ? [...list].sort((a, b) => qty(a) - qty(b))
      : [...list].sort((a, b) => String(a.name || a.sku || "").localeCompare(String(b.name || b.sku || "")));
  }, [searched, filter, sort]);
  const [shown, more] = useShowMore(30, `${q}|${filter}|${sort}`);

  return (
    <PullToRefresh onRefresh={refresh} refreshing={refreshing && !loading}>
      <div className="px-3 pt-3">
        <div className="bg-white rounded-lg p-3 mb-3 border border-neutral-200">
          <div className="grid grid-cols-4 gap-2">
            {QUICK_LINKS.map((l) => (
              <button key={l.label} onClick={() => { haptic(); nav(l.to); }} className="flex flex-col items-center gap-1.5 active:scale-95 transition-transform">
                <div className="h-11 w-11 rounded-lg bg-[#171717] text-white flex items-center justify-center"><l.icon className="h-5 w-5" /></div>
                <span className="text-[10px] text-neutral-600 text-center leading-tight">{l.label}</span>
              </button>
            ))}
            <button onClick={() => { haptic(); nav("/app/inventory"); }} className="flex flex-col items-center gap-1.5 active:scale-95 transition-transform">
              <div className="h-11 w-11 rounded-lg bg-neutral-100 text-neutral-600 flex items-center justify-center"><ChevronRight className="h-5 w-5" /></div>
              <span className="text-[10px] text-neutral-600 text-center leading-tight">Show All</span>
            </button>
          </div>
        </div>

        <SearchBox value={q} onChange={setQ} placeholder="Search item name, code or HSN" />

        <div className="flex items-start gap-2">
          <div className="flex-1 min-w-0">
            <Chips bleed={false}
              value={filter}
              onChange={setFilter}
              options={[
                { key: "all", label: "All", count: counts.all },
                { key: "low", label: "Low stock", count: counts.low },
                { key: "out", label: "Out of stock", count: counts.out },
                { key: "instock", label: "In stock", count: counts.instock },
              ]}
            />
          </div>
          <button
            onClick={() => { haptic(); setSort(sort === "name" ? "stock" : "name"); }}
            className="flex-shrink-0 flex items-center gap-1 rounded-full px-2.5 py-1.5 text-xs font-semibold bg-white border border-neutral-200 text-neutral-600 active:bg-neutral-100"
            aria-label="Change sort order"
          >
            <ArrowDownUp className="h-3.5 w-3.5" /> {sort === "name" ? "A–Z" : "Stock"}
          </button>
        </div>

        {loading && !data && <SkeletonList rows={6} tall />}
        {!loading && !data && <div className="text-center text-sm text-neutral-400 py-10">Couldn't reach the ERP. Pull down to try again.</div>}

        {data && (
          <div className="space-y-2.5">
            {filtered.length === 0 && (
              <div className="text-center text-sm text-neutral-400 py-10">{q || filter !== "all" ? "Nothing matches. Try another filter." : "No items yet."}</div>
            )}
            {filtered.slice(0, shown).map((it) => (
              <button
                key={it.id}
                onClick={() => { haptic(); setOpen(it); }}
                className="w-full text-left bg-white rounded-lg p-3.5 border border-neutral-200 shadow-sm active:bg-neutral-50 active:scale-[0.99] transition-transform"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="font-semibold text-neutral-900 text-sm truncate">{it.name || it.sku}</div>
                    {it.sku && it.name && <div className="text-[11px] text-neutral-400 truncate">{it.sku}</div>}
                  </div>
                  <StockBadge it={it} />
                </div>
                <div className="grid grid-cols-3 gap-2 mt-2.5 pt-2.5 border-t border-neutral-100">
                  <div><div className="text-[10px] text-neutral-400 uppercase">Sale Price</div><div className="font-semibold text-sm tabular-nums">{inr(it.sale_price)}</div></div>
                  <div><div className="text-[10px] text-neutral-400 uppercase">Purchase Price</div><div className="font-semibold text-sm tabular-nums">{inr(it.purchase_price)}</div></div>
                  <div>
                    <div className="text-[10px] text-neutral-400 uppercase">In Stock</div>
                    <div className={`font-semibold text-sm tabular-nums ${qty(it) <= 0 ? "text-red-600" : isLow(it) ? "text-amber-600" : "text-emerald-600"}`}>
                      {qty(it).toLocaleString("en-IN")} {it.uom || ""}
                    </div>
                  </div>
                </div>
              </button>
            ))}
            {filtered.length > shown && (
              <button onClick={() => { haptic(); more(); }} className="w-full py-2.5 rounded-lg bg-white border border-neutral-200 text-sm font-semibold text-neutral-700 active:bg-neutral-100">
                Show more ({filtered.length - shown} left)
              </button>
            )}
          </div>
        )}

        <button
          onClick={() => { haptic(); nav("/app/inventory"); }}
          className="fixed bottom-20 right-4 z-20 bg-red-600 text-white rounded-full pl-4 pr-5 py-3 text-sm font-semibold shadow-lg flex items-center gap-2 active:bg-red-700 active:scale-95 transition-all"
        >
          <PackagePlus className="h-4 w-4" /> Add New Item
        </button>
      </div>

      <ItemSheet it={open} onClose={() => setOpen(null)} />
    </PullToRefresh>
  );
}

function StockBadge({ it }) {
  if (qty(it) <= 0) return <span className="flex-shrink-0 text-[10px] font-bold px-2 py-0.5 rounded bg-red-50 text-red-700">OUT</span>;
  if (isLow(it)) return <span className="flex-shrink-0 text-[10px] font-bold px-2 py-0.5 rounded bg-amber-50 text-amber-700">LOW</span>;
  return null;
}

function ItemSheet({ it, onClose }) {
  const nav = useNavigate();
  const locations = it ? Object.entries(it.qty_by_location || {}).filter(([, v]) => Number(v) !== 0) : [];

  // Share opens the phone's own share menu (WhatsApp, mail…) with the item's name, code and
  // sale price. Nothing is sent until you pick where it goes. Phones without a share menu get
  // the text copied instead.
  const share = async () => {
    if (!it) return;
    haptic();
    const text = [it.name || it.sku, it.sku && it.name ? `Code: ${it.sku}` : "", it.hsn ? `HSN: ${it.hsn}` : "", Number(it.sale_price) ? `Price: ${inr(it.sale_price)} per ${it.uom || "pc"}` : ""]
      .filter(Boolean).join("\n");
    try {
      if (navigator.share) { await navigator.share({ title: it.name || it.sku, text }); return; }
      await navigator.clipboard.writeText(text);
      toast.success("Item details copied");
    } catch (e) {
      if (e && e.name === "AbortError") return; // closed the share menu
      toast.error("Couldn't share this item");
    }
  };

  return (
    <Sheet
      open={!!it}
      onOpenChange={(o) => !o && onClose()}
      title={it?.name || it?.sku || "Item"}
      subtitle={it ? [it.sku, CATEGORY_LABEL[it.category] || it.category].filter(Boolean).join(" · ") : undefined}
      footer={it && (
        <div className="grid grid-cols-2 gap-2">
          <button onClick={() => { onClose(); nav("/app/inventory"); }} className="flex items-center justify-center gap-1.5 rounded-lg bg-[#171717] text-white py-2.5 text-sm font-semibold active:opacity-80">
            <ExternalLink className="h-4 w-4" /> Open in ERP
          </button>
          <button onClick={share} className="flex items-center justify-center gap-1.5 rounded-lg bg-white border border-neutral-300 text-neutral-800 py-2.5 text-sm font-semibold active:bg-neutral-100">
            <Share2 className="h-4 w-4" /> Share
          </button>
        </div>
      )}
    >
      {it && (
        <div className="space-y-3">
          <div className="bg-white rounded-xl border border-neutral-200 p-3.5 grid grid-cols-2 gap-y-3 gap-x-4">
            <Field label="In stock" tone={qty(it) <= 0 ? "red" : isLow(it) ? undefined : "green"}>{qty(it).toLocaleString("en-IN")} {it.uom || ""}</Field>
            <Field label="Reorder level">{Number(it.reorder_level || 0) ? `${Number(it.reorder_level).toLocaleString("en-IN")} ${it.uom || ""}` : "—"}</Field>
            {Number(it.qty_in_process || 0) > 0 && <Field label="In process">{Number(it.qty_in_process).toLocaleString("en-IN")} {it.uom || ""}</Field>}
            <Field label="Sale price">{inr(it.sale_price)}</Field>
            <Field label="Purchase price">{inr(it.purchase_price)}</Field>
            <Field label="HSN">{it.hsn || "—"}</Field>
            <Field label="GST">{it.gst_rate != null ? `${it.gst_rate}%` : "—"}</Field>
          </div>
          {isLow(it) && (
            <div className="rounded-lg bg-amber-50 border border-amber-200 p-3 text-xs text-amber-800">
              Stock is at or below the reorder level of {Number(it.reorder_level).toLocaleString("en-IN")} {it.uom || ""}.
            </div>
          )}
          {locations.length > 0 && (
            <div className="bg-white rounded-xl border border-neutral-200 overflow-hidden">
              <div className="px-3.5 pt-3 pb-1.5 text-xs font-semibold text-neutral-500 flex items-center gap-1.5"><MapPin className="h-3.5 w-3.5" /> By location</div>
              <div className="divide-y divide-neutral-100">
                {locations.map(([loc, v]) => (
                  <div key={loc} className="flex items-center justify-between px-3.5 py-2 text-sm">
                    <span className="text-neutral-700">{loc}</span>
                    <span className="font-semibold tabular-nums">{Number(v).toLocaleString("en-IN")} {it.uom || ""}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </Sheet>
  );
}
