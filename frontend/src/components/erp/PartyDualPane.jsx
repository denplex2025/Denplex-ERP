import { useEffect, useState } from "react";
import api from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Label } from "@/components/ui/label";
import { Select, SelectTrigger, SelectValue, SelectContent, SelectItem } from "@/components/ui/select";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "@/components/ui/dialog";
import { PageHeader, Card, Empty } from "@/components/erp/Primitives";
import { PartyLedgerPanel } from "@/components/erp/PartyLedgerSheet";
import { Plus, Edit, Trash2, Search } from "lucide-react";
import { toast } from "sonner";
import { useUrlSearch } from "@/lib/useUrlSearch";
import { matchesSearch } from "@/lib/listTools";
import { ROLES, inRole, isCompany, mergeCompanies, roleLabel } from "@/lib/companies";

// `side`: only asked for when the company is on that side.
const FIELDS = [
  { name: "name", label: "Company Name", required: true },
  { name: "contact_person", label: "Contact Person" },
  { name: "phone", label: "Phone" },
  { name: "email", label: "Email" },
  { name: "gstin", label: "GSTIN" },
  { name: "state", label: "State (if no GSTIN)" },
  { name: "customer_type", label: "Orders", type: "select", side: "customer", options: [
      { value: "one_time", label: "One-time" }, { value: "repeat", label: "Repeat" }] },
  { name: "contract_expiry", label: "Contract Expiry", type: "date", side: "supplier" },
  { name: "address", label: "Address", type: "textarea", full: true },
];
const FILTERS = [{ key: "", label: "All" }, { key: "customer", label: "Customers" }, { key: "supplier", label: "Suppliers" }, { key: "both", label: "Both" }];
const chip = (on) => `h-8 px-2.5 rounded-full border text-[13px] whitespace-nowrap transition-colors ${on
  ? "bg-slate-900 border-slate-900 text-white" : "bg-white border-slate-300 text-slate-700 hover:border-slate-500"}`;

/** Customer | Supplier | Both */
function RoleToggle({ value, onChange, disabled, testid }) {
  return (
    <div className="inline-flex rounded-md border border-slate-300 overflow-hidden" role="group" aria-label="Customer, supplier or both" data-testid={testid}>
      {ROLES.map((r) => (
        <button key={r.key} type="button" disabled={disabled} aria-pressed={value === r.key} onClick={() => value !== r.key && onChange(r.key)}
          className={`h-9 px-3.5 text-sm font-medium border-l first:border-l-0 border-slate-300 transition-colors disabled:opacity-60 ${value === r.key ? "bg-slate-900 text-white" : "bg-white text-slate-700 hover:bg-slate-50"}`}
          data-testid={`${testid}-${r.key}`}>{r.label}</button>
      ))}
    </div>
  );
}

function FieldEditor({ field, value, onChange }) {
  const id = `f-${field.name}`;
  const common = { id, value: value ?? "", onChange: (e) => onChange(field.name, e.target.value), className: "rounded-sm border-slate-300" };
  if (field.type === "select") {
    return (
      <Select value={value ?? ""} onValueChange={(v) => onChange(field.name, v)}>
        <SelectTrigger className="rounded-sm border-slate-300"><SelectValue placeholder={field.label} /></SelectTrigger>
        <SelectContent>
          {field.options.map((o) => <SelectItem key={o.value} value={o.value}>{o.label}</SelectItem>)}
        </SelectContent>
      </Select>
    );
  }
  if (field.type === "textarea") return <Textarea {...common} rows={3} />;
  if (field.type === "date") return <Input type="date" {...common} />;
  return <Input {...common} />;
}

/** Master-detail (left list / right ledger) layout for companies: customers, suppliers and those that
 * are both, joined into one list by lib/companies.js. The right pane reuses PartyLedgerPanel (with its built-in
 * Type/Number/Date/Total/Balance/Due-Date/Status filters) so filtering logic lives in one place. */
