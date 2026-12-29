import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import api from "@/lib/api";
import { PageHeader, Card, Th, Td, Empty, fmtDate, inr } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import { ListBar, ListFoot, SortTh, useListTools } from "@/components/erp/ListTools";
import { useEmailDialog } from "@/components/erp/EmailDialog";
import { AGES, groupByCustomer, inAge, reminderText } from "@/lib/reminders";
import { daysBetween, todayISO } from "@/lib/dates";
import { waPhone } from "@/lib/whatsapp";
import { ChevronDown, ChevronRight, FileText, Mail, MessageCircle, Phone } from "lucide-react";
import { toast } from "sonner";

const CHANNEL = { whatsapp: "WhatsApp", email: "email", phone: "phone" };
const ageTone = (d) => (d > 90 ? "text-red-700 font-semibold" : d > 30 ? "text-amber-700 font-medium" : "text-slate-700");
const ago = (iso) => { const d = daysBetween(todayISO(new Date(iso)), todayISO()); return d === 0 ? "today" : d === 1 ? "yesterday" : `${d} days ago`; };

export default function Reminders() {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [age, setAge] = useState("");
  const [open, setOpen] = useState("");
  const [company, setCompany] = useState("");
  const { compose, emailDialog } = useEmailDialog();

  const load = async () => {
    try { const r = await api.get("/reports/overdue"); setRows(r.data?.overdue || []); }
    catch (e) { toast.error("Could not load overdue invoices"); }
    setLoading(false);
  };
  useEffect(() => {
    load();
    api.get("/settings/integrations", { silent: true }).then((r) => setCompany(r.data?.company_name || "")).catch(() => {});
  }, []);

  const customers = useMemo(() => groupByCustomer(rows), [rows]);
  const inView = useMemo(() => customers.filter((g) => g.invoices.some((r) => inAge(r, age))), [customers, age]);
  const list = useListTools("reminders", inView, {
    text: (g) => `${g.name} ${g.phone || ""} ${g.invoices.map((r) => r.code).join(" ")}`,
    total: (g) => g.amount, sort: "-amount",
    sorts: { name: (g) => g.name, amount: (g) => g.amount, oldest: (g) => g.oldest, count: (g) => g.invoices.length, last: (g) => g.last?.created_at },
    csv: [
      { label: "Customer", value: (g) => g.name }, { label: "Overdue invoices", value: (g) => g.invoices.length }, { label: "Oldest (days)", value: (g) => g.oldest },
      { label: "Amount due", value: (g) => Math.round(g.amount * 100) / 100 }, { label: "Phone", value: (g) => g.phone || "" }, { label: "Email", value: (g) => g.email || "" },
      { label: "Invoices", value: (g) => g.invoices.map((r) => r.code).join(" ") }, { label: "Last reminded", value: (g) => (g.last?.created_at || "").slice(0, 10) },
    ],
  });

  const text = (g) => reminderText(g, { money: inr, date: fmtDate, company });
  const log = async (g, channel) => {
    try {
      await api.post("/payment-reminders", { customer_key: g.key, customer_name: g.name, channel, invoices: g.invoices.map((r) => r.code), amount: g.amount });
      load();
    } catch { toast.error("The reminder date could not be saved"); }
  };
  const whatsapp = (g) => {
    const phone = waPhone(g.phone);
    if (!phone) { toast.error(`No phone number on file for ${g.name}`); return; }
    window.open(`https://wa.me/${phone}?text=${encodeURIComponent(text(g))}`, "_blank");
    log(g, "whatsapp");
  };
  const email = (g) => compose({ to: g.email || "", subject: "Payment reminder", text: text(g), onSent: () => log(g, "email") });

  return (
    <div data-testid="reminders-page">
      <PageHeader overline="Accounts" title="Payment Reminders" subtitle="Customers with invoices past their due date. WhatsApp and email open with the reminder written, and nothing goes until you send it." />

      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 mb-4">
        {[{ key: "", label: "All overdue" }, ...AGES].map((a) => {
          const part = rows.filter((r) => inAge(r, a.key));
          return (
            <button key={a.key} onClick={() => setAge(a.key)} aria-pressed={age === a.key} data-testid={`age-${a.key || "all"}`}
              className={`text-left bg-white rounded-md border px-4 py-3 transition-colors ${a.key ? "" : "col-span-2 lg:col-span-1"} ${age === a.key ? "border-slate-900 ring-1 ring-slate-900" : "border-[color:var(--erp-line,#E2E5E9)] hover:border-slate-400"}`}>
              <div className="text-[13px] font-medium text-slate-500">{a.label}</div>
              <div className="font-display text-lg sm:text-xl font-bold tabular-nums mt-0.5 break-words">{inr(part.reduce((s, r) => s + r.outstanding, 0))}</div>
              <div className="text-xs text-slate-500 mt-0.5">{part.length} {part.length === 1 ? "invoice" : "invoices"}</div>
            </button>
          );
        })}
      </div>

      {rows.length > 0 && <ListBar list={list} placeholder="Search customer, phone or invoice…" />}

      <Card>
        {loading ? <Empty label="Loading…" /> : list.found.length === 0 ? <Empty label={rows.length ? "Nobody matches. Clear the search or pick another age." : "Nothing overdue. All caught up."} /> : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm erp-stack">
              <thead><tr>
                <SortTh list={list} by="name">Customer</SortTh>
                <SortTh list={list} by="count" className="text-right">Invoices</SortTh>
                <SortTh list={list} by="oldest" className="text-right">Oldest</SortTh>
                <SortTh list={list} by="amount" className="text-right">Amount due</SortTh>
                <SortTh list={list} by="last">Last reminded</SortTh>
                <Th className="text-right">Actions</Th>
              </tr></thead>
              <tbody>
                {list.page.map((g) => [
                  <tr key={g.key} className="hover:bg-slate-50">
                    <Td>
                      <button onClick={() => setOpen(open === g.key ? "" : g.key)} aria-expanded={open === g.key} className="inline-flex items-center gap-1 text-left font-medium text-slate-900" data-testid={`reminder-open-${g.key}`}>
                        {open === g.key ? <ChevronDown className="h-4 w-4 text-slate-400" /> : <ChevronRight className="h-4 w-4 text-slate-400" />}{g.name}
                      </button>
                    </Td>
                    <Td className="text-right">{g.invoices.length}</Td>
                    <Td className={`text-right whitespace-nowrap ${ageTone(g.oldest)}`}>{g.oldest} {g.oldest === 1 ? "day" : "days"}</Td>
                    <Td className="text-right font-semibold text-slate-900">{inr(g.amount)}</Td>
                    <Td className="text-slate-600">{g.last ? <span title={g.last.by}>{ago(g.last.created_at)}, {CHANNEL[g.last.channel]}</span> : "—"}</Td>
                    <Td className="text-right whitespace-nowrap erp-actions">
                      <Button size="icon" variant="ghost" className="h-8 w-8" onClick={() => whatsapp(g)} title={g.phone ? "WhatsApp, with the reminder written" : "No phone number on file"} disabled={!waPhone(g.phone)} data-testid={`reminder-wa-${g.key}`}><MessageCircle className="h-4 w-4 text-emerald-600" /></Button>
                      <Button size="icon" variant="ghost" className="h-8 w-8" onClick={() => email(g)} title="Email, with the reminder written" data-testid={`reminder-email-${g.key}`}><Mail className="h-4 w-4 text-slate-700" /></Button>
                      <Button size="icon" variant="ghost" className="h-8 w-8" onClick={() => log(g, "phone")} title="I phoned them: note today's date" data-testid={`reminder-phone-${g.key}`}><Phone className="h-4 w-4 text-slate-700" /></Button>
                      {g.id && <Button size="icon" variant="ghost" className="h-8 w-8" asChild title="Account statement"><Link to={`/app/statements?party=${encodeURIComponent(g.id)}`}><FileText className="h-4 w-4 text-slate-700" /></Link></Button>}
                    </Td>
                  </tr>,
                  open === g.key && (
                    <tr key={`${g.key}-inv`} className="bg-slate-50">
                      <td colSpan={6} className="px-4 sm:px-10 py-2">
                        <ul className="w-full divide-y divide-slate-200 text-left">
                          {g.invoices.map((r) => (
                            <li key={r.id} className="flex flex-wrap items-baseline justify-between gap-x-6 py-1.5 text-[13px]">
                              <Link to={`/app/invoices?q=${encodeURIComponent(r.code)}`} className="font-medium text-slate-900 hover:underline">{r.code}</Link>
                              <span className="text-slate-600">due {fmtDate(r.due_date)}, <span className={ageTone(r.days_overdue)}>{r.days_overdue} days late</span></span>
                              <span className="font-medium tabular-nums">{inr(r.outstanding)}</span>
                            </li>
                          ))}
                        </ul>
                      </td>
                    </tr>
                  ),
                ])}
              </tbody>
            </table>
          </div>
        )}
        <ListFoot list={list} />
      </Card>
      {emailDialog}
    </div>
  );
}
