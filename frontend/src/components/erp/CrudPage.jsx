import { useEffect, useState } from "react";
import api from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Label } from "@/components/ui/label";
import { Select, SelectTrigger, SelectValue, SelectContent, SelectItem } from "@/components/ui/select";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "@/components/ui/dialog";
import { Badge } from "@/components/ui/badge";
import { PageHeader, Card, Empty, Th, Td, fmtDate } from "@/components/erp/Primitives";
import { waPhone } from "@/lib/whatsapp";
import SharedStatusBadge from "@/components/erp/StatusBadge";
import { Plus, Edit, Trash2, Upload, Sparkles, MessageCircle } from "lucide-react";
import { toast } from "sonner";
import { ListBar, ListFoot, SortTh, useListTools } from "@/components/erp/ListTools";

/** Generic record dialog form */
function FieldEditor({ field, value, onChange, allItems }) {
  const id = `f-${field.name}`;
  const common = { id, value: value ?? "", onChange: (e) => onChange(field.name, e.target.value), className: "rounded-sm border-slate-300", "data-testid": `field-${field.name}` };
  if (field.type === "select") {
    return (
      <Select value={value ?? ""} onValueChange={(v) => onChange(field.name, v)}>
        <SelectTrigger className="rounded-sm border-slate-300" data-testid={`field-${field.name}`}><SelectValue placeholder={field.label} /></SelectTrigger>
        <SelectContent>
          {field.options.map(o => <SelectItem key={o.value} value={o.value}>{o.label}</SelectItem>)}
        </SelectContent>
      </Select>
    );
  }
  if (field.type === "textarea") return <Textarea {...common} rows={3} />;
  if (field.type === "number") return <Input {...common} type="number" step="any" onChange={(e) => onChange(field.name, e.target.value === "" ? "" : Number(e.target.value))} />;
  if (field.type === "date") return <Input {...common} type="date" />;
  return <Input {...common} />;
}

