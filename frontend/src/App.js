import "@/App.css";
import { lazy, Suspense } from "react";
import { BrowserRouter, Routes, Route, Navigate, useLocation } from "react-router-dom";
import { AuthProvider, useAuth } from "@/lib/auth";
import { Toaster } from "sonner";
import Login from "@/pages/Login";
import MobileLayout from "./pages/mobile/MobileLayout";
import MobileHome from "./pages/mobile/MobileHome";
import MobileDashboard from "./pages/mobile/MobileDashboard";
import MobileItems from "./pages/mobile/MobileItems";
import MobileMenu from "./pages/mobile/MobileMenu";

// Every desktop page is split into its own chunk and fetched the first time it's opened, so a
// phone opening Koshix (/m) or the login page downloads only what it shows, not the whole ERP.
// Login and the Koshix screens stay in the main bundle because they're the first thing people see.
const Landing = lazy(() => import("@/pages/Landing"));
const ForgotPassword = lazy(() => import("@/pages/ForgotPassword"));
const ResetPassword = lazy(() => import("@/pages/ResetPassword"));
const Portal = lazy(() => import("@/pages/Portal"));
const Privacy = lazy(() => import("@/pages/Privacy"));
const AppLayout = lazy(() => import("@/pages/AppLayout"));
const Dashboard = lazy(() => import("@/pages/Dashboard"));
const Inventory = lazy(() => import("@/pages/Inventory"));
const BOMPage = lazy(() => import("@/pages/BOM"));
const WorkOrders = lazy(() => import("@/pages/WorkOrders"));
const JobCards = lazy(() => import("@/pages/JobCards"));
const Quotations = lazy(() => import("@/pages/Quotations"));
const PurchaseOrders = lazy(() => import("@/pages/PurchaseOrders"));
const Invoices = lazy(() => import("@/pages/Invoices"));
const Leads = lazy(() => import("@/pages/Leads"));
const EmailDocs = lazy(() => import("@/pages/EmailDocs"));
const POTracker = lazy(() => import("@/pages/POTracker"));
const Tenders = lazy(() => import("@/pages/Tenders"));
const People = lazy(() => import("@/pages/People"));
const Customers = lazy(() => import("@/pages/Customers"));
const Suppliers = lazy(() => import("@/pages/Suppliers"));
const QC = lazy(() => import("@/pages/QC"));
const Documents = lazy(() => import("@/pages/Documents"));
const Users = lazy(() => import("@/pages/Users"));
const Accounting = lazy(() => import("@/pages/Accounting"));
const HR = lazy(() => import("@/pages/HR"));
const Marketing = lazy(() => import("@/pages/Marketing"));
const MarketingDashboard = lazy(() => import("@/pages/MarketingDashboard"));
const MarketingConnections = lazy(() => import("@/pages/MarketingConnections"));
const MarketingPosts = lazy(() => import("@/pages/MarketingPosts"));
const MarketingComments = lazy(() => import("@/pages/MarketingComments"));
const Settings = lazy(() => import("@/pages/Settings"));
const Profile = lazy(() => import("@/pages/Profile"));
const AuditLog = lazy(() => import("@/pages/AuditLog"));
const Trial = lazy(() => import("@/pages/Trial"));
const TrialRequests = lazy(() => import("@/pages/TrialRequests"));
const DocList = lazy(() => import("@/pages/DocList"));
const PaymentIn = lazy(() => import("./pages/PaymentIn"));
const PaymentOut = lazy(() => import("./pages/PaymentOut"));
const Expenses = lazy(() => import("./pages/Expenses"));
const PartyStatement = lazy(() => import("./pages/PartyStatement"));
const ProformaInvoices = lazy(() => import("./pages/ProformaInvoices"));
const SaleReturns = lazy(() => import("./pages/SaleReturns"));
const PurchaseReturns = lazy(() => import("./pages/PurchaseReturns"));
const Parts = lazy(() => import("./pages/Parts"));
const Machines = lazy(() => import("./pages/Machines"));
const Scan = lazy(() => import("./pages/Scan"));
const Planning = lazy(() => import("./pages/Planning"));
const Costing = lazy(() => import("./pages/Costing"));
const ISO = lazy(() => import("./pages/ISO"));
const RecycleBin = lazy(() => import("./pages/RecycleBin"));
const BulkItems = lazy(() => import("./pages/BulkItems"));
const Reminders = lazy(() => import("./pages/Reminders"));
const InvoiceCreate = lazy(() => import("./pages/InvoiceCreate"));
const PurchaseOrderCreate = lazy(() => import("./pages/PurchaseOrderCreate"));
const EwayBillForm = lazy(() => import("./pages/EwayBillForm"));
const Webhooks = lazy(() => import("./pages/Webhooks"));
const SalesOrderCreate = lazy(() => import("./pages/SalesOrderCreate"));
const PurchaseBillCreate = lazy(() => import("./pages/PurchaseBillCreate"));
const PurchaseBills = lazy(() => import("./pages/PurchaseBills"));
const PartLibrary = lazy(() => import("./pages/PartLibrary"));
const ResetData = lazy(() => import("./pages/ResetData"));
const GSTReports = lazy(() => import("./pages/GSTReports"));
const BankCash = lazy(() => import("./pages/BankCash"));
const FinancialStatements = lazy(() => import("./pages/FinancialStatements"));
const FixtureConcept = lazy(() => import("./pages/FixtureConcept"));
const FixtureStudio = lazy(() => import("./pages/FixtureStudio"));
const CADViewer = lazy(() => import("./pages/CADViewer"));
const DrawingToCAD = lazy(() => import("./pages/DrawingToCAD"));
const MachiningQuote = lazy(() => import("./pages/MachiningQuote"));
const WorkerLayout = lazy(() => import("./pages/worker/WorkerLayout"));
const WorkerHome = lazy(() => import("./pages/worker/WorkerHome"));
const WorkerProduction = lazy(() => import("./pages/worker/WorkerProduction"));
const WorkerQC = lazy(() => import("./pages/worker/WorkerQC"));
const DocMasters = lazy(() => import("./pages/DocMasters"));
const Assistant = lazy(() => import("./pages/Assistant"));
const MobileMarketing = lazy(() => import("./pages/mobile/MobileMarketing"));
const MobilePosts = lazy(() => import("./pages/mobile/MobilePosts"));
const MobilePost = lazy(() => import("./pages/mobile/MobilePost"));
const MobileComments = lazy(() => import("./pages/mobile/MobileComments"));
const PurchaseRequisitions = lazy(() => import("./pages/PurchaseRequisitions"));
const SourcingTendering = lazy(() => import("./pages/SourcingTendering"));
const GoodsReceipt = lazy(() => import("./pages/GoodsReceipt"));
const JobWorkOut = lazy(() => import("./pages/JobWorkOut"));
const SpendAnalytics = lazy(() => import("./pages/SpendAnalytics"));

