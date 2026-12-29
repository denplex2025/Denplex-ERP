import { useNavigate } from "react-router-dom";
import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem } from "@/components/ui/dropdown-menu";

// The "New" menu in the top bar. It used to float over the page, where it covered row buttons.
const ACTIONS = [
  { label: "Quotation", to: "/app/quotations" },
  { label: "Sale order", to: "/app/sale-orders/new" },
  { label: "Sale invoice", to: "/app/invoices/new" },
  { label: "Purchase order", to: "/app/purchase-orders/new" },
  { label: "Purchase bill", to: "/app/purchase-bills/new" },
  { label: "Work order", to: "/app/work-orders" },
  { label: "Stock entry", to: "/app/inventory" },
  { label: "QC report", to: "/app/qc" },
];

/** groups: the sidebar groups this person can see; an action whose page they cannot open is left out. */
export default function QuickActions({ groups, compact }) {
  const navigate = useNavigate();
  const pages = new Map(groups.flatMap((g) => g.items.map((i) => [i.to, i.icon])));
  const actions = ACTIONS.filter((a) => pages.has(a.to));
  if (!actions.length) return null;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" aria-label="New" data-testid="quick-actions" className={compact ? "h-11 w-11 p-0 rounded-md shrink-0" : "h-9 rounded-sm px-3 gap-1.5"}>
          <Plus className="h-4 w-4" />{!compact && "New"}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-52">
        {actions.map((a) => {
          const Icon = pages.get(a.to);
          return (
            <DropdownMenuItem key={a.to} onSelect={() => navigate(a.to)} className="gap-2.5 py-2.5 lg:py-1.5 cursor-pointer">
              <Icon className="h-4 w-4 text-slate-500" /> {a.label}
            </DropdownMenuItem>
          );
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