export function CrudPage({
  testid,
  overline, title, subtitle,
  endpoint,
  fields,           // [{name,label,type,options?,required?,full?}]
  columns,          // [{key,label,render?}]
  rowActions,       // optional fn(row)=>node
  defaults = {},
  rolesCanCreate,   // optional array
  extraTopActions,  // optional jsx
  aboveTable,       // optional jsx shown between the header and the table
  emptyLabel,
  whatsappField,    // field name to enable click-to-WhatsApp
  onAfterChange,    // optional callback
  list: listCfg,    // optional: status/date/quick/csv for the search bar, see ListTools.jsx
}) {
  const [items, setItems] = useState([]);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [form, setForm] = useState(defaults);
  const [loading, setLoading] = useState(false);

  const load = async () => {
    try { const r = await api.get(endpoint); setItems(r.data); }
    catch (e) { toast.error("Failed to load"); }
  };

  useEffect(() => { load(); }, []);

  const openCreate = () => { setEditing(null); setForm(defaults); setOpen(true); };
  const openEdit = (row) => { setEditing(row); setForm({ ...defaults, ...row }); setOpen(true); };

  const setField = (k, v) => setForm(p => ({ ...p, [k]: v }));

  const save = async () => {
    setLoading(true);
    try {
      if (editing) await api.put(`${endpoint}/${editing.id}`, form);
      else await api.post(endpoint, form);
      toast.success(editing ? "Updated" : "Created");
      setOpen(false); await load(); onAfterChange?.();
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Save failed");
    } finally { setLoading(false); }
  };

  const del = async (row) => {
    if (!window.confirm("Delete this record?")) return;
    try { await api.delete(`${endpoint}/${row.id}`); toast.success("Deleted"); await load(); onAfterChange?.(); }
    catch (e) { toast.error(e?.response?.data?.detail || "Delete failed"); }
  };

  const list = useListTools(testid.replace(/-page$/, ""), items, {
    text: (r) => [r.code, r.work_order_code, ...fields.map((f) => r[f.name])].filter(Boolean).join(" "),
    status: fields.some((f) => f.name === "status") ? (r) => r.status : undefined,
    sorts: Object.fromEntries(columns.map((c) => [c.key, c.sort || ((r) => r[c.key])])),
    csv: [{ label: "Code", value: (r) => r.code || "" }, ...fields.map((f) => ({ label: f.label, value: (r) => r[f.name] ?? "" }))].filter((c) => c.label !== "Code" || items.some((r) => r.code)),
    ...listCfg,
  });

  return (
    <div data-testid={testid}>
      <PageHeader
        overline={overline}
        title={title}
        subtitle={subtitle}
        actions={
          <>
            {extraTopActions}
            <Button onClick={openCreate} className="rounded-sm bg-red-600 hover:bg-red-700" data-testid={`${testid}-new`}>
              <Plus className="h-4 w-4 mr-1" /> New
            </Button>
          </>
        }
      />

      {aboveTable}
      {items.length > 0 && <ListBar list={list} />}
      <Card>
        {list.found.length === 0 ? (
          <Empty label={items.length ? "Nothing matches. Clear the search or pick another status." : emptyLabel || "No records yet."} />
        ) : (
          <div className="overflow-x-auto">
            {/* erp-stack: one card per record on a phone (Fiori's responsive table "pop-in"). */}
            <table className="w-full erp-stack">
              <thead>
                <tr>
                  {columns.map(c => <SortTh key={c.key} list={list} by={c.key}>{c.label}</SortTh>)}
                  <Th className="text-right">Actions</Th>
                </tr>
              </thead>
              <tbody>
                {list.page.map(row => (
                  <tr key={row.id} className="hover:bg-slate-50">
                    {columns.map(c => <Td key={c.key}>{c.render ? c.render(row) : (row[c.key] ?? "—")}</Td>)}
                    <Td className="text-right whitespace-nowrap erp-actions">
                      {whatsappField && waPhone(row[whatsappField]) && (
                        <a href={`https://wa.me/${waPhone(row[whatsappField])}`} target="_blank" rel="noreferrer">
                          <Button size="icon" variant="ghost" className="rounded-sm h-8 w-8" data-testid={`row-whatsapp-${row.id}`}>
                            <MessageCircle className="h-4 w-4 text-emerald-600" />
                          </Button>
                        </a>
                      )}
                      {rowActions?.(row)}
                      <Button size="icon" variant="ghost" className="rounded-sm h-8 w-8" onClick={() => openEdit(row)} data-testid={`row-edit-${row.id}`}>
                        <Edit className="h-4 w-4" />
                      </Button>
                      <Button size="icon" variant="ghost" className="rounded-sm h-8 w-8" onClick={() => del(row)} data-testid={`row-delete-${row.id}`}>
                        <Trash2 className="h-4 w-4 text-red-600" />
                      </Button>
                    </Td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <ListFoot list={list} />
      </Card>

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="rounded-sm max-w-2xl" data-testid={`${testid}-dialog`}>
          <DialogHeader>
            <DialogTitle className="font-display tracking-tight">{editing ? "Edit" : "New"} {title.replace(/s$/, "")}</DialogTitle>
          </DialogHeader>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {fields.map(f => (
              <div key={f.name} className={f.full ? "md:col-span-2" : ""}>
                <Label className="text-[13px] font-medium text-slate-700">{f.label}{f.required && <span className="text-red-600"> *</span>}</Label>
                <div className="mt-1.5">
                  <FieldEditor field={f} value={form[f.name]} onChange={setField} />
                </div>
              </div>
            ))}
          </div>
          <DialogFooter>
            <Button variant="outline" className="rounded-sm" onClick={() => setOpen(false)}>Cancel</Button>
            <Button onClick={save} disabled={loading} className="rounded-sm bg-red-600 hover:bg-red-700" data-testid={`${testid}-save`}>
              {loading ? "Saving..." : "Save"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

// Kept as a named export because many pages import it from here; it now draws the one shared
// status chip so a "Sent" quotation and a "Sent" invoice look the same everywhere.
export function StatusBadge({ status }) {
  return <SharedStatusBadge status={status} />;
}
