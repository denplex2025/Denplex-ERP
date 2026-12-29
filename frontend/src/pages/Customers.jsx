import { PartyDualPane } from "@/components/erp/PartyDualPane";

/** Everyone we sell to or buy from. The route and file keep their old name so links still work. */
export default function Customers() {
  return (
    <PartyDualPane
      testid="customers-page"
      overline="CRM"
      title="Companies"
      subtitle="Customers, suppliers and companies that are both. Pick one to see its details and full ledger."
      newRole="customer"
    />
  );
}
