import "@/App.css";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { AuthProvider, useAuth } from "@/lib/auth";
import { Toaster } from "sonner";

import Landing from "@/pages/Landing";
import Login from "@/pages/Login";
import ForgotPassword from "@/pages/ForgotPassword";
import ResetPassword from "@/pages/ResetPassword";
import Portal from "@/pages/Portal";
import Privacy from "@/pages/Privacy";
import AppLayout from "@/pages/AppLayout";
import Dashboard from "@/pages/Dashboard";
import Inventory from "@/pages/Inventory";
import BOMPage from "@/pages/BOM";
import WorkOrders from "@/pages/WorkOrders";
import JobCards from "@/pages/JobCards";
import Quotations from "@/pages/Quotations";
import PurchaseOrders from "@/pages/PurchaseOrders";
import Invoices from "@/pages/Invoices";
import Leads from "@/pages/Leads";
import Customers from "@/pages/Customers";
import Suppliers from "@/pages/Suppliers";
import QC from "@/pages/QC";
import Documents from "@/pages/Documents";
import Users from "@/pages/Users";
import Accounting from "@/pages/Accounting";
import HR from "@/pages/HR";
import Marketing from "@/pages/Marketing";
import MarketingDashboard from "@/pages/MarketingDashboard";
import MarketingConnections from "@/pages/MarketingConnections";
import Settings from "@/pages/Settings";
import Profile from "@/pages/Profile";
import AuditLog from "@/pages/AuditLog";
import Trial from "@/pages/Trial";
import TrialRequests from "@/pages/TrialRequests";
import DocList from "@/pages/DocList";

function Protected({ children }) {
  const { user, loading } = useAuth();
  if (loading) return <div className="min-h-screen flex items-center justify-center text-slate-500">Loading...</div>;
  if (!user) return <Navigate to="/login" replace />;
  return children;
}


import PaymentIn from "./pages/PaymentIn";
import PaymentOut from "./pages/PaymentOut";
import Expenses from "./pages/Expenses";
import PartyStatement from "./pages/PartyStatement";
import ProformaInvoices from "./pages/ProformaInvoices";
import SaleReturns from "./pages/SaleReturns";
import PurchaseReturns from "./pages/PurchaseReturns";
import Parts from "./pages/Parts";
import Machines from "./pages/Machines";
import Scan from "./pages/Scan";
import Planning from "./pages/Planning";
import Costing from "./pages/Costing";
import ISO from "./pages/ISO";
import RecycleBin from "./pages/RecycleBin";
import BulkItems from "./pages/BulkItems";
import Reminders from "./pages/Reminders";
import InvoiceCreate from "./pages/InvoiceCreate";
import PurchaseOrderCreate from "./pages/PurchaseOrderCreate";
import EwayBillForm from "./pages/EwayBillForm";
import Webhooks from "./pages/Webhooks";
import SalesOrderCreate from "./pages/SalesOrderCreate";
import PurchaseBillCreate from "./pages/PurchaseBillCreate";
import PurchaseBills from "./pages/PurchaseBills";
import PartLibrary from "./pages/PartLibrary";
import ResetData from "./pages/ResetData";
import GSTReports from "./pages/GSTReports";
import BankCash from "./pages/BankCash";
import FinancialStatements from "./pages/FinancialStatements";
import FixtureConcept from "./pages/FixtureConcept";
import CADViewer from "./pages/CADViewer";
import DrawingToCAD from "./pages/DrawingToCAD";
import MachiningQuote from "./pages/MachiningQuote";
import WorkerLayout from "./pages/worker/WorkerLayout";
import WorkerHome from "./pages/worker/WorkerHome";
import WorkerProduction from "./pages/worker/WorkerProduction";
import WorkerQC from "./pages/worker/WorkerQC";
import DocMasters from "./pages/DocMasters";
import Assistant from "./pages/Assistant";
import PurchaseRequisitions from "./pages/PurchaseRequisitions";
import SourcingTendering from "./pages/SourcingTendering";
import GoodsReceipt from "./pages/GoodsReceipt";
import JobWorkOut from "./pages/JobWorkOut";
import SpendAnalytics from "./pages/SpendAnalytics";
import MobileLayout from "./pages/mobile/MobileLayout";
import MobileHome from "./pages/mobile/MobileHome";
import MobileDashboard from "./pages/mobile/MobileDashboard";
import MobileItems from "./pages/mobile/MobileItems";
import MobileMenu from "./pages/mobile/MobileMenu";

