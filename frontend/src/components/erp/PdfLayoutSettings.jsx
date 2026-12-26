import { useCallback, useEffect, useRef, useState } from "react";
import { Check, ExternalLink, Eye, Loader2 } from "lucide-react";
import { toast } from "sonner";
import api from "@/lib/api";
import { Card } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";

// Settings > PDF layouts. Pick a document, look at it in every layout, use one.
//
// Everything on show is drawn by the server with the code that makes the real PDF, and arrives as
// pictures of the pages: a phone can't show a PDF inside a page, and pictures look the same
// everywhere. Looking saves nothing. Only the "Use" buttons do.

const TRADE_GROUPS = ["Sales", "Purchase"];
const errText = (e, fallback) => e?.response?.data?.detail || fallback;

export default function PdfLayoutSettings() {
  const [meta, setMeta] = useState(null);      // { layouts, doc_types, scenarios, choices }
  const [failed, setFailed] = useState("");
  const [docKey, setDocKey] = useState("invoice");
  const [source, setSource] = useState("typical");
  const [looking, setLooking] = useState("");  // layout open in the large preview
  const [thumbs, setThumbs] = useState({});    // "doc|source|layout" -> { src } or { error }
  const [big, setBig] = useState({ pages: [], count: 0, busy: false, error: "" });
  const [saving, setSaving] = useState("");
  const bigRef = useRef(null);
  const asked = useRef(new Set());
  const turn = useRef(0);

  useEffect(() => {
    api.get("/settings/pdf-layouts").then((r) => {
      setMeta(r.data);
      setLooking(r.data.choices.invoice);
    }).catch((e) => setFailed(errText(e, "Could not load the layouts")));
  }, []);

  const doc = meta?.doc_types.find((d) => d.key === docKey);
  const inUse = meta?.choices[docKey];
  const isTrade = doc && TRADE_GROUPS.includes(doc.group);

  // Small first-page pictures, one request per layout so each appears as soon as it is drawn.
  useEffect(() => {
    if (!doc) return;
    doc.layouts.forEach((layout) => {
      const id = `${docKey}|${source}|${layout}`;
      if (asked.current.has(id)) return;
      asked.current.add(id);
      api.post("/settings/pdf-layouts/preview", { doc_type: docKey, layout, source, width: 420, pages: 1 }, { silent: true })
        .then((r) => setThumbs((t) => ({ ...t, [id]: { src: r.data.pages[0] } })))
        .catch((e) => {
          asked.current.delete(id);
          setThumbs((t) => ({ ...t, [id]: { error: errText(e, "Could not draw this one") } }));
        });
    });
  }, [doc, docKey, source]);

  const showBig = useCallback(async () => {
    if (!doc || !looking || !doc.layouts.includes(looking)) return;
    const mine = ++turn.current;               // a slower, older answer must not replace a newer one
    setBig((b) => ({ ...b, busy: true, error: "" }));
    try {
      const r = await api.post("/settings/pdf-layouts/preview", { doc_type: docKey, layout: looking, source, width: 1100, pages: 8 }, { silent: true });
      if (mine === turn.current) setBig({ pages: r.data.pages, count: r.data.count, busy: false, error: "" });
    } catch (e) {
      if (mine === turn.current) setBig({ pages: [], count: 0, busy: false, error: errText(e, "Could not draw this layout") });
    }
  }, [doc, docKey, looking, source]);
  useEffect(() => { showBig(); }, [showBig]);

  const pickDoc = (key) => {
    const d = meta.doc_types.find((x) => x.key === key);
    setDocKey(key);
    setLooking(meta.choices[key]);
    const trade = TRADE_GROUPS.includes(d.group);
    if ((source === "interstate" && !trade) || (source === "latest" && key === "fixture_brief")) setSource("typical");
  };

  const look = (layout) => {
    setLooking(layout);
    // On a phone the large preview is below the cards, so go to it.
    if (window.matchMedia("(max-width: 1023px)").matches) setTimeout(() => bigRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 60);
  };

  const use = async (docTypes, label) => {
    setSaving(label);
    try {
      const r = await api.put("/settings/pdf-layouts", { doc_types: docTypes, layout: looking });
      setMeta((m) => ({ ...m, choices: r.data.choices }));
      toast.success(docTypes.length > 1 ? `${docTypes.length} documents now print in ${meta.layouts[looking].name}` : `${doc.label} now prints in ${meta.layouts[looking].name}`);
    } catch (e) { toast.error(errText(e, "Could not save")); }
    finally { setSaving(""); }
  };

  const openPdf = async () => {
    const w = window.open("", "_blank");       // opened on the click itself, or phones block it
    try {
      const r = await api.post("/settings/pdf-layouts/preview", { doc_type: docKey, layout: looking, source, as_pdf: true }, { responseType: "blob" });
      const url = URL.createObjectURL(r.data);
      if (w) w.location.href = url; else window.location.href = url;
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (e) { w?.close(); toast.error("Could not open the PDF"); }
  };

  if (failed) return <Card className="p-6 text-sm text-red-700">{failed}</Card>;
  if (!meta || !doc) return <Card className="p-6 text-sm text-slate-500">Loading…</Card>;

  const groups = [...new Set(meta.doc_types.map((d) => d.group))];
  const sources = [...Object.entries(meta.scenarios).filter(([k]) => isTrade || k !== "interstate"),
    ...(docKey === "fixture_brief" ? [] : [["latest", "My latest"]])];
  const tradeKeys = meta.doc_types.filter((d) => TRADE_GROUPS.includes(d.group)).map((d) => d.key);
  const lookName = meta.layouts[looking]?.name;

  return (
    <div className="grid grid-cols-1 lg:grid-cols-[230px_minmax(0,1fr)] gap-4 items-start" data-testid="pdf-layouts-panel">
      {/* documents */}
      <Card className="p-4 lg:p-3">
        <label className="block lg:hidden text-sm">
          <span className="block mb-1.5 text-slate-700">Document</span>
          <select value={docKey} onChange={(e) => pickDoc(e.target.value)} data-testid="pdf-doc-select"
            className="w-full h-11 border border-slate-300 rounded-sm px-2 text-base bg-white">
            {groups.map((g) => (
              <optgroup key={g} label={g}>
                {meta.doc_types.filter((d) => d.group === g).map((d) => <option key={d.key} value={d.key}>{d.label} ({meta.layouts[meta.choices[d.key]].name})</option>)}
              </optgroup>
            ))}
          </select>
        </label>
        <nav className="hidden lg:block" aria-label="Documents">
          {groups.map((g) => (
            <div key={g} className="mb-3 last:mb-0">
              <div className="px-2 pb-1 text-xs text-slate-500">{g}</div>
              {meta.doc_types.filter((d) => d.group === g).map((d) => (
                <button key={d.key} type="button" onClick={() => pickDoc(d.key)} aria-current={d.key === docKey}
                  className={`w-full text-left px-2 py-1.5 rounded-sm border-l-2 ${d.key === docKey ? "bg-red-50 border-red-600" : "border-transparent hover:bg-slate-50"}`}
                  data-testid={`pdf-doc-${d.key}`}>
                  <span className="block text-sm text-slate-900 leading-tight">{d.label}</span>
                  <span className="block text-xs text-slate-500">{meta.layouts[meta.choices[d.key]].name}</span>
                </button>
              ))}
            </div>
          ))}
        </nav>
      </Card>

      <div className="min-w-0 space-y-4">
        {/* layouts */}
        <Card className="p-4 sm:p-5">
          <div className="flex flex-wrap items-end justify-between gap-3 mb-4">
            <div>
              <h3 className="font-display text-lg font-semibold">{doc.label}</h3>
              <p className="text-sm text-slate-600 mt-0.5">Prints in {meta.layouts[inUse].name} now. {doc.also || ""}</p>
            </div>
            <label className="text-sm flex items-center gap-2">
              <span className="text-slate-600">Show with</span>
              <select value={source} onChange={(e) => setSource(e.target.value)} data-testid="pdf-source-select"
                className="h-9 border border-slate-300 rounded-sm px-2 text-sm bg-white">
                {sources.map(([k, l]) => <option key={k} value={k}>{k === "latest" ? l : `Sample: ${l.toLowerCase().replace("igst", "IGST")}`}</option>)}
              </select>
            </label>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-4 gap-3">
            {doc.layouts.map((k) => {
              const t = thumbs[`${docKey}|${source}|${k}`];
              const on = k === looking;
              return (
                <button key={k} type="button" onClick={() => look(k)} aria-pressed={on} data-testid={`pdf-layout-${k}`}
                  className={`text-left rounded-sm border bg-white overflow-hidden flex flex-col ${on ? "border-red-600 ring-1 ring-red-600" : "border-slate-200 hover:border-slate-400"}`}>
                  <span className="block w-full h-44 sm:h-52 bg-slate-100 overflow-hidden border-b border-slate-200">
                    {t?.src ? <img src={t.src} alt={`${doc.label} in ${meta.layouts[k].name}`} className="w-full h-full object-cover object-top" />
                      : <span className="w-full h-full flex items-center justify-center text-center text-xs text-slate-500 px-3">{t?.error || <Loader2 className="h-4 w-4 animate-spin" />}</span>}
                  </span>
                  <span className="block p-2.5">
                    <span className="flex items-center justify-between gap-2">
                      <span className="text-sm font-medium text-slate-900">{meta.layouts[k].name}</span>
                      {k === inUse && <span className="inline-flex items-center gap-1 text-xs text-emerald-700 shrink-0"><Check className="h-3.5 w-3.5" />In use</span>}
                    </span>
                    <span className="block text-xs text-slate-600 mt-0.5 leading-snug">{meta.layouts[k].about}</span>
                  </span>
                </button>
              );
            })}
          </div>
        </Card>

        {/* large preview */}
        <div ref={bigRef} className="scroll-mt-20">
          <Card className="p-4 sm:p-5">
            <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
              <div>
                <h3 className="font-display text-base font-semibold flex items-center gap-2"><Eye className="h-4 w-4 text-slate-500" />{lookName}</h3>
                <p className="text-xs text-slate-500 mt-0.5" aria-live="polite">
                  {big.busy ? "Drawing…" : big.count ? `${big.count} ${big.count === 1 ? "page" : "pages"}${big.count > big.pages.length ? `, first ${big.pages.length} shown` : ""}` : ""}
                </p>
              </div>
              <Button size="sm" variant="outline" className="rounded-sm h-9" onClick={openPdf} data-testid="pdf-open"><ExternalLink className="h-4 w-4 mr-1.5" />Open as PDF</Button>
            </div>
            <div className={`bg-slate-100 border border-slate-200 p-2 sm:p-5 max-h-[80vh] overflow-y-auto space-y-3 ${big.busy ? "opacity-60" : ""}`}>
              {big.error ? <div className="py-16 text-center text-sm text-slate-600">{big.error}</div>
                : big.pages.length ? big.pages.map((p, i) => <img key={i} src={p} alt={`Page ${i + 1}`} className="block w-full max-w-[860px] mx-auto bg-white shadow-sm" />)
                  : <div className="py-16 text-center text-slate-500"><Loader2 className="h-5 w-5 animate-spin mx-auto" /></div>}
            </div>
            <div className="flex flex-col sm:flex-row sm:items-center gap-2 mt-4">
              <Button className="rounded-sm h-10 bg-red-600 hover:bg-red-700" disabled={!!saving || looking === inUse || !!big.error} onClick={() => use([docKey], "one")} data-testid="pdf-use-one">
                {looking === inUse ? `In use for ${doc.label.toLowerCase()}` : `Use for ${doc.label.toLowerCase()}`}
              </Button>
              {isTrade && (
                <Button variant="outline" className="rounded-sm h-10" disabled={!!saving || !!big.error || tradeKeys.every((k) => meta.choices[k] === looking)} onClick={() => use(tradeKeys, "all")} data-testid="pdf-use-all">
                  Use for all {tradeKeys.length} sales and purchase documents
                </Button>
              )}
            </div>
            <p className="text-xs text-slate-500 mt-3">
              Logo, addresses, bank details, font and terms come from Company. What is shown or hidden comes from Invoice Template.
              Documents already sent as PDFs don't change.
            </p>
          </Card>
        </div>
      </div>
    </div>
  );
}