function PageLoading() {
  return (
    <div className="min-h-[50vh] flex items-center justify-center">
      <div className="h-6 w-6 rounded-full border-2 border-neutral-300 border-t-red-600 animate-spin" aria-label="Loading" />
    </div>
  );
}

const page = (C) => (
  <Suspense fallback={<PageLoading />}>
    <C />
  </Suspense>
);

// `instant`: when this phone already has a signed-in user saved, show the page straight away
// while the sign-in is re-checked in the background, instead of a blank "Loading..." first.
// Used for Koshix (/m) so the app opens immediately. If the re-check fails the user is cleared
// and this redirects to the login page as usual.
function Protected({ children, instant = false }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading && instant && user) return children;
  if (loading) return <div className="min-h-screen flex items-center justify-center text-slate-500">Loading...</div>;
  // Remember where they were going, so signing in lands them back there (e.g. Koshix at /m)
  // rather than always on the desktop dashboard.
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return children;
}

// Where the installed home-screen app opens (manifest start_url). Phones and small tablets go
// to Koshix, the phone app at /m; larger screens go to the desktop ERP. 1024px matches the
// desktop sidebar's own breakpoint in AppLayout.
function Start() {
  const phone = typeof window !== "undefined" && window.matchMedia("(max-width: 1023px)").matches;
  return <Navigate to={phone ? "/m" : "/app"} replace />;
}

