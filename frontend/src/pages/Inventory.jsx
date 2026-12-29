import { useEffect, useState } from "react";
import api from "@/lib/api";
import { qty } from "@/lib/currency";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectTrigger, SelectValue, SelectContent, SelectItem } from "@/components/ui/select";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "@/components/ui/dialog";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { PageHeader, Card, Th, Td, Empty, fmtDate } from "@/components/erp/Primitives";
import { Plus, Edit, Trash2, ArrowDownToLine, ArrowUpFromLine, RefreshCw, Sparkles, Loader2, QrCode, ArrowLeftRight, MapPin, Search } from "lucide-react";
import QRView from "@/components/erp/QRView";
import MaterialStates from "@/components/erp/MaterialStates";
import { ItemLedgerPanel } from "@/components/erp/ItemLedgerPanel";
import { toast } from "sonner";
import { useUrlSearch } from "@/lib/useUrlSearch";
import { matchesSearch } from "@/lib/listTools";

export default function Inventory() {
  const [tab, setTab] = useState("items");
  const [qrItem, setQrItem] = useState(null);
  const [items, setItems] = useState([]);
  const [moves, setMoves] = useState([]);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [form, setForm] = useState({ uom: "pcs", gst_rate: 18, category: "raw" });
  const [moveOpen, setMoveOpen] = useState(false);
  const [moveForm, setMoveForm] = useState({ type: "in", qty: 0 });
  const [locations, setLocations] = useState([]);
  const [locFilter, setLocFilter] = useState("All");
  const [transferOpen, setTransferOpen] = useState(false);
  const [transferForm, setTransferForm] = useState({ item_id: "", item_name: "", from_location: "", to_location: "", qty: 0, notes: "" });
  const [adjOpen, setAdjOpen] = useState(false);
  const [adjForm, setAdjForm] = useState({ item_id: "", item_name: "", adj_type: "add", qty: 0, reason: "Physical Count Correction", at_price: 0, location: "", notes: "" });
  const [adjustments, setAdjustments] = useState([]);
  const [adjReasons, setAdjReasons] = useState([]);
  const [scanOpen, setScanOpen] = useState(false);
  const [scanLoading, setScanLoading] = useState(false);
  const [scanResult, setScanResult] = useState(null);
  const [itemSearch, setItemSearch] = useState("");
  const [lowOnly, setLowOnly] = useState(false);
  useUrlSearch(({ q, show }) => { setItemSearch(q); setLowOnly(show === "low"); setLocFilter("All"); });
  const [selectedItemId, setSelectedItemId] = useState(null);
  const [itemRefresh, setItemRefresh] = useState(0);

  const load = async () => {
    const [a, b, l, adj, rs] = await Promise.all([
      api.get("/inventory/items"), api.get("/inventory/movements"),
      api.get("/inventory/locations").catch(() => ({ data: { locations: [] } })),
      api.get("/inventory/adjustments").catch(() => ({ data: [] })),
      api.get("/inventory/adjustment-reasons").catch(() => ({ data: { reasons: [] } })),
    ]);
    setItems(a.data); setMoves(b.data); setLocations(l.data?.locations || []);
    setAdjustments(Array.isArray(adj.data) ? adj.data : []);
    setAdjReasons(rs.data?.reasons || []);
  };
  useEffect(() => { load(); }, []);

  const openAdj = (it) => {
    setAdjForm({ item_id: it.id, item_name: it.name, adj_type: "add", qty: 0,
                 reason: "Physical Count Correction", at_price: it.unit_cost || 0, location: "", notes: "" });
    setAdjOpen(true);
  };
  const saveAdj = async () => {
    try {
      await api.post("/inventory/adjustments", { ...adjForm, qty: Number(adjForm.qty), at_price: Number(adjForm.at_price) });
      toast.success("Stock adjusted"); setAdjOpen(false); await load(); setItemRefresh(r => r + 1);
    } catch (e) { toast.error(e?.response?.data?.detail || "Adjustment failed"); }
  };
  const delAdj = async (a) => {
    if (!window.confirm(`Delete adjustment ${a.code}? Stock will be restored (undo).`)) return;
    try { await api.delete(`/inventory/adjustments/${a.id}`); toast.success("Adjustment reversed"); await load(); setItemRefresh(r => r + 1); }
    catch (e) { toast.error(e?.response?.data?.detail || "Failed"); }
  };

  const openTransfer = (it) => {
    const byLoc = it.qty_by_location || {};
    const from = locations.find(l => Number(byLoc[l] || 0) > 0) || locations[0] || "";
    const to = locations.find(l => l !== from) || "";
    setTransferForm({ item_id: it.id, item_name: it.name, from_location: from, to_location: to, qty: 0, notes: "" });
    setTransferOpen(true);
  };
  const saveTransfer = async () => {
    try {
      await api.post("/inventory/transfer", { ...transferForm, qty: Number(transferForm.qty) });
      toast.success("Stock transferred"); setTransferOpen(false); await load(); setItemRefresh(r => r + 1);
    } catch (e) { toast.error(e?.response?.data?.detail || "Transfer failed"); }
  };
  const locTotal = (loc) => items.reduce((s, it) => s + Number((it.qty_by_location || {})[loc] || 0), 0);
  const visibleItems = locFilter === "All" ? items : items.filter(it => Number((it.qty_by_location || {})[locFilter] || 0) !== 0);
  const isLow = (it) => Number(it.reorder_level) > 0 && Number(it.qty_on_hand) <= Number(it.reorder_level);   // same rule as the dashboard
  const lowCount = visibleItems.filter(isLow).length;
  const searchedItems = visibleItems.filter(it => (!lowOnly || isLow(it)) && matchesSearch(`${it.name} ${it.sku} ${it.hsn || ""}`, itemSearch));

  const setF = (k, v) => setForm(p => ({ ...p, [k]: v }));
  const openEdit = (it) => { setEditing(it); setForm(it); setOpen(true); };
  const save = async () => {
    try {
      if (editing) await api.put(`/inventory/items/${editing.id}`, form);
      else await api.post("/inventory/items", form);
      toast.success(editing ? "Updated" : "Created");
      setOpen(false); await load(); setItemRefresh(r => r + 1);
    } catch (e) { toast.error(e?.response?.data?.detail || "Failed"); }
  };
  const del = async (it) => {
    if (!window.confirm("Delete this item?")) return;
    try {
      await api.delete(`/inventory/items/${it.id}`);
      toast.success("Deleted");
      if (selectedItemId === it.id) setSelectedItemId(null);
      load();
    } catch (e) { toast.error(e?.response?.data?.detail || "Failed"); }
  };
  const openMove = (it, type) => { setMoveForm({ type, qty: 0, item_id: it.id, item_sku: it.sku, item_name: it.name }); setMoveOpen(true); };
  const saveMove = async () => {
    try {
      await api.post("/inventory/movements", { ...moveForm, qty: Number(moveForm.qty) });
      toast.success("Stock updated"); setMoveOpen(false); await load(); setItemRefresh(r => r + 1);
    } catch (e) { toast.error(e?.response?.data?.detail || "Failed"); }
  };

  const fileToB64 = (file) => new Promise((res, rej) => {
    const r = new FileReader();
    r.onload = () => res(r.result);
    r.onerror = rej;
    r.readAsDataURL(file);
  });
  const onScanFile = async (e) => {
    const f = e.target.files?.[0]; if (!f) return;
    setScanLoading(true); setScanResult(null);
    try {
      const b64 = await fileToB64(f);
      const r = await api.post("/inventory/scan-bill", { image_base64: b64, mime: f.type });
      setScanResult(r.data.extracted);
      toast.success("Bill extracted — review below");
    } catch (e) { toast.error(e?.response?.data?.detail || "Scan failed"); }
    finally { setScanLoading(false); }
  };

  const addScannedToStock = async () => {
    if (!scanResult?.items?.length) { toast.error("No items in scan"); return; }
    let added = 0;
    for (const li of scanResult.items) {
      const desc = (li.description || "").trim();
      if (!desc) continue;
      let existing = items.find(i => i.name.toLowerCase() === desc.toLowerCase());
      if (!existing) {
        try {
          const sku = `AUTO-${Date.now().toString(36).toUpperCase()}-${added}`;
          const created = await api.post("/inventory/items", {
            sku, name: desc, uom: li.uom || "pcs", unit_cost: Number(li.rate) || 0,
            hsn: li.hsn || "", gst_rate: Number(li.gst_rate) || 18, qty_on_hand: 0, qty_in_process: 0, reorder_level: 0, category: "raw"
          });
          existing = created.data;
        } catch (e) { continue; }
      }
      try {
        await api.post("/inventory/movements", { item_id: existing.id, item_sku: existing.sku, item_name: existing.name, type: "in", qty: Number(li.qty) || 0, ref: scanResult.bill_number || "AI-SCAN", notes: `From supplier ${scanResult.supplier_name || ""}` });
        added++;
      } catch {}
    }
    toast.success(`Added ${added} items to stock`);
    setScanOpen(false); setScanResult(null); await load(); setItemRefresh(r => r + 1);
  };

  return (
    <div data-testid="inventory-page">
      <PageHeader
        overline="Materials"
        title="Inventory"
        subtitle="Stock in/out/adjust, in-process tracking, and AI-powered bill scanning."
        actions={
          <>
            <Button variant="outline" className="rounded-sm border-slate-300" onClick={() => setScanOpen(true)} data-testid="scan-bill-button">
              <Sparkles className="h-4 w-4 mr-1 text-red-600" /> Scan bill (AI)
            </Button>
            <Button onClick={() => { setEditing(null); setForm({ uom: "pcs", gst_rate: 18, category: "raw" }); setOpen(true); }} className="rounded-sm bg-red-600 hover:bg-red-700" data-testid="new-item-button">
              <Plus className="h-4 w-4 mr-1" /> New Item
            </Button>
          </>
        }
      />

      <Tabs value={tab} onValueChange={setTab}>
       <TabsList className="mb-4">
          <TabsTrigger value="items" className="rounded-sm" data-testid="tab-items">Items</TabsTrigger>
          <TabsTrigger value="moves" className="rounded-sm" data-testid="tab-movements">Movements</TabsTrigger>
          <TabsTrigger value="adjustments" className="rounded-sm" data-testid="tab-adjustments">Adjustments</TabsTrigger>
          <TabsTrigger value="material_states" className="rounded-sm" data-testid="tab-material-states">Material States</TabsTrigger>
        </TabsList>

        <TabsContent value="items">
          {locations.length > 0 && (
            <div className="flex items-center gap-1.5 flex-wrap mb-3">
              <span className="text-[10px] uppercase tracking-wider text-slate-400 font-semibold inline-flex items-center gap-1"><MapPin className="w-3 h-3" /> Location</span>
              <button onClick={() => setLocFilter("All")} className={`px-2.5 py-1 text-xs rounded-sm font-medium border ${locFilter === "All" ? "bg-red-600 text-white border-red-600" : "bg-white text-slate-600 border-slate-200 hover:bg-slate-50"}`}>All</button>
              {locations.map(l => (
                <button key={l} onClick={() => setLocFilter(l)} className={`px-2.5 py-1 text-xs rounded-sm font-medium border ${locFilter === l ? "bg-red-600 text-white border-red-600" : "bg-white text-slate-600 border-slate-200 hover:bg-slate-50"}`}>{l} <span className="opacity-60">· {locTotal(l)}</span></button>
              ))}
            </div>
          )}
          <div className="grid grid-cols-1 lg:grid-cols-[340px_minmax(0,1fr)] gap-4 items-start">
            <Card className="overflow-hidden">
              <div className="p-3 border-b border-slate-200">
                <div className="relative">
                  <Search className="h-3.5 w-3.5 text-slate-400 absolute left-2.5 top-2.5" />
                  <Input
                    placeholder="Search SKU or name…"
                    value={itemSearch}
                    onChange={(e) => setItemSearch(e.target.value)}
                    className="rounded-sm border-slate-300 pl-8 h-8 text-sm"
                    data-testid="items-search"
                  />
                </div>
                <label className="mt-2 flex items-center gap-2 text-sm text-slate-700 cursor-pointer">
                  <input type="checkbox" checked={lowOnly} onChange={(e) => setLowOnly(e.target.checked)} data-testid="items-low" />
                  Low stock only <span className="text-slate-500 tabular-nums">({lowCount})</span>
                </label>
              </div>
              <div className="max-h-[70vh] overflow-y-auto">
                {searchedItems.length === 0 ? (
                  <Empty label="No items found." />
                ) : (
                  searchedItems.map((it) => (
                    <div
                      key={it.id}
                      onClick={() => setSelectedItemId(it.id)}
                      className={`px-3 py-2.5 border-b border-slate-100 cursor-pointer ${selectedItemId === it.id ? "bg-red-50 border-l-2 border-l-red-600" : "hover:bg-slate-50"}`}
                      data-testid={`item-row-${it.id}`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="min-w-0">
                          <div className="text-sm font-medium text-slate-900 truncate">{it.name}</div>
                          <div className="text-xs text-slate-500 font-mono-tech truncate">{it.sku}</div>
                        </div>
                        <span className={`font-mono-tech text-xs shrink-0 ${isLow(it) ? "text-red-700 font-semibold" : "text-slate-600"}`}>{qty(it.qty_on_hand)} {it.uom}</span>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </Card>

            <Card className="p-5 min-h-[400px]">
              <ItemLedgerPanel
                key={itemRefresh}
                itemId={selectedItemId}
                onStockIn={(it) => openMove(it, "in")}
                onStockOut={(it) => openMove(it, "out")}
                onTransfer={openTransfer}
                onAdjust={openAdj}
                onQr={(it) => setQrItem({ entity: "inventory", id: it.id, code: it.sku, label: it.name })}
                onEdit={openEdit}
                onDelete={del}
              />
            </Card>
          </div>
        </TabsContent>

        <TabsContent value="moves">
          <Card>
            {moves.length === 0 ? <Empty label="No movements yet." /> : (
              <table className="erp-stack w-full">
                <thead><tr><Th>Date</Th><Th>Item</Th><Th>Type</Th><Th>Qty</Th><Th>Location</Th><Th>Ref</Th><Th>By</Th><Th>Notes</Th></tr></thead>
                <tbody>
                  {moves.map(m => (
                    <tr key={m.id}>
                      <Td>{fmtDate(m.created_at)}</Td>
                      <Td>{m.item_name} <span className="text-xs text-slate-500 font-mono-tech">({m.item_sku})</span></Td>
                      <Td className="uppercase text-xs font-semibold">{m.type}</Td>
                      <Td><span className="font-mono-tech">{qty(m.qty)}</span></Td>
                      <Td className="text-xs">{m.type === "transfer" ? `${m.location} → ${m.to_location}` : (m.location || "—")}</Td>
                      <Td className="font-mono-tech text-xs">{m.ref || "—"}</Td>
                      <Td>{m.by_user}</Td>
                      <Td className="text-slate-500">{m.notes}</Td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
        </TabsContent>
        <TabsContent value="adjustments">
          <Card>
            {adjustments.length === 0 ? <Empty label="No stock adjustments yet. Use the adjust (↻) action on an item." /> : (
              <div className="overflow-x-auto">
                <table className="w-full">
                  <thead><tr><Th>Code</Th><Th>Date</Th><Th>Item</Th><Th>Type</Th><Th>Qty</Th><Th>Reason</Th><Th>Value</Th><Th>Before → After</Th><Th>By</Th><Th className="text-right">Actions</Th></tr></thead>
                  <tbody>
                    {adjustments.map(a => (
                      <tr key={a.id} className="hover:bg-slate-50">
                        <Td><span className="font-mono-tech text-xs">{a.code}</span></Td>
                        <Td>{a.date}</Td>
                        <Td>{a.item_name} <span className="text-xs text-slate-500 font-mono-tech">({a.item_sku})</span></Td>
                        <Td><span className={`uppercase text-xs font-semibold ${a.adj_type === "add" ? "text-emerald-700" : "text-red-700"}`}>{a.adj_type === "add" ? "+ Add" : "− Reduce"}</span></Td>
                        <Td><span className="font-mono-tech">{qty(a.qty)}</span></Td>
                        <Td className="text-xs">{a.reason}</Td>
                        <Td className="font-mono-tech text-xs">{a.value ? `₹${a.value}` : "—"}</Td>
                        <Td className="font-mono-tech text-xs">{a.qty_before} → {a.qty_after}</Td>
                        <Td>{a.by_user}</Td>
                        <Td className="text-right">
                          <Button size="icon" variant="ghost" className="h-8 w-8" onClick={() => delAdj(a)} title="Delete (reverses stock)"><Trash2 className="h-4 w-4 text-red-600" /></Button>
                        </Td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </TabsContent>
        <TabsContent value="material_states">
          <MaterialStates />
        </TabsContent>
      </Tabs>

      {/* Stock adjustment dialog */}
      <Dialog open={adjOpen} onOpenChange={setAdjOpen}>
        <DialogContent className="rounded-sm max-w-md">
          <DialogHeader><DialogTitle className="font-display">Adjust Stock — {adjForm.item_name}</DialogTitle></DialogHeader>
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <Field label="Type">
                <Select value={adjForm.adj_type} onValueChange={v => setAdjForm({ ...adjForm, adj_type: v })}>
                  <SelectTrigger className="rounded-sm"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="add">Add stock (+)</SelectItem>
                    <SelectItem value="reduce">Reduce stock (−)</SelectItem>
                  </SelectContent>
                </Select>
              </Field>
              <Field label="Quantity *"><Input type="number" value={adjForm.qty} onChange={e => setAdjForm({ ...adjForm, qty: e.target.value })} data-testid="adj-qty" /></Field>
            </div>
            <Field label="Reason *">
              <Select value={adjForm.reason} onValueChange={v => setAdjForm({ ...adjForm, reason: v })}>
                <SelectTrigger className="rounded-sm"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {(adjReasons.length ? adjReasons : ["Opening Stock", "Physical Count Correction", "Damaged", "Other"]).map(r => (
                    <SelectItem key={r} value={r}>{r}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="At price (₹/unit)"><Input type="number" value={adjForm.at_price} onChange={e => setAdjForm({ ...adjForm, at_price: e.target.value })} /></Field>
              <Field label="Location">
                <Select value={adjForm.location || "none"} onValueChange={v => setAdjForm({ ...adjForm, location: v === "none" ? "" : v })}>
                  <SelectTrigger className="rounded-sm"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="none">— (overall)</SelectItem>
                    {locations.map(l => <SelectItem key={l} value={l}>{l}</SelectItem>)}
                  </SelectContent>
                </Select>
              </Field>
            </div>
            <Field label="Notes"><Textarea rows={2} value={adjForm.notes} onChange={e => setAdjForm({ ...adjForm, notes: e.target.value })} className="rounded-sm" /></Field>
          </div>
          <DialogFooter>
            <Button variant="outline" className="rounded-sm" onClick={() => setAdjOpen(false)}>Cancel</Button>
            <Button onClick={saveAdj} className="rounded-sm bg-red-600 hover:bg-red-700" data-testid="save-adjustment">Adjust</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Item dialog */}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="rounded-sm max-w-2xl">
          <DialogHeader><DialogTitle className="font-display">{editing ? "Edit" : "New"} Item</DialogTitle></DialogHeader>
          <div className="grid grid-cols-2 gap-4">
            <Field label="SKU *"><Input value={form.sku || ""} onChange={e=>setF("sku", e.target.value)} data-testid="item-sku" /></Field>
            <Field label="Name *"><Input value={form.name || ""} onChange={e=>setF("name", e.target.value)} data-testid="item-name" /></Field>
            <Field label="Category">
              <Select value={form.category || "raw"} onValueChange={v=>setF("category", v)}>
                <SelectTrigger className="rounded-sm"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="raw">Raw Material</SelectItem>
                  <SelectItem value="wip">Work in Progress</SelectItem>
                  <SelectItem value="finished">Finished Goods</SelectItem>
                  <SelectItem value="tool">Tool</SelectItem>
                  <SelectItem value="consumable">Consumable</SelectItem>
                </SelectContent>
              </Select>
            </Field>
            <Field label="UOM (base)"><Input value={form.uom || "pcs"} onChange={e=>setF("uom", e.target.value)} /></Field>
            <Field label="Secondary Unit"><Input value={form.secondary_unit || ""} onChange={e=>setF("secondary_unit", e.target.value)} placeholder="e.g. Box" /></Field>
            <Field label={`Conversion (1 ${form.secondary_unit || "sec"} = ? ${form.uom || "base"})`}><Input type="number" value={form.conversion_factor ?? 0} onChange={e=>setF("conversion_factor", Number(e.target.value))} /></Field>
            <Field label="Qty on Hand"><Input type="number" value={form.qty_on_hand ?? 0} onChange={e=>setF("qty_on_hand", Number(e.target.value))} /></Field>
            <Field label="Reorder Level"><Input type="number" value={form.reorder_level ?? 0} onChange={e=>setF("reorder_level", Number(e.target.value))} /></Field>
            <Field label="Unit Cost (₹)"><Input type="number" value={form.unit_cost ?? 0} onChange={e=>setF("unit_cost", Number(e.target.value))} /></Field>
            <Field label="Sale Price (₹)"><Input type="number" value={form.sale_price ?? 0} onChange={e=>setF("sale_price", Number(e.target.value))} data-testid="item-sale-price" /></Field>
            <Field label="Purchase Price (₹)"><Input type="number" value={form.purchase_price ?? 0} onChange={e=>setF("purchase_price", Number(e.target.value))} data-testid="item-purchase-price" /></Field>
            <Field label="GST %"><Input type="number" value={form.gst_rate ?? 18} onChange={e=>setF("gst_rate", Number(e.target.value))} /></Field>
            <Field label="HSN"><Input value={form.hsn || ""} onChange={e=>setF("hsn", e.target.value)} /></Field>
            <Field label="Location"><Input value={form.location || ""} onChange={e=>setF("location", e.target.value)} /></Field>
          </div>
          <DialogFooter>
            <Button variant="outline" className="rounded-sm" onClick={() => setOpen(false)}>Cancel</Button>
            <Button onClick={save} className="rounded-sm bg-red-600 hover:bg-red-700" data-testid="save-item-button">Save</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Movement dialog */}
      <Dialog open={moveOpen} onOpenChange={setMoveOpen}>
        <DialogContent className="rounded-sm max-w-md">
          <DialogHeader><DialogTitle className="font-display capitalize">{moveForm.type} — {moveForm.item_name}</DialogTitle></DialogHeader>
          <div className="space-y-3">
            <Field label="Type">
              <Select value={moveForm.type} onValueChange={v=>setMoveForm(p=>({...p, type:v}))}>
                <SelectTrigger className="rounded-sm"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="in">Stock In</SelectItem>
                  <SelectItem value="out">Stock Out</SelectItem>
                  <SelectItem value="adjust">Adjust (set qty)</SelectItem>
                  <SelectItem value="in_process">Move to In-Process</SelectItem>
                </SelectContent>
              </Select>
            </Field>
            {locations.length > 0 && (
              <Field label="Location">
                <Select value={moveForm.location || ""} onValueChange={v=>setMoveForm(p=>({...p, location: v}))}>
                  <SelectTrigger className="rounded-sm"><SelectValue placeholder="(no specific location)" /></SelectTrigger>
                  <SelectContent>{locations.map(l => <SelectItem key={l} value={l}>{l}</SelectItem>)}</SelectContent>
                </Select>
              </Field>
            )}
            <Field label="Quantity"><Input type="number" value={moveForm.qty} onChange={e=>setMoveForm(p=>({...p, qty: e.target.value}))} data-testid="move-qty" /></Field>
            <Field label="Reference"><Input value={moveForm.ref || ""} onChange={e=>setMoveForm(p=>({...p, ref: e.target.value}))} /></Field>
            <Field label="Notes"><Textarea value={moveForm.notes || ""} onChange={e=>setMoveForm(p=>({...p, notes: e.target.value}))} rows={2} /></Field>
          </div>
          <DialogFooter>
            <Button variant="outline" className="rounded-sm" onClick={() => setMoveOpen(false)}>Cancel</Button>
            <Button onClick={saveMove} className="rounded-sm bg-red-600 hover:bg-red-700" data-testid="save-move-button">Save</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Transfer between locations */}
      <Dialog open={transferOpen} onOpenChange={setTransferOpen}>
        <DialogContent className="rounded-sm max-w-md">
          <DialogHeader><DialogTitle className="font-display"><ArrowLeftRight className="inline h-4 w-4 mr-1 text-blue-600" /> Transfer — {transferForm.item_name}</DialogTitle></DialogHeader>
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <Field label="From">
                <Select value={transferForm.from_location} onValueChange={v=>setTransferForm(p=>({...p, from_location: v}))}>
                  <SelectTrigger className="rounded-sm"><SelectValue /></SelectTrigger>
                  <SelectContent>{locations.map(l => <SelectItem key={l} value={l}>{l}</SelectItem>)}</SelectContent>
                </Select>
              </Field>
              <Field label="To">
                <Select value={transferForm.to_location} onValueChange={v=>setTransferForm(p=>({...p, to_location: v}))}>
                  <SelectTrigger className="rounded-sm"><SelectValue /></SelectTrigger>
                  <SelectContent>{locations.filter(l => l !== transferForm.from_location).map(l => <SelectItem key={l} value={l}>{l}</SelectItem>)}</SelectContent>
                </Select>
              </Field>
            </div>
            <Field label="Quantity"><Input type="number" value={transferForm.qty} onChange={e=>setTransferForm(p=>({...p, qty: e.target.value}))} /></Field>
            <Field label="Notes"><Textarea value={transferForm.notes || ""} onChange={e=>setTransferForm(p=>({...p, notes: e.target.value}))} rows={2} /></Field>
          </div>
          <DialogFooter>
            <Button variant="outline" className="rounded-sm" onClick={() => setTransferOpen(false)}>Cancel</Button>
            <Button onClick={saveTransfer} className="rounded-sm bg-red-600 hover:bg-red-700">Transfer</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Bill scan dialog */}
      <Dialog open={scanOpen} onOpenChange={setScanOpen}>
        <DialogContent className="rounded-sm max-w-3xl">
          <DialogHeader><DialogTitle className="font-display"><Sparkles className="inline h-4 w-4 mr-1 text-red-600" /> AI Bill Scanner</DialogTitle></DialogHeader>
          <p className="text-sm text-slate-600">Upload a photo / scan of a supplier purchase bill. Claude will extract supplier, items, qty, rate, GST and totals. Review and confirm to add stock.</p>
          <div className="border-2 border-dashed border-slate-300 rounded-sm p-6 text-center">
            <input type="file" accept="image/png,image/jpeg,image/webp" onChange={onScanFile} className="hidden" id="bill-file" data-testid="bill-scan-input" />
            <label htmlFor="bill-file" className="cursor-pointer text-sm text-red-600 hover:underline">
              {scanLoading ? <span className="inline-flex items-center"><Loader2 className="h-4 w-4 mr-1 animate-spin" /> Extracting...</span> : "Click to upload bill image"}
            </label>
          </div>
          {scanResult && (
            <div className="border border-slate-200 p-4 max-h-72 overflow-auto text-sm">
              <div className="grid grid-cols-2 gap-3 mb-3">
                <div><div className="text-xs uppercase tracking-wider text-slate-500">Supplier</div><div>{scanResult.supplier_name || "—"}</div></div>
                <div><div className="text-xs uppercase tracking-wider text-slate-500">Bill #</div><div className="font-mono-tech">{scanResult.bill_number || "—"}</div></div>
                <div><div className="text-xs uppercase tracking-wider text-slate-500">Date</div><div>{scanResult.bill_date || "—"}</div></div>
                <div><div className="text-xs uppercase tracking-wider text-slate-500">Total</div><div className="font-mono-tech">₹{scanResult.total || 0}</div></div>
              </div>
              <table className="w-full text-xs">
                <thead><tr><Th>Item</Th><Th>HSN</Th><Th>Qty</Th><Th>Rate</Th><Th>GST%</Th></tr></thead>
                <tbody>
                  {(scanResult.items || []).map((l, i) => (
                    <tr key={i}><Td>{l.description}</Td><Td>{l.hsn}</Td><Td>{l.qty} {l.uom}</Td><Td>₹{l.rate}</Td><Td>{l.gst_rate}%</Td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <DialogFooter>
            <Button variant="outline" className="rounded-sm" onClick={() => { setScanOpen(false); setScanResult(null); }}>Cancel</Button>
            {scanResult && <Button onClick={addScannedToStock} className="rounded-sm bg-red-600 hover:bg-red-700" data-testid="confirm-scan-add">Confirm & Add to Stock</Button>}
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <QRView item={qrItem} onClose={() => setQrItem(null)} />
    </div>
  );
}

const Field = ({ label, children }) => (
  <div>
    <Label className="text-xs uppercase tracking-wider text-slate-600">{label}</Label>
    <div className="mt-1.5">{children}</div>
  </div>
);
