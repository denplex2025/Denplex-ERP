import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import api from "@/lib/api";
import { PageHeader, Card, Th, fmtDate, inr } from "@/components/erp/Primitives";
import StatusBadge from "@/components/erp/StatusBadge";
import { ListBar, ListFoot, SortTh, useListTools } from "@/components/erp/ListTools";
import { Button } from "@/components/ui/button";
import { Copy, Eye, FileDown, Tag } from "lucide-react";
import { toast } from "sonner";
import { downloadCopies } from "@/lib/docCopies";
import PdfFrame from "@/components/erp/PdfFrame";

const TYPE_CFG = {
  "vendor-bills":      { title: "Purchase Bills",     overline: "Purchases",     endpoint: "/vendor-bills",       party: "supplier_name", icon: "Purchase Bill" },
  "sale-orders":       { title: "Sale Orders",        overline: "Sales",         endpoint: "/sale-orders",        party: "customer_name", icon: "Sale Order" },
  "delivery-challans": { title: "Delivery Challans",  overline: "Logistics",     endpoint: "/delivery-challans",  party: "customer_name", icon: "Delivery Challan" },
  "job-work-out":      { title: "Job Work Out",       overline: "Operations",    endpoint: "/job-work-out",       party: "customer_name", icon: "Job Work" },
  "credit-notes":      { title: "Credit Notes",       overline: "Returns",       endpoint: "/credit-notes",       party: "customer_name", icon: "Credit Note" },
};

/** Keyed by document type, so each list keeps its own search and sort. */
export default function DocList() {
  const { kind } = useParams();
  const cfg = TYPE_CFG[kind];
  return cfg ? <DocTypeList key={kind} kind={kind} cfg={cfg} /> : <div className="p-6 text-slate-500">Unknown document type: {kind}</div>;
}

