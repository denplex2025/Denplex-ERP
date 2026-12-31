import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import api from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { toast } from "sonner";
import { PageHeader, Card } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import { Facebook, Instagram, MessageCircle, CheckCircle2, CircleDashed, AlertTriangle, RefreshCw, Linkedin, Youtube, MapPin, Send } from "lucide-react";

// Where each Meta connection stands, and the few steps that can only be done on Meta's side.
// Nothing secret is shown or typed here: the Facebook and Instagram connection is made in
// Settings, Facebook & Instagram, and the webhook App Secret on Integrations / Webhooks.

function Row({ ok, warn, children }) {
  const Icon = ok ? CheckCircle2 : warn ? AlertTriangle : CircleDashed;
  const color = ok ? "text-emerald-600" : warn ? "text-amber-600" : "text-slate-400";
  return (
    <li className="flex items-start gap-2 text-sm text-slate-700 py-1">
      <Icon className={`w-4 h-4 mt-0.5 shrink-0 ${color}`} />
      <span>{children}</span>
    </li>
  );
}

const ago = (iso) => (iso ? new Date(iso).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "");

export default function MarketingConnections() {
  const { user } = useAuth();
  const [s, setS] = useState(null);
  const [posting, setPosting] = useState(null);
  const [busy, setBusy] = useState(false);
  const canManage = ["admin", "manager"].includes(user?.role);

  const load = async () => {
    try { const r = await api.get("/marketing/meta/status"); setS(r.data); }
    catch (e) { setS({ error: e?.response?.data?.detail || "Could not read the connection status" }); }
    try { const r = await api.get("/marketing/posts", { params: { limit: 1 }, silent: true }); setPosting(r.data?.connections || {}); }
    catch { setPosting(null); }
  };
  useEffect(() => { load(); }, []);

  const subscribe = async () => {
    setBusy(true);
    try {
      await api.post("/marketing/meta/subscribe-page");
      toast.success("Page comments, mentions and Lead Ads will now reach the ERP");
      load();
    } catch (e) { toast.error(e?.response?.data?.detail || "Meta refused the request"); }
    finally { setBusy(false); }
  };

  const fields = new Set(s?.page_subscribed_fields || []);
  const pageSubscribed = ["feed", "leadgen"].every((f) => fields.has(f));

  return (
    <div data-testid="marketing-connections">
      <PageHeader
        overline="Marketing"
        title="Connections"
        subtitle="What's connected for the Facebook Page, Instagram, WhatsApp Business, LinkedIn and YouTube, and what's left to do."
        actions={<Button variant="outline" className="rounded-sm" onClick={load}><RefreshCw className="w-4 h-4 mr-1" /> Check again</Button>}
      />

      {s?.error ? (
        <div className="mb-4 rounded-sm border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">Meta answered: {s.error}</div>
      ) : null}

      <div className="grid lg:grid-cols-3 gap-4 mb-6">
        <Card className="p-4">
          <div className="flex items-center gap-2 text-[15px] font-semibold text-slate-900 mb-2"><Facebook className="w-5 h-5 text-[#1877F2]" /> Facebook Page</div>
          <ul>
            <Row ok={s?.token_set}>{s?.token_set ? "Connected to Meta" : "Not connected to Meta yet"}</Row>
            <Row ok={!!s?.page}>{s?.page ? <>Reading <b>{s.page.name}</b></> : "No Page found yet"}</Row>
            <Row ok={pageSubscribed} warn={!!s?.page && !pageSubscribed}>
              {pageSubscribed ? "Comments, mentions and Lead Ads arrive live" : "Live comments and Lead Ads not switched on"}
            </Row>
            <Row ok={!!s?.last_event?.facebook}>{s?.last_event?.facebook ? `Last event ${ago(s.last_event.facebook)}` : "No live event received yet"}</Row>
          </ul>
          {user?.role === "admin" && !s?.token_set ? (
            <Link to="/app/settings?tab=meta" className="inline-block mt-3 text-sm text-red-700 hover:underline" data-testid="mkt-go-settings">Connect in Settings, Facebook & Instagram</Link>
          ) : null}
          {canManage && s?.page && !pageSubscribed ? (
            <Button className="mt-3 rounded-sm bg-red-600 hover:bg-red-700" onClick={subscribe} disabled={busy} data-testid="mkt-subscribe-page">
              Switch on live Page events
            </Button>
          ) : null}
        </Card>

        <Card className="p-4">
          <div className="flex items-center gap-2 text-[15px] font-semibold text-slate-900 mb-2"><Instagram className="w-5 h-5 text-[#C13584]" /> Instagram</div>
          <ul>
            <Row ok={!!s?.instagram}>{s?.instagram ? <>Reading <b>@{s.instagram.username}</b></> : "No Instagram professional account linked to the Page yet"}</Row>
            <Row ok={!!s?.last_event?.instagram}>{s?.last_event?.instagram ? `Last comment or mention ${ago(s.last_event.instagram)}` : "No live event received yet"}</Row>
          </ul>
          <p className="text-xs text-slate-500 mt-3">Instagram comments and mentions are switched on in the Meta app's Webhooks settings (Instagram: comments, mentions).</p>
        </Card>

        <Card className="p-4">
          <div className="flex items-center gap-2 text-[15px] font-semibold text-slate-900 mb-2"><MessageCircle className="w-5 h-5 text-[#25D366]" /> WhatsApp Business</div>
          <ul>
            <Row ok={!!s?.whatsapp?.waba_id}>{s?.whatsapp?.waba_id ? "WhatsApp Business account linked" : "WhatsApp Business account id not saved"}</Row>
            <Row ok={s?.whatsapp?.app_secret_set} warn={!s?.whatsapp?.app_secret_set}>{s?.whatsapp?.app_secret_set ? "Incoming events are signature-checked" : "App Secret not saved, so events are not signature-checked"}</Row>
            <Row ok={!!s?.last_event?.whatsapp}>{s?.last_event?.whatsapp ? `Last chat event ${ago(s.last_event.whatsapp)}` : "No chat event counted yet"}</Row>
          </ul>
          {user?.role === "admin" ? (
            <p className="text-xs text-slate-500 mt-3">Callback URL and App Secret: <Link to="/app/webhooks" className="text-red-700 hover:underline">Integrations, Webhooks</Link>. Subscribe the <b>messages</b> field so customer chats are counted.</p>
          ) : null}
        </Card>
      </div>


      {posting ? (
        <Card className="p-4 mb-6">
          <div className="flex items-center gap-2 text-[15px] font-semibold text-slate-900 mb-2"><Send className="w-5 h-5 text-slate-700" /> Posting approved posts</div>
          <ul className="grid md:grid-cols-2 gap-x-6">
            {[["instagram", "Instagram", Instagram, "#C13584"], ["facebook", "Facebook", Facebook, "#1877F2"], ["linkedin", "LinkedIn", Linkedin, "#0A66C2"],
              ["youtube", "YouTube", Youtube, "#FF0000"], ["google_business", "Google Business", MapPin, "#34A853"]].map(([k, label, Icon, color]) => (
              <Row key={k} ok={posting[k]?.ok} warn={posting[k] && !posting[k].ok}>
                <span className="inline-flex items-center gap-1.5"><Icon className="w-4 h-4" style={{ color }} /> <b>{label}</b></span>{" "}
                {posting[k]?.ok ? `ready, through ${posting[k].route === "meta" ? "the Meta connection" : "Windsor.ai"}` : posting[k]?.why}
              </Row>
            ))}
          </ul>
          {user?.role === "admin" ? (
            <Link to="/app/settings?tab=social" className="inline-block mt-2 text-sm text-red-700 hover:underline">Settings, Social posting</Link>
          ) : null}
        </Card>
      ) : null}

      <Card className="p-5">
        <h2 className="text-[15px] font-semibold text-slate-900">Steps on Meta's side</h2>
        <p className="text-sm text-slate-500 mb-3">Done once, by the business owner.</p>
        <ol className="list-decimal pl-5 space-y-1.5 text-sm text-slate-700">
          <li>In Meta Business Settings, make sure the Facebook Page, the Instagram professional account and the WhatsApp account are all owned by the Denplex business portfolio, and the Instagram account is linked to the Page.</li>
          <li>In the same Meta app the ERP already uses for WhatsApp, add the Facebook Login product and paste the Redirect URL shown in Settings, Facebook & Instagram under Valid OAuth Redirect URIs.</li>
          <li>In Settings, Facebook & Instagram, fill in the app's App ID (the App Secret saved for WhatsApp is reused) and press Connect with Facebook. Sign in with the account that manages the Page and allow what it asks.</li>
          <li>In the app's Webhooks settings, point the Page and Instagram products at the same callback URL the WhatsApp capture uses, then press "Switch on live Page events" above.</li>
          <li>Under Lead Access in Business Settings, allow the app to read Lead Ad leads.</li>
          <li>To post from Marketing, Posts: add the permissions pages_manage_posts and instagram_content_publish in the app's use cases (and in the Facebook Login for Business configuration, if one is used), then press Reconnect in Settings, Facebook & Instagram.</li>
          <li>To reply to Facebook comments from Marketing, Comments: add pages_read_user_content and pages_manage_engagement in the use case "Manage everything on your Page", then press Reconnect. Instagram replies use instagram_manage_comments, which is already asked for.</li>
        </ol>
      </Card>
    </div>
  );
}