function App() {
  return (
    <div className="App">
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route path="/" element={page(Landing)} />
            <Route path="/login" element={<Login />} />
            <Route path="/start" element={<Start />} />
            <Route path="/forgot-password" element={page(ForgotPassword)} />
            <Route path="/reset-password" element={page(ResetPassword)} />
            <Route path="/portal" element={page(Portal)} />
            {/* Public on purpose: Meta requires an anonymously-reachable privacy policy URL
                before it will let the WhatsApp app publish. Do not move under <Protected>. */}
            <Route path="/privacy" element={page(Privacy)} />
            <Route path="/trial" element={page(Trial)} />
            <Route path="/app" element={<Protected>{page(AppLayout)}</Protected>}>
              <Route index element={page(Dashboard)} />
              <Route path="profile" element={page(Profile)} />
              <Route path="inventory" element={page(Inventory)} />
              <Route path="bom" element={page(BOMPage)} />
              <Route path="work-orders" element={page(WorkOrders)} />
              <Route path="job-cards" element={page(JobCards)} />
              <Route path="quotations" element={page(Quotations)} />
              <Route path="purchase-orders" element={page(PurchaseOrders)} />
              <Route path="purchase-orders/new" element={page(PurchaseOrderCreate)} />
              <Route path="sale-orders/new" element={page(SalesOrderCreate)} />
              <Route path="purchase-bills" element={page(PurchaseBills)} />
              <Route path="purchase-bills/new" element={page(PurchaseBillCreate)} />
              <Route path="procurement/requisitions" element={page(PurchaseRequisitions)} />
              <Route path="procurement/sourcing" element={page(SourcingTendering)} />
              <Route path="procurement/goods-receipt" element={page(GoodsReceipt)} />
              <Route path="job-work-out" element={page(JobWorkOut)} />
              <Route path="procurement/spend-analytics" element={page(SpendAnalytics)} />
              <Route path="invoices" element={page(Invoices)} />
              <Route path="invoices/new" element={page(InvoiceCreate)} />
              <Route path="invoices/:id/edit" element={page(InvoiceCreate)} />
              <Route path="invoices/:id/eway" element={page(EwayBillForm)} />
              <Route path="docs/:kind" element={page(DocList)} />
              <Route path="leads" element={page(Leads)} />
              <Route path="email-docs" element={page(EmailDocs)} />
              <Route path="po-tracker" element={page(POTracker)} />
              <Route path="tenders" element={page(Tenders)} />
              <Route path="people" element={page(People)} />
              <Route path="customers" element={page(Customers)} />
              <Route path="suppliers" element={page(Suppliers)} />
              <Route path="qc" element={page(QC)} />
              <Route path="documents" element={page(Documents)} />
              <Route path="accounting" element={page(Accounting)} />
              <Route path="hr" element={page(HR)} />
              <Route path="marketing" element={page(MarketingDashboard)} />
              <Route path="marketing/posts" element={page(MarketingPosts)} />
              <Route path="marketing/comments" element={page(MarketingComments)} />
              <Route path="marketing/content" element={page(Marketing)} />
              <Route path="marketing/connections" element={page(MarketingConnections)} />
              <Route path="settings" element={page(Settings)} />
              <Route path="audit" element={page(AuditLog)} />
              <Route path="trial-requests" element={page(TrialRequests)} />
              <Route path="users" element={page(Users)} />
              <Route path="payments-in" element={page(PaymentIn)} />
              <Route path="payments-out" element={page(PaymentOut)} />
              <Route path="expenses" element={page(Expenses)} />
              <Route path="statements" element={page(PartyStatement)} />
              <Route path="proforma" element={page(ProformaInvoices)} />
              <Route path="sale-returns" element={page(SaleReturns)} />
              <Route path="purchase-returns" element={page(PurchaseReturns)} />
              <Route path="parts" element={page(Parts)} />
              <Route path="part-library" element={page(PartLibrary)} />
              <Route path="fixture-concept" element={page(FixtureStudio)} />
              <Route path="fixture-concept-classic" element={page(FixtureConcept)} />
              <Route path="cad-viewer" element={page(CADViewer)} />
              <Route path="drawing-to-cad" element={page(DrawingToCAD)} />
              <Route path="machining-quote" element={page(MachiningQuote)} />
              <Route path="machines" element={page(Machines)} />
              <Route path="planning" element={page(Planning)} />
              <Route path="costing" element={page(Costing)} />
              <Route path="iso" element={page(ISO)} />
              <Route path="recycle-bin" element={page(RecycleBin)} />
              <Route path="reset-data" element={page(ResetData)} />
              <Route path="gst-reports" element={page(GSTReports)} />
              <Route path="bank-cash" element={page(BankCash)} />
              <Route path="financial-statements" element={page(FinancialStatements)} />
              <Route path="doc-masters" element={page(DocMasters)} />
              <Route path="assistant" element={page(Assistant)} />
              <Route path="webhooks" element={page(Webhooks)} />
              <Route path="bulk-items" element={page(BulkItems)} />
              <Route path="reminders" element={page(Reminders)} />
              <Route path="scan/:entity/:id" element={page(Scan)} />
            </Route>
            <Route path="/worker" element={<Protected>{page(WorkerLayout)}</Protected>}>
              <Route index element={page(WorkerHome)} />
              <Route path="production" element={page(WorkerProduction)} />
              <Route path="qc" element={page(WorkerQC)} />
            </Route>
            <Route path="/m" element={<Protected instant><MobileLayout /></Protected>}>
              <Route index element={<MobileHome />} />
              <Route path="dashboard" element={<MobileDashboard />} />
              <Route path="items" element={<MobileItems />} />
              <Route path="menu" element={<MobileMenu />} />
              <Route path="marketing" element={page(MobileMarketing)} />
              <Route path="marketing/posts" element={page(MobilePosts)} />
              <Route path="marketing/posts/:id" element={page(MobilePost)} />
              <Route path="marketing/comments" element={page(MobileComments)} />
            </Route>
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
        <Toaster position="top-right" richColors offset={{ top: 64, right: 16 }} mobileOffset={{ top: 64, left: 12, right: 12 }} />
      </AuthProvider>
    </div>
  );
}

export default App;