function App() {
  return (
    <div className="App">
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/" element={<Landing />} />
            <Route path="/login" element={<Login />} />
            <Route path="/forgot-password" element={<ForgotPassword />} />
            <Route path="/reset-password" element={<ResetPassword />} />
            <Route path="/portal" element={<Portal />} />
            {/* Public on purpose: Meta requires an anonymously-reachable privacy policy URL
                before it will let the WhatsApp app publish. Do not move under <Protected>. */}
            <Route path="/privacy" element={<Privacy />} />
            <Route path="/trial" element={<Trial />} />
            <Route path="/app" element={<Protected><AppLayout /></Protected>}>
              <Route index element={<Dashboard />} />
              <Route path="profile" element={<Profile />} />
              <Route path="inventory" element={<Inventory />} />
              <Route path="bom" element={<BOMPage />} />
              <Route path="work-orders" element={<WorkOrders />} />
              <Route path="job-cards" element={<JobCards />} />
              <Route path="quotations" element={<Quotations />} />
              <Route path="purchase-orders" element={<PurchaseOrders />} />
              <Route path="purchase-orders/new" element={<PurchaseOrderCreate />} />
              <Route path="sale-orders/new" element={<SalesOrderCreate />} />
              <Route path="purchase-bills" element={<PurchaseBills />} />
              <Route path="purchase-bills/new" element={<PurchaseBillCreate />} />
              <Route path="procurement/requisitions" element={<PurchaseRequisitions />} />
              <Route path="procurement/sourcing" element={<SourcingTendering />} />
              <Route path="procurement/goods-receipt" element={<GoodsReceipt />} />
              <Route path="job-work-out" element={<JobWorkOut />} />
              <Route path="procurement/spend-analytics" element={<SpendAnalytics />} />
              <Route path="invoices" element={<Invoices />} />
              <Route path="invoices/new" element={<InvoiceCreate />} />
              <Route path="invoices/:id/edit" element={<InvoiceCreate />} />
              <Route path="invoices/:id/eway" element={<EwayBillForm />} />
              <Route path="docs/:kind" element={<DocList />} />
              <Route path="leads" element={<Leads />} />
              <Route path="customers" element={<Customers />} />
              <Route path="suppliers" element={<Suppliers />} />
              <Route path="qc" element={<QC />} />
              <Route path="documents" element={<Documents />} />
              <Route path="accounting" element={<Accounting />} />
              <Route path="hr" element={<HR />} />
              <Route path="marketing" element={<MarketingDashboard />} />
              <Route path="marketing/content" element={<Marketing />} />
              <Route path="marketing/connections" element={<MarketingConnections />} />
              <Route path="settings" element={<Settings />} />
              <Route path="audit" element={<AuditLog />} />
              <Route path="trial-requests" element={<TrialRequests />} />
              <Route path="users" element={<Users />} />
              <Route path="payments-in" element={<PaymentIn />} />
              <Route path="payments-out" element={<PaymentOut />} />
              <Route path="expenses" element={<Expenses />} />
              <Route path="statements" element={<PartyStatement />} />
              <Route path="proforma" element={<ProformaInvoices />} />
              <Route path="sale-returns" element={<SaleReturns />} />
              <Route path="purchase-returns" element={<PurchaseReturns />} />
              <Route path="parts" element={<Parts />} />
              <Route path="part-library" element={<PartLibrary />} />
              <Route path="fixture-concept" element={<FixtureConcept />} />
              <Route path="cad-viewer" element={<CADViewer />} />
              <Route path="drawing-to-cad" element={<DrawingToCAD />} />
              <Route path="machining-quote" element={<MachiningQuote />} />
              <Route path="machines" element={<Machines />} />
              <Route path="planning" element={<Planning />} />
              <Route path="costing" element={<Costing />} />
              <Route path="iso" element={<ISO />} />
              <Route path="recycle-bin" element={<RecycleBin />} />
              <Route path="reset-data" element={<ResetData />} />
              <Route path="gst-reports" element={<GSTReports />} />
              <Route path="bank-cash" element={<BankCash />} />
              <Route path="financial-statements" element={<FinancialStatements />} />
              <Route path="doc-masters" element={<DocMasters />} />
              <Route path="assistant" element={<Assistant />} />
              <Route path="webhooks" element={<Webhooks />} />
              <Route path="bulk-items" element={<BulkItems />} />
              <Route path="reminders" element={<Reminders />} />
              <Route path="scan/:entity/:id" element={<Scan />} />
            </Route>
            <Route path="/worker" element={<Protected><WorkerLayout /></Protected>}>
              <Route index element={<WorkerHome />} />
              <Route path="production" element={<WorkerProduction />} />
              <Route path="qc" element={<WorkerQC />} />
            </Route>
            <Route path="/m" element={<Protected><MobileLayout /></Protected>}>
              <Route index element={<MobileHome />} />
              <Route path="dashboard" element={<MobileDashboard />} />
              <Route path="items" element={<MobileItems />} />
              <Route path="menu" element={<MobileMenu />} />
            </Route>
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
        <Toaster position="top-right" richColors />
      </AuthProvider>
    </div>
  );
}

export default App;
