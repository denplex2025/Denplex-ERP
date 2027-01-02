import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import api from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { PageHeader, Card, Th, Td, Empty, inr, fmtDate } from "@/components/erp/Primitives";
import { StatusBadge } from "@/components/erp/CrudPage";
import {
  TEXT_CATEGORIES, DATE_CATEGORIES, NUM_CATEGORIES,
  matchesText, matchesDate, matchesNum,
  ColumnFilterPopover, CheckboxFilterContent, CategoryFilterContent,
} from "@/components/erp/TableFilters";
import { useColumnWidths, ColResizeHandle, tableMin } from "@/components/erp/ColumnResize";
import FYFilter from "@/components/erp/FYFilter";
import { useUrlSearch } from "@/lib/useUrlSearch";
import { ALL_DATA, currentFYLabel, currentFYRange } from "@/lib/fiscalYear";
import { openWhatsAppForDoc, findParty } from "@/lib/whatsapp";
import { Plus, Search, Eye, FileDown, Mail, MessageCircle, Edit, Trash2, Download as DLIcon, Printer, FileSpreadsheet, MapPin, Truck } from "lucide-react";
import { todayISO } from "@/lib/dates";
import { toast } from "sonner";
import { useEmailDialog } from "@/components/erp/EmailDialog";
import PdfFrame from "@/components/erp/PdfFrame";

const GODOWNS = ["All", "Vatva", "Santej"];
const DEFAULT_COL_WIDTHS = { date: 112, code: 112, party: null, po: 130, amount: 108, balance: 108, dueDate: 108, status: 110 };
const ACTIONS_WIDTH = 250; // seven 28 px buttons, the 4 px between them, and the cell padding
const EMPTY_FILTERS = {
  code: { category: "contains", value: "" },
  party: { category: "contains", value: "" },
  po: { category: "contains", value: "" },
  date: { category: "equal", value: "" },
  amount: { category: "equal", value: "" },
  balance: { category: "equal", value: "" },
  dueDate: { category: "equal", value: "" },
  statuses: [],
};

/** Sales Invoices report: date-range + godown filter bar, a Total/Received/Balance summary card,
 * and a flat (non-dual-pane) transactions table with Vyapar-style per-column funnel filters. */
