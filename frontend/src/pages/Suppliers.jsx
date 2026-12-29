import { Link } from "react-router-dom";
import { PartyDualPane } from "@/components/erp/PartyDualPane";
import { ClipboardCheck } from "lucide-react";

export default function Suppliers() {
  return (
    <PartyDualPane
      testid="suppliers-page"
      overline="Procurement"
      title="Vendor & Supplier Management"
      subtitle="Pick a supplier to see its details and full ledger. Companies that are also customers are marked Both."
      show="supplier"
      newRole="supplier"
      headerExtra={
        <Link
          to="/app/iso"
          className="inline-flex items-center gap-1.5 text-xs text-red-600 hover:underline font-semibold"
          data-testid="supplier-performance-link"
        >
          <ClipboardCheck className="h-3.5 w-3.5" /> Supplier performance evaluations (ISO F/PUR/03-04) →
        </Link>
      }
    />
  );
}
