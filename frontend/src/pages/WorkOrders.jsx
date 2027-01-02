import { useEffect, useState } from "react";
import api from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter,
} from "@/components/ui/dialog";
import { Plus, Factory, Pencil, Trash2, Route, QrCode } from "lucide-react";
import StatusBadge from "@/components/erp/StatusBadge";
import RoutingPanel from "@/components/erp/RoutingPanel";
import QRView from "@/components/erp/QRView";
import { PageHeader, Td, Th, fmtDate } from "@/components/erp/Primitives";
import { ListBar, ListFoot, SortTh, useListTools } from "@/components/erp/ListTools";
import { daysBetween, todayISO } from "@/lib/dates";

const STATUSES   = ["planned", "in_progress", "qc", "completed", "on_hold", "cancelled"];
const PRIORITIES = ["low", "medium", "high"];

// Late = past its due date and not finished. The dashboard's Delayed Jobs tile uses the same rule.
const lateDays = (wo) => (wo.due_date && !["completed", "cancelled"].includes(wo.status) ? Math.max(0, daysBetween(wo.due_date.slice(0, 10), todayISO())) : 0);
const PRIORITY_RANK = { high: 1, medium: 2, low: 3 };
const customerOf = (wo) => wo.customer_name || wo.customer || "";
const productOf = (wo) => wo.product || wo.part_name || wo.item_name || "";

const emptyForm = {
  customer_name: "",
  part_name: "",
  part_number: "",
  po_ref: "",
  qty: 1,
  due_date: "",
  priority: "medium",
  status: "planned",
  notes: "",
};