export default function Invoices() {
  const navigate = useNavigate();
  const [items, setItems] = useState([]);
  const [parties, setParties] = useState([]);
  const [settled, setSettled] = useState({});
  const [company, setCompany] = useState({});
  const { emailDoc, emailDialog } = useEmailDialog();
  const [loading, setLoading] = useState(true);
  // Default to the current Financial Year (not all-time since 2023) — Vyapar-imported history
  // otherwise dominates the totals. Users can still pick a different FY, "All Data", or edit the
  // date fields directly for a custom range.
  const [fy, setFy] = useState(currentFYLabel());
  const [dateFrom, setDateFrom] = useState(currentFYRange().from);
  const [dateTo, setDateTo] = useState(currentFYRange().to);
  const [godown, setGodown] = useState("All");
  const [search, setSearch] = useState("");
  const [noPo, setNoPo] = useState(false);   // only invoices without a customer PO number
  // A record opened from the top search can be from any year.
  useUrlSearch(({ q }) => { setSearch(q); setNoPo(false); setFilters(EMPTY_FILTERS); setFy(ALL_DATA); setDateFrom(""); setDateTo(""); });
  const [filters, setFilters] = useState(EMPTY_FILTERS);
  const [previewUrl, setPreviewUrl] = useState("");
  const [previewOpen, setPreviewOpen] = useState(false);
  const [previewRow, setPreviewRow] = useState(null);
  const [colWidths, startResize] = useColumnWidths("colw:sales-invoices:5", DEFAULT_COL_WIDTHS);

  const load = async () => {
    setLoading(true);
    try {
      const [r, p, s] = await Promise.all([
        api.get("/invoices"), api.get("/customers"),
        api.get("/invoices/settled-summary").catch(() => ({ data: {} })),
      ]);
      const paid = s.data || {}, today = todayISO();
      // Past its due date with money still to come: shown as Overdue, like purchase bills.
      const late = (i) => i.status !== "paid" && i.status !== "draft" && i.due_date && i.due_date.slice(0, 10) < today && (Number(i.total) || 0) - (paid[i.id] || 0) > 0.5;
      setItems(r.data.map((i) => (late(i) ? { ...i, status: "overdue" } : i))); setParties(p.data); setSettled(paid);
    } catch { toast.error("Failed to load"); }
    finally { setLoading(false); }
  };
  useEffect(() => { load(); }, []);
  // Company name for the WhatsApp message. Silent: a failure here must not block the page.
  useEffect(() => {
    api.get("/settings/integrations", { silent: true })
      .then((r) => setCompany(r.data || {}))
      .catch(() => {});
  }, []);

  const baseFiltered = useMemo(() => items.filter((inv) => {
    const d = (inv.date || "").slice(0, 10);
    if (dateFrom && d && d < dateFrom) return false;
    if (dateTo && d && d > dateTo) return false;
    if (godown !== "All" && (inv.godown || "") !== godown) return false;
    return true;
  }), [items, dateFrom, dateTo, godown]);

  const totalSales = baseFiltered.reduce((s, i) => s + (Number(i.total) || 0), 0);
  const received = baseFiltered.reduce((s, i) => s + Math.min(settled[i.id] || 0, Number(i.total) || 0), 0);
  const balanceDue = totalSales - received;

  const statusOptions = useMemo(() => [...new Set(baseFiltered.map((i) => i.status))], [baseFiltered]);
  const q = search.trim().toLowerCase();
  const hasPo = (i) => !!(i.po_number || "").trim();
  const withoutPo = baseFiltered.filter((i) => !hasPo(i)).length;

  const rows = useMemo(() => baseFiltered.filter((inv) => {
    if (q && !((inv.code || "").toLowerCase().includes(q) || (inv.customer_name || "").toLowerCase().includes(q) || (inv.po_number || "").toLowerCase().includes(q))) return false;
    if (noPo && hasPo(inv)) return false;
    if (filters.statuses.length && !filters.statuses.includes(inv.status)) return false;
    if (!matchesText(inv.code, filters.code)) return false;
    if (!matchesText(inv.customer_name, filters.party)) return false;
    if (!matchesText(inv.po_number || "", filters.po)) return false;
    if (!matchesDate(inv.date, filters.date)) return false;
    if (!matchesDate(inv.due_date, filters.dueDate)) return false;
    if (!matchesNum(inv.total, filters.amount)) return false;
    const bal = (Number(inv.total) || 0) - (settled[inv.id] || 0);
    if (!matchesNum(bal, filters.balance)) return false;
    return true;
  }), [baseFiltered, q, filters, settled, noPo]);

  const hasActiveFilters = filters.statuses.length > 0 || !!filters.code.value || !!filters.party.value || !!filters.po.value
    || !!filters.date.value || !!filters.dueDate.value || filters.amount.value !== "" || filters.balance.value !== "";

  // Matches on customer_id, falling back to an exact name match. Vyapar-imported invoices carried
  // customer_id as "" until the 2026-09-22 importer fix, and older records only pick up a real id
  // after a re-import - so the id alone can't be trusted.
  const partyOf = (row) => findParty(parties, row, { idField: "customer_id", nameField: "customer_name" });

  const del = async (row) => {
    if (!window.confirm("Delete?")) return;
    try { await api.delete(`/invoices/${row.id}`); toast.success("Deleted"); load(); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not delete it"); }
  };
  const downloadPdf = async (row) => {
    try {
      const r = await api.get(`/invoices/${row.id}/pdf`, { responseType: "blob" });
      const url = window.URL.createObjectURL(r.data);
      const a = document.createElement("a"); a.href = url; a.download = `${row.code}.pdf`; a.click();
      window.URL.revokeObjectURL(url);
    } catch { toast.error("PDF failed"); }
  };
  const previewPdf = async (row) => {
    try {
      const r = await api.get(`/invoices/${row.id}/pdf`, { responseType: "blob" });
      setPreviewUrl(window.URL.createObjectURL(r.data)); setPreviewRow(row); setPreviewOpen(true);
    } catch { toast.error("Preview failed"); }
  };
  const closePreview = () => { if (previewUrl) window.URL.revokeObjectURL(previewUrl); setPreviewUrl(""); setPreviewOpen(false); };
  const sendWhatsApp = (row) => {
    const r = openWhatsAppForDoc({
      parties, row,
      idField: "customer_id", nameField: "customer_name",
      companyName: company.company_name,
      docLabel: "Sale Invoice", partyLabel: "Customer",
    });
    if (!r.ok) toast.error(r.error);
  };
  // The "WhatsApp via Twilio" button that used to sit here is gone: /whatsapp/send lost its
  // provider when Twilio was dropped, so it failed on every press.
  const emailRow = (row) => emailDoc({ party: partyOf(row), partyLabel: "Customer", partyName: row.customer_name, docLabel: "Sale Invoice", row, pdf: `/invoices/${row.id}/pdf`, companyName: company.company_name });

  const exportExcel = async () => {
    try {
      const params = new URLSearchParams();
      if (dateFrom) params.set("date_from", dateFrom);
      if (dateTo) params.set("date_to", dateTo);
      const r = await api.get(`/export/invoices.xlsx?${params.toString()}`, { responseType: "blob" });
      const url = window.URL.createObjectURL(r.data);
      const a = document.createElement("a"); a.href = url; a.download = "invoices.xlsx"; a.click();
      window.URL.revokeObjectURL(url);
    } catch { toast.error("Export failed"); }
  };

  return (
    <div data-testid="invoices-page">
      <PageHeader
        overline="Accounting"
        title="Sale Invoices"
        subtitle="CGST/SGST for intra-state, IGST for inter-state — auto computed."
        actions={
          <Button onClick={() => navigate("/app/invoices/new")} className="rounded-sm bg-red-600 hover:bg-red-700" data-testid="invoices-page-new">
            <Plus className="h-4 w-4 mr-1" /> New
          </Button>
        }
      />

      <Card className="p-3 mb-4">
        <div className="flex items-center gap-2 flex-wrap text-sm">
          <span className="text-xs uppercase tracking-wider text-slate-500 font-semibold">Filter by:</span>
          <FYFilter value={fy} onChange={({ value, from, to }) => { setFy(value); setDateFrom(from || ""); setDateTo(to || ""); }} />
          <Input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="rounded-sm h-8 w-36 text-xs" />
          <span className="text-slate-400 text-xs">to</span>
          <Input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="rounded-sm h-8 w-36 text-xs" />
          <span className="text-xs uppercase tracking-wider text-slate-400 font-semibold ml-2 inline-flex items-center gap-1"><MapPin className="w-3 h-3" /> Godown</span>
          {GODOWNS.map((g) => (
            <button key={g} onClick={() => setGodown(g)} className={`px-2.5 py-1 text-xs rounded-sm font-medium border ${godown === g ? "bg-red-600 text-white border-red-600" : "bg-white text-slate-600 border-slate-200 hover:bg-slate-50"}`}>{g}</button>
          ))}
        </div>
      </Card>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-4">
        <div className="bg-white border border-slate-200 rounded-sm p-4 sm:col-span-1">
          <div className="text-xs uppercase tracking-wider text-slate-500">Total Sales Amount</div>
          <div className="font-display text-2xl font-bold text-slate-900 mt-1">{inr(totalSales)}</div>
          <div className="flex gap-4 mt-2 text-xs text-slate-500">
            <div>Received: <span className="text-emerald-600 font-semibold">{inr(received)}</span></div>
            <div>Balance: <span className={`font-semibold ${balanceDue > 0.5 ? "text-red-600" : "text-slate-700"}`}>{inr(balanceDue)}</span></div>
          </div>
        </div>
      </div>

      <div className="flex items-center justify-between mb-2 flex-wrap gap-2">
        <div className="relative w-full max-w-xs">
          <Search className="h-3.5 w-3.5 text-slate-400 absolute left-2.5 top-2.5" />
          <Input placeholder="Search transactions…" value={search} onChange={(e) => setSearch(e.target.value)} className="rounded-sm border-slate-300 pl-8 h-8 text-sm" />
        </div>
        <div className="flex items-center gap-2">
          {hasActiveFilters && (
            <button onClick={() => setFilters(EMPTY_FILTERS)} className="text-xs text-red-600 hover:underline">Clear column filters</button>
          )}
          {withoutPo || noPo ? (
            <button onClick={() => setNoPo((v) => !v)} aria-pressed={noPo} data-testid="inv-no-po"
              className={`h-8 px-2.5 text-xs rounded-sm font-medium border ${noPo ? "bg-red-600 text-white border-red-600" : "bg-white text-slate-600 border-slate-200 hover:bg-slate-50"}`}>
              No PO number ({withoutPo})
            </button>
          ) : null}
          <Button size="sm" variant="outline" className="rounded-sm h-8" onClick={exportExcel}><FileSpreadsheet className="h-3.5 w-3.5 mr-1" /> Excel</Button>
          <Button size="sm" variant="outline" className="rounded-sm h-8" onClick={() => window.print()}><Printer className="h-3.5 w-3.5 mr-1" /> Print</Button>
        </div>
      </div>

      <Card>
        {loading ? (
          <div className="text-sm text-slate-500 py-8 text-center">Loading…</div>
        ) : rows.length === 0 ? (
          <Empty label="No transactions found." />
        ) : (
          <div className="overflow-x-auto">
            <table className="erp-stack" style={{ tableLayout: "fixed", width: "100%", minWidth: tableMin(colWidths, ACTIONS_WIDTH + (colWidths.party ? 0 : 80)) }}>
              <colgroup>
                {Object.entries(colWidths).map(([k, w]) => <col key={k} style={w ? { width: w } : undefined} />)}
                <col style={{ width: ACTIONS_WIDTH }} />
              </colgroup>
              <thead><tr>
                <Th className="relative"><div className="flex items-center gap-1">Date
                  <ColumnFilterPopover active={!!filters.date.value} renderContent={(close) => (
                    <CategoryFilterContent categoryOptions={DATE_CATEGORIES} inputType="date" valueLabel="Select Date" committed={filters.date}
                      onApply={(v) => setFilters((f) => ({ ...f, date: v }))} onClear={() => setFilters((f) => ({ ...f, date: { category: "equal", value: "" } }))} close={close} />
                  )} />
                </div><ColResizeHandle onMouseDown={startResize("date")} /></Th>
                <Th className="relative"><div className="flex items-center gap-1">Invoice No
                  <ColumnFilterPopover active={!!filters.code.value} renderContent={(close) => (
                    <CategoryFilterContent categoryOptions={TEXT_CATEGORIES} inputType="text" valueLabel="Invoice No" committed={filters.code}
                      onApply={(v) => setFilters((f) => ({ ...f, code: v }))} onClear={() => setFilters((f) => ({ ...f, code: { category: "contains", value: "" } }))} close={close} />
                  )} />
                </div><ColResizeHandle onMouseDown={startResize("code")} /></Th>
                <Th className="relative"><div className="flex items-center gap-1">Party Name
                  <ColumnFilterPopover active={!!filters.party.value} renderContent={(close) => (
                    <CategoryFilterContent categoryOptions={TEXT_CATEGORIES} inputType="text" valueLabel="Party Name" committed={filters.party}
                      onApply={(v) => setFilters((f) => ({ ...f, party: v }))} onClear={() => setFilters((f) => ({ ...f, party: { category: "contains", value: "" } }))} close={close} />
                  )} />
                </div><ColResizeHandle onMouseDown={startResize("party")} /></Th>
                <Th className="relative"><div className="flex items-center gap-1">PO No
                  <ColumnFilterPopover active={!!filters.po.value} renderContent={(close) => (
                    <CategoryFilterContent categoryOptions={TEXT_CATEGORIES} inputType="text" valueLabel="PO No" committed={filters.po}
                      onApply={(v) => setFilters((f) => ({ ...f, po: v }))} onClear={() => setFilters((f) => ({ ...f, po: { category: "contains", value: "" } }))} close={close} />
                  )} />
                </div><ColResizeHandle onMouseDown={startResize("po")} /></Th>
                <Th className="relative text-right"><div className="flex items-center justify-end gap-1">Amount
                  <ColumnFilterPopover active={filters.amount.value !== ""} renderContent={(close) => (
                    <CategoryFilterContent categoryOptions={NUM_CATEGORIES} inputType="number" valueLabel="Amount" committed={filters.amount}
                      onApply={(v) => setFilters((f) => ({ ...f, amount: v }))} onClear={() => setFilters((f) => ({ ...f, amount: { category: "equal", value: "" } }))} close={close} />
                  )} />
                </div><ColResizeHandle onMouseDown={startResize("amount")} /></Th>
                <Th className="relative text-right"><div className="flex items-center justify-end gap-1">Balance
                  <ColumnFilterPopover active={filters.balance.value !== ""} renderContent={(close) => (
                    <CategoryFilterContent categoryOptions={NUM_CATEGORIES} inputType="number" valueLabel="Balance" committed={filters.balance}
                      onApply={(v) => setFilters((f) => ({ ...f, balance: v }))} onClear={() => setFilters((f) => ({ ...f, balance: { category: "equal", value: "" } }))} close={close} />
                  )} />
                </div><ColResizeHandle onMouseDown={startResize("balance")} /></Th>
                <Th className="relative"><div className="flex items-center gap-1">Due Date
                  <ColumnFilterPopover active={!!filters.dueDate.value} renderContent={(close) => (
                    <CategoryFilterContent categoryOptions={DATE_CATEGORIES} inputType="date" valueLabel="Select Date" committed={filters.dueDate}
                      onApply={(v) => setFilters((f) => ({ ...f, dueDate: v }))} onClear={() => setFilters((f) => ({ ...f, dueDate: { category: "equal", value: "" } }))} close={close} />
                  )} />
                </div><ColResizeHandle onMouseDown={startResize("dueDate")} /></Th>
                <Th className="relative"><div className="flex items-center gap-1">Status
                  <ColumnFilterPopover active={filters.statuses.length > 0} renderContent={(close) => (
                    <CheckboxFilterContent options={statusOptions} committed={filters.statuses}
                      onApply={(v) => setFilters((f) => ({ ...f, statuses: v }))} onClear={() => setFilters((f) => ({ ...f, statuses: [] }))} close={close} />
                  )} />
                </div><ColResizeHandle onMouseDown={startResize("status")} /></Th>
                <Th className="text-right">Actions</Th>
              </tr></thead>
              <tbody>
                {rows.map((row) => {
                  const bal = (Number(row.total) || 0) - (settled[row.id] || 0);
                  return (
                    <tr key={row.id} className="hover:bg-slate-50">
                      <Td className="truncate">{fmtDate(row.date)}</Td>
                      <Td className="font-mono-tech text-xs truncate">{row.code}</Td>
                      <Td className="truncate"><span title={row.customer_name}>{row.customer_name}</span></Td>
                      <Td className="text-xs truncate"><span title={row.po_number || ""}>{row.po_number || "—"}</span></Td>
                      <Td className="text-right font-mono-tech">{inr(row.total)}</Td>
                      <Td className="text-right font-mono-tech">{bal > 0.5 ? inr(bal) : "—"}</Td>
                      <Td className="truncate">{fmtDate(row.due_date)}</Td>
                      <Td><StatusBadge status={row.status} /></Td>
                      <Td className="text-right whitespace-nowrap">
                        <Button size="icon" variant="ghost" className="h-7 w-7" onClick={() => previewPdf(row)} title="Preview PDF"><Eye className="h-4 w-4 text-slate-700" /></Button>
                        <Button size="icon" variant="ghost" className="h-7 w-7" onClick={() => downloadPdf(row)} title="Download PDF"><FileDown className="h-4 w-4 text-slate-700" /></Button>
                        <Button size="icon" variant="ghost" className="h-7 w-7" onClick={() => emailRow(row)} title="Email"><Mail className="h-4 w-4 text-slate-700" /></Button>
                        <Button size="icon" variant="ghost" className="h-7 w-7" onClick={() => sendWhatsApp(row)} title="WhatsApp web"><MessageCircle className="h-4 w-4 text-emerald-600" /></Button>
                        <Button size="icon" variant="ghost" className="h-7 w-7" onClick={() => navigate(`/app/invoices/${row.id}/edit`)} title="Edit"><Edit className="h-4 w-4" /></Button>
                        <Button size="icon" variant="ghost" className="h-7 w-7" onClick={() => navigate(`/app/invoices/${row.id}/eway`)} title={row.eway_bill_no ? `E-way bill ${row.eway_bill_no}` : row.eway_filing ? "E-way bill: look it up" : "E-way bill"} data-testid="inv-eway"><Truck className={`h-4 w-4 ${row.eway_filing ? "text-red-600" : row.eway_bill_no ? "text-emerald-600" : "text-slate-500"}`} /></Button>
                        <Button size="icon" variant="ghost" className="h-7 w-7" onClick={() => del(row)} title="Delete"><Trash2 className="h-4 w-4 text-red-600" /></Button>
                      </Td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Dialog open={previewOpen} onOpenChange={(v) => { if (!v) closePreview(); }}>
        <DialogContent className="rounded-sm max-w-5xl p-0 overflow-hidden" data-testid="pdf-preview-dialog">
          <DialogHeader className="px-5 py-3 border-b border-slate-200">
            <DialogTitle className="font-display flex flex-wrap items-center justify-between gap-2 pr-9">
              <span>{previewRow?.code} — PDF preview</span>
              <span className="flex gap-2">
                <Button size="sm" variant="outline" className="rounded-sm" onClick={() => previewRow && downloadPdf(previewRow)}><DLIcon className="h-4 w-4 mr-1" /> Download</Button>
                <Button size="sm" variant="outline" className="rounded-sm" onClick={() => previewRow && emailRow(previewRow)}><Mail className="h-4 w-4 mr-1" /> Email</Button>
              </span>
            </DialogTitle>
          </DialogHeader>
          <div className="bg-slate-100 h-[70dvh] sm:h-[78vh]">
            {previewUrl ? <PdfFrame src={previewUrl} /> : (
              <div className="flex items-center justify-center h-full text-slate-500 text-sm">Loading...</div>
            )}
          </div>
        </DialogContent>
      </Dialog>
      {emailDialog}
    </div>
  );
}