function DocTypeList({ kind, cfg }) {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [preview, setPreview] = useState("");

  useEffect(() => {
    setLoading(true);
    api.get(cfg.endpoint)
       .then(r => setRows(r.data || []))
       .catch(e => toast.error(e?.response?.data?.detail || "Failed to load"))
       .finally(()=> setLoading(false));
  }, [cfg]);

  const list = useListTools(kind, rows, {
    text: (r) => `${r.code} ${r[cfg.party]} ${r.reference || r.po_number || ""} ${(r.lines || []).map((l) => l.description).join(" ")}`,
    status: (r) => r.status, date: (r) => r.date, total: (r) => r.total, sort: "-date",
    sorts: { code: (r) => r.code, date: (r) => `${(r.date || "").slice(0, 10)} ${r.code || ""}`, party: (r) => r[cfg.party], total: (r) => Number(r.total) || 0 },
    csv: [
      { label: "Code", value: (r) => r.code }, { label: "Date", value: (r) => (r.date || "").slice(0, 10) }, { label: "Party", value: (r) => r[cfg.party] },
      { label: "Total", value: (r) => Number(r.total) || 0 }, { label: "Status", value: (r) => r.status || "" },
    ],
  });

  const preview_pdf = async (r) => {
    try {
      const resp = await api.get(`${cfg.endpoint}/${r.id}/pdf`, { responseType: "blob" });
      if (preview) URL.revokeObjectURL(preview);
      setPreview(URL.createObjectURL(resp.data));
      // Stacked layout (phone/tablet): the preview sits under the list, so bring it into view.
      if (!window.matchMedia("(min-width: 1024px)").matches) {
        setTimeout(() => document.querySelector(`[data-testid="preview-pane-${kind}"]`)?.scrollIntoView({ behavior: "smooth", block: "start" }), 60);
      }
    } catch (e) { toast.error("PDF failed"); }
  };
  const download_pdf = async (r) => {
    try {
      const resp = await api.get(`${cfg.endpoint}/${r.id}/pdf`, { responseType: "blob" });
      const url = URL.createObjectURL(resp.data);
      const a = document.createElement("a"); a.href = url; a.download = `${r.code || cfg.icon}.pdf`; a.click();
      URL.revokeObjectURL(url);
    } catch (e) { toast.error("PDF failed"); }
  };

  return (
    <div data-testid={`doclist-${kind}`}>
      <PageHeader overline={cfg.overline} title={cfg.title} />
      <ListBar list={list} placeholder="Search number, party or item…" />
      <div className="grid grid-cols-1 lg:grid-cols-5 gap-4">
        <Card className="p-0 lg:col-span-3 overflow-hidden">
          {loading ? (
            <div className="p-6 text-sm text-slate-500">Loading…</div>
          ) : list.found.length === 0 ? (
            <div className="p-6 text-sm text-slate-500 text-center">{rows.length ? "Nothing matches. Clear the search or pick another status." : "No records yet."}</div>
          ) : (
            <div className="max-h-[75vh] overflow-y-auto">
              <table className="w-full text-sm erp-stack">
                <thead className="sticky top-0 bg-slate-50 border-b border-slate-200">
                  <tr className="text-left text-[12.5px] text-slate-600">
                    <SortTh list={list} by="code">Code</SortTh>
                    <SortTh list={list} by="date">Date</SortTh>
                    <SortTh list={list} by="party" className="sm:min-w-[130px]">Party</SortTh>
                    <SortTh list={list} by="total" className="text-right">Total</SortTh>
                    <Th>Status</Th>
                    <Th className="text-right">Actions</Th>
                  </tr>
                </thead>
                <tbody>
                  {list.page.map(r => (
                    <tr key={r.id} className="border-t border-slate-100 hover:bg-slate-50">
                      <td className="px-4 py-2 font-mono-tech text-xs whitespace-nowrap">{r.code}</td>
                      <td className="px-4 py-2 text-xs text-slate-600 whitespace-nowrap">{fmtDate(r.date)}</td>
                      <td className="px-4 py-2 truncate max-w-[260px] sm:w-full sm:max-w-0" title={r[cfg.party] || undefined}>{r[cfg.party] || "—"}</td>
                      <td className="px-4 py-2 text-right font-mono-tech">{inr(r.total)}</td>
                      <td className="px-4 py-2">{r.status ? <StatusBadge status={r.status} /> : "—"}</td>
                      <td className="px-4 py-2 text-right whitespace-nowrap erp-actions">
                        <Button size="icon" variant="ghost" className="h-7 w-7" onClick={()=>preview_pdf(r)} title="Preview"><Eye className="h-4 w-4 text-slate-700" /></Button>
                        <Button size="icon" variant="ghost" className="h-7 w-7" onClick={()=>download_pdf(r)} title="Download"><FileDown className="h-4 w-4 text-slate-700" /></Button>
                        {kind.includes("challan") && <Button size="icon" variant="ghost" className="h-7 w-7" onClick={() => downloadCopies(cfg.endpoint, r).catch(() => toast.error("PDF failed"))} title="3 copies: receiver, transporter, us"><Copy className="h-4 w-4 text-slate-700" /></Button>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <ListFoot list={list} />
            </div>
          )}
        </Card>
        <Card className={`p-2 lg:col-span-2 bg-slate-50 ${preview ? "" : "hidden lg:block"}`} data-testid={`preview-pane-${kind}`}>
          <div className="flex items-center justify-between px-2 py-1">
            <span className="text-[13px] font-semibold text-slate-700">Preview</span>
            {preview && <a href={preview} target="_blank" rel="noreferrer" className="text-xs text-red-600 underline">Open</a>}
          </div>
          {preview ? (
            <div className="h-[60dvh] sm:h-[72vh]"><PdfFrame src={preview} title="doc-preview" className="w-full h-full bg-white border border-slate-200" testid={`preview-iframe-${kind}`} /></div>
          ) : (
            <div className="h-[72vh] grid place-items-center text-xs text-slate-500 border border-dashed border-slate-300 m-1">
              <div className="text-center"><Tag className="h-6 w-6 text-slate-400 mx-auto mb-2" />Click the eye icon on any row to preview.</div>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