export default function WorkOrders() {
  const [list, setList]         = useState([]);
  const [loading, setLoading]   = useState(true);
  const [open, setOpen]         = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [form, setForm]         = useState(emptyForm);
  const [saving, setSaving]     = useState(false);
  const [error, setError]       = useState("");
  const [customers, setCustomers] = useState([]);
  const [parts, setParts]         = useState([]);
  const [routingWO, setRoutingWO] = useState(null);
  const [qrItem, setQrItem] = useState(null);

  const refresh = async () => {
    setLoading(true);
    try {
      const r = await api.get("/work-orders");
      setList(Array.isArray(r.data) ? r.data : []);
    } catch (e) {
      console.warn("WO list fetch failed:", e?.message);
      setList([]);
    }
    setLoading(false);
  };

  useEffect(() => {
    refresh();
    api.get("/customers", { silent: true })
      .then((r) => setCustomers(Array.isArray(r.data) ? r.data : []))
      .catch(() => {});
    api.get("/parts", { silent: true })
      .then((r) => setParts(Array.isArray(r.data) ? r.data : []))
      .catch(() => {});
  }, []);

  const change = (k, v) => setForm((f) => ({ ...f, [k]: v }));

  const openNew = () => {
    setEditingId(null);
    setForm(emptyForm);
    setError("");
    setOpen(true);
  };

  const openEdit = (wo) => {
    setEditingId(wo._id || wo.id);
    setForm({
      customer_name: wo.customer_name || wo.customer || "",
      part_name: wo.product || wo.part_name || wo.item_name || "",
      part_number: wo.part_number || "",
      po_ref: wo.po_ref || "",
      qty: wo.qty || wo.quantity || 1,
      due_date: wo.due_date || "",
      priority: wo.priority || "medium",
      status: wo.status || "planned",
      notes: wo.notes || "",
    });
    setError("");
    setOpen(true);
  };

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    if (!form.customer_name.trim()) { setError("Customer name is required."); return; }
    if (!form.part_name.trim())     { setError("Part name is required.");     return; }
    if (!form.qty || form.qty < 1)  { setError("Quantity must be at least 1."); return; }

    setSaving(true);
    try {
      const payload = {
        product: form.part_name.trim(),
        customer_id: customers.find((c) => String(c.name || "").trim().toLowerCase() === form.customer_name.trim().toLowerCase())?.id || "",
        customer_name: form.customer_name.trim(),
        customer: form.customer_name.trim(),
        part_name: form.part_name.trim(),
        part_number: form.part_number.trim(),
        po_ref: form.po_ref.trim(),
        item_name: form.part_name.trim(),
        qty: parseInt(form.qty, 10) || 1,
        quantity: parseInt(form.qty, 10) || 1,
        due_date: form.due_date || null,
        priority: form.priority,
        status: form.status,
        notes: form.notes.trim(),
      };
      if (editingId) {
        await api.put(`/work-orders/${editingId}`, payload);
      } else {
        await api.post("/work-orders", payload);
      }
      setOpen(false);
      setEditingId(null);
      setForm(emptyForm);
      refresh();
    } catch (e) {
      const msg =
        e?.response?.data?.detail ||
        e?.response?.data?.message ||
        e?.message ||
        "Failed to save work order";
      setError(typeof msg === "string" ? msg : JSON.stringify(msg));
    }
    setSaving(false);
  };

  const del = async (wo) => {
    if (!window.confirm(`Delete work order ${wo.wo_no || wo.code || wo.id}?`)) return;
    try {
      await api.delete(`/work-orders/${wo._id || wo.id}`);
      refresh();
    } catch (e) {
      alert(e?.response?.data?.detail || "Delete failed");
    }
  };

  const view = useListTools("work-orders", list, {
    text: (wo) => `${wo.code} ${customerOf(wo)} ${productOf(wo)} ${wo.part_number || ""} ${wo.po_ref || ""} ${wo.notes || ""}`,
    status: (wo) => wo.status || "planned", date: (wo) => wo.due_date, sort: "due",
    quick: [{ key: "open", label: "Open", test: (wo) => !["completed", "cancelled"].includes(wo.status) }, { key: "late", label: "Late", test: (wo) => lateDays(wo) > 0 }],
    sorts: { code: (wo) => wo.code, customer: customerOf, part: productOf, qty: (wo) => Number(wo.qty) || 0, due: (wo) => wo.due_date, priority: (wo) => PRIORITY_RANK[wo.priority] || 2 },
    csv: [
      { label: "WO", value: (wo) => wo.code }, { label: "Customer", value: customerOf }, { label: "Part", value: productOf }, { label: "Part number", value: (wo) => wo.part_number || "" },
      { label: "Qty", value: (wo) => Number(wo.qty) || 0 }, { label: "Due", value: (wo) => (wo.due_date || "").slice(0, 10) }, { label: "Days late", value: lateDays },
      { label: "Priority", value: (wo) => wo.priority || "" }, { label: "Status", value: (wo) => wo.status || "" }, { label: "Notes", value: (wo) => wo.notes || "" },
    ],
  });

  const safeCustomers = customers.filter((c) => c && (c.name || c.customer_name));
  const safeParts     = parts.filter((p) => p && (p.name || p.part_name || p.part_number));

  return (
    <div className="space-y-4 p-2 md:p-4">
      <PageHeader
        overline="Production"
        title="Work Orders"
        subtitle="Plan and track production runs. Each WO can have multiple job cards & QC reports."
        actions={<Button onClick={openNew} className="rounded-sm bg-red-600 hover:bg-red-700 text-white" data-testid="work-orders-new"><Plus className="w-4 h-4" /> New</Button>}
      />

      {list.length > 0 && <ListBar list={view} placeholder="Search WO, customer or part…" />}
      <Card>
        <CardContent className="p-0">
          {loading ? (
            <div className="text-center py-12 text-slate-400 text-sm">Loading…</div>
          ) : view.found.length === 0 ? (
            <div className="text-center py-12 text-slate-500 text-sm">{list.length ? "Nothing matches. Clear the search or pick another status." : "No records yet."}</div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm erp-stack">
                <thead>
                  <tr>
                    <SortTh list={view} by="code">WO #</SortTh>
                    <SortTh list={view} by="customer">Customer</SortTh>
                    <SortTh list={view} by="part">Part</SortTh>
                    <SortTh list={view} by="qty" className="text-right">Qty</SortTh>
                    <SortTh list={view} by="due">Due</SortTh>
                    <SortTh list={view} by="priority">Priority</SortTh>
                    <Th>Status</Th>
                    <Th className="text-right">Actions</Th>
                  </tr>
                </thead>
                <tbody>
                  {view.page.map((wo, i) => (
                    <tr key={wo._id || wo.id || i} className="hover:bg-slate-50">
                      <Td className="font-medium">{wo.wo_no || wo.code || wo.number || "—"}</Td>
                      <Td>{customerOf(wo) || "—"}</Td>
                      <Td>
                        <div className="text-slate-700">{productOf(wo) || "—"}</div>
                        {wo.part_number && <div className="text-xs text-slate-500">{wo.part_number}</div>}
                      </Td>
                      <Td className="text-right">{wo.qty || wo.quantity || 0}</Td>
                      <Td>
                        <div className="whitespace-nowrap">{fmtDate(wo.due_date)}</div>
                        {lateDays(wo) > 0 && <div className="text-xs font-medium text-red-700" data-testid={`wo-late-${wo.id}`}>{lateDays(wo)} {lateDays(wo) === 1 ? "day" : "days"} late</div>}
                      </Td>
                      <Td className={wo.priority === "high" ? "font-semibold text-red-700" : "text-slate-600"}>{(wo.priority || "medium").replace(/^./, (c) => c.toUpperCase())}</Td>
                      <Td><StatusBadge status={wo.status || "planned"} /></Td>
                      <Td className="text-right whitespace-nowrap erp-actions">
                        <Button size="icon" variant="ghost" className="h-8 w-8" onClick={() => setQrItem({ entity: "work-order", id: wo._id || wo.id, code: wo.wo_no || wo.code, label: wo.product || wo.part_name })} title="QR code">
                          <QrCode className="h-4 w-4 text-slate-600" />
                        </Button>
                        <Button size="icon" variant="ghost" className="h-8 w-8" onClick={() => setRoutingWO(wo)} title="Routing / Operations">
                          <Route className="h-4 w-4 text-red-600" />
                        </Button>
                        <Button size="icon" variant="ghost" className="h-8 w-8" onClick={() => openEdit(wo)} title="Edit">
                          <Pencil className="h-4 w-4" />
                        </Button>
                        <Button size="icon" variant="ghost" className="h-8 w-8" onClick={() => del(wo)} title="Delete">
                          <Trash2 className="h-4 w-4 text-red-600" />
                        </Button>
                      </Td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <ListFoot list={view} />
        </CardContent>
      </Card>

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Factory className="w-5 h-5 text-blue-600" />
              {editingId ? "Edit Work Order" : "New Work Order"}
            </DialogTitle>
          </DialogHeader>

          <form onSubmit={submit} className="space-y-3">
            {error && (
              <div className="bg-red-50 border border-red-200 text-red-700 text-xs rounded px-3 py-2">
                {error}
              </div>
            )}

            <div className="grid grid-cols-2 gap-3">
              <div className="col-span-2">
                <Label htmlFor="customer">Customer Name *</Label>
                <Input
                  id="customer"
                  list="wo-customer-list"
                  value={form.customer_name}
                  onChange={(e) => change("customer_name", e.target.value)}
                  placeholder="Type or pick from existing"
                  autoComplete="off"
                  required
                />
                <datalist id="wo-customer-list">
                  {safeCustomers.map((c, i) => (
                    <option key={i} value={c.name || c.customer_name} />
                  ))}
                </datalist>
              </div>

              <div>
                <Label htmlFor="part_name">Part Name *</Label>
                <Input
                  id="part_name"
                  list="wo-part-list"
                  value={form.part_name}
                  onChange={(e) => change("part_name", e.target.value)}
                  placeholder="e.g. Shaft assembly"
                  autoComplete="off"
                  required
                />
                <datalist id="wo-part-list">
                  {safeParts.map((p, i) => (
                    <option key={i} value={p.name || p.part_name} />
                  ))}
                </datalist>
              </div>

              <div>
                <Label htmlFor="part_number">Part Number</Label>
                <Input
                  id="part_number"
                  value={form.part_number}
                  onChange={(e) => change("part_number", e.target.value)}
                  placeholder="e.g. DEN-001"
                />
              </div>

              <div>
                <Label htmlFor="po_ref">Customer PO Number</Label>
                <Input
                  id="po_ref"
                  value={form.po_ref}
                  onChange={(e) => change("po_ref", e.target.value)}
                  placeholder="Moves the PO on in PO Tracker"
                />
              </div>

              <div>
                <Label htmlFor="qty">Quantity *</Label>
                <Input
                  id="qty"
                  type="number"
                  min="1"
                  value={form.qty}
                  onChange={(e) => change("qty", e.target.value)}
                  required
                />
              </div>

              <div>
                <Label htmlFor="due_date">Due Date</Label>
                <Input
                  id="due_date"
                  type="date"
                  value={form.due_date}
                  onChange={(e) => change("due_date", e.target.value)}
                />
              </div>

              <div>
                <Label htmlFor="priority">Priority</Label>
                <select
                  id="priority"
                  value={form.priority}
                  onChange={(e) => change("priority", e.target.value)}
                  className="w-full border border-slate-300 rounded-md px-3 py-2 text-sm bg-white h-10"
                >
                  {PRIORITIES.map((p) => (
                    <option key={p} value={p}>
                      {p[0].toUpperCase() + p.slice(1)}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <Label htmlFor="status">Status</Label>
                <select
                  id="status"
                  value={form.status}
                  onChange={(e) => change("status", e.target.value)}
                  className="w-full border border-slate-300 rounded-md px-3 py-2 text-sm bg-white h-10"
                >
                  {STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {s.replace(/_/g, " ")}
                    </option>
                  ))}
                </select>
              </div>

              <div className="col-span-2">
                <Label htmlFor="notes">Notes</Label>
                <Textarea
                  id="notes"
                  rows={2}
                  value={form.notes}
                  onChange={(e) => change("notes", e.target.value)}
                  placeholder="Special instructions, customer PO, etc."
                />
              </div>
            </div>

            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setOpen(false)}
                disabled={saving}
              >
                Cancel
              </Button>
              <Button
                type="submit"
                disabled={saving}
                className="bg-red-600 hover:bg-red-700 text-white"
              >
                {saving ? "Saving…" : (editingId ? "Update Work Order" : "Create Work Order")}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <RoutingPanel wo={routingWO} onClose={() => setRoutingWO(null)} />
      <QRView item={qrItem} onClose={() => setQrItem(null)} />
    </div>
  );
}