export function PartyDualPane({ testid, overline, title, subtitle, show: startShow = "", newRole = "customer", headerExtra }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [show, setShow] = useState(startShow);
  const [selectedId, setSelectedId] = useState(null);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(null);
  const [form, setForm] = useState({});
  const [saving, setSaving] = useState(false);

  const load = async () => {
    setLoading(true);
    const list = (u) => api.get(u, { silent: true }).then((r) => r.data || []).catch(() => null);   // purchase staff may not see customers
    const [c, s] = await Promise.all([list("/customers"), list("/suppliers")]);
    if (!c && !s) toast.error("Failed to load");
    setItems(mergeCompanies(c || [], s || []));
    setLoading(false);
  };

  useEffect(() => { load(); }, []);

  // Stacked layout (phone/tablet, incl. Koshix portrait): bring the picked party into view.
  const pick = (id) => {
    setSelectedId(id);
    if (!window.matchMedia("(min-width: 1024px)").matches) {
      setTimeout(() => document.querySelector('[data-testid="party-detail-pane"]')?.scrollIntoView({ behavior: "smooth", block: "start" }), 60);
    }
  };
  useUrlSearch(({ q, show: s, party }) => { setSearch(q); setShow(party ? "" : s || startShow); if (party) pick(party); });

  const openCreate = () => { setEditing(null); setForm({ role: show || newRole, customer_type: "one_time" }); setOpen(true); };
  const openEdit = (row) => { setEditing(row); setForm({ ...row }); setOpen(true); };
  const setField = (k, v) => setForm((p) => ({ ...p, [k]: v }));

  const post = async (company, done) => {
    setSaving(true);
    try {
      const { data } = await api.post("/parties", company);
      toast.success(done);
      await load();
      setSelectedId(data.customer_id || data.supplier_id);
      return true;
    } catch (e) {
      const d = e?.response?.data?.detail;
      toast.error(typeof d === "string" ? d : "Save failed");
      return false;
    } finally { setSaving(false); }
  };

  const save = async () => {
    if (!String(form.name || "").trim()) { toast.error("Enter a name"); return; }
    if (await post({ ...form, customer_id: editing?.customer_id || "", supplier_id: editing?.supplier_id || "" }, editing ? "Updated" : "Created")) setOpen(false);
  };

  // The toggle in the details pane: changes only which side(s) the company is on.
  const setRole = (row, role) => window.confirm(`Mark ${row.name} as ${role === "both" ? "both customer and supplier" : `a ${role} only`}?`) && post({ role, name: row.name, customer_id: row.customer_id, supplier_id: row.supplier_id }, `${row.name}: ${roleLabel(role).toLowerCase()}`);

  const del = async (row) => {
    if (!window.confirm(`Delete ${row.name}${row.role === "both" ? ", as a customer and as a supplier" : ""}? You can restore it from the Recycle Bin.`)) return;
    try {
      if (row.customer_id) await api.delete(`/customers/${row.customer_id}`);
      if (row.supplier_id) await api.delete(`/suppliers/${row.supplier_id}`);
      toast.success("Moved to the Recycle Bin");
      if (isCompany(row, selectedId)) setSelectedId(null);
    } catch (e) {
      toast.error(e?.response?.data?.detail || "Delete failed");
    }
    await load();
  };

  const found = items.filter((r) => matchesSearch(`${r.name} ${r.gstin || ""} ${r.phone || ""} ${r.code || ""}`, search));
  const filtered = found.filter((r) => inRole(r, show));
  const selected = items.find((r) => isCompany(r, selectedId));

  return (
    <div data-testid={testid}>
      <PageHeader
        overline={overline}
        title={title}
        subtitle={subtitle}
        actions={
          <Button onClick={openCreate} className="rounded-sm bg-red-600 hover:bg-red-700" data-testid={`${testid}-new`}>
            <Plus className="h-4 w-4 mr-1" /> New
          </Button>
        }
      />

      {headerExtra && <div className="mb-4 -mt-3">{headerExtra}</div>}

      <div className="grid grid-cols-1 lg:grid-cols-[250px_minmax(0,1fr)] min-[1360px]:grid-cols-[320px_minmax(0,1fr)] gap-4 items-start">
        <Card className="overflow-hidden">
          <div className="p-3 border-b border-slate-200">
            <div className="relative">
              <Search className="h-3.5 w-3.5 text-slate-400 absolute left-2.5 top-2.5" />
              <Input
                placeholder="Search name, GSTIN, phone…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                className="rounded-sm border-slate-300 pl-8 h-8 text-sm"
                data-testid={`${testid}-search`}
              />
            </div>
            <div className="flex flex-wrap gap-1.5 mt-2" role="group" aria-label="Show">
              {FILTERS.map((f) => (
                <button key={f.key} onClick={() => setShow(f.key)} aria-pressed={show === f.key} className={chip(show === f.key)} data-testid={`${testid}-show-${f.key || "all"}`}>
                  {f.label} <span className="opacity-60 tabular-nums">{found.filter((r) => inRole(r, f.key)).length}</span>
                </button>
              ))}
            </div>
          </div>
          <div className="max-h-[45dvh] lg:max-h-[70vh] overflow-y-auto">
            {loading ? (
              <div className="text-sm text-slate-500 py-8 text-center">Loading…</div>
            ) : filtered.length === 0 ? (
              <Empty label={items.length ? "Nothing matches. Clear the search or pick another button." : "No companies yet."} />
            ) : (
              filtered.map((row) => (
                <div
                  key={`${row.customer_id}-${row.supplier_id}`}
                  onClick={() => pick(row.id)}
                  className={`px-3 py-2.5 border-b border-slate-100 cursor-pointer flex items-center justify-between gap-2 ${
                    row === selected ? "bg-red-50 border-l-2 border-l-red-600" : "hover:bg-slate-50"
                  }`}
                  data-testid={`party-row-${row.id}`}
                >
                  <div className="min-w-0">
                    <div className="text-sm font-medium text-slate-900 truncate">{row.name}</div>
                    <div className="text-xs text-slate-500 truncate">{ROLES.find((r) => r.key === row.role).label}{(row.gstin || row.phone) && ` · ${row.gstin || row.phone}`}</div>
                  </div>
                  <div className="flex gap-0.5 shrink-0">
                    <Button size="icon" variant="ghost" className="rounded-sm h-7 w-7" onClick={(e) => { e.stopPropagation(); openEdit(row); }} data-testid={`row-edit-${row.id}`}>
                      <Edit className="h-3.5 w-3.5" />
                    </Button>
                    <Button size="icon" variant="ghost" className="rounded-sm h-7 w-7" onClick={(e) => { e.stopPropagation(); del(row); }} data-testid={`row-delete-${row.id}`}>
                      <Trash2 className="h-3.5 w-3.5 text-red-600" />
                    </Button>
                  </div>
                </div>
              ))
            )}
          </div>
        </Card>

        <Card className="p-4 sm:p-5 min-h-[400px] scroll-mt-20" data-testid="party-detail-pane">
          <PartyLedgerPanel
            key={selected ? `${selected.id}-${selected.role}` : "none"}
            pid={selected?.id || null}
            kind={selected?.role}
            onEdit={() => openEdit(selected)}
            onDelete={() => del(selected)}
            controls={selected && <RoleToggle value={selected.role} disabled={saving} onChange={(r) => setRole(selected, r)} testid="party-role" />}
          />
        </Card>
      </div>

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="rounded-sm max-w-2xl" data-testid={`${testid}-dialog`}>
          <DialogHeader>
            <DialogTitle className="font-display tracking-tight">{editing ? "Edit" : "New"} company</DialogTitle>
          </DialogHeader>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="md:col-span-2">
              <Label className="text-[13px] font-medium text-slate-700">This company is a</Label>
              <div className="mt-1.5"><RoleToggle value={form.role} onChange={(v) => setField("role", v)} testid="form-role" /></div>
            </div>
            {FIELDS.filter((f) => !f.side || form.role === "both" || form.role === f.side).map((f) => (
              <div key={f.name} className={f.full ? "md:col-span-2" : ""}>
                <Label className="text-[13px] font-medium text-slate-700">{f.label}{f.required && " *"}</Label>
                <div className="mt-1.5">
                  <FieldEditor field={f} value={form[f.name]} onChange={setField} />
                </div>
              </div>
            ))}
          </div>
          <DialogFooter>
            <Button variant="outline" className="rounded-sm" onClick={() => setOpen(false)}>Cancel</Button>
            <Button onClick={save} disabled={saving} className="rounded-sm bg-red-600 hover:bg-red-700" data-testid={`${testid}-save`}>
              {saving ? "Saving..." : "Save"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
