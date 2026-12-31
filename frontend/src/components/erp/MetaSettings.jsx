import { useEffect, useState } from "react";
import api from "@/lib/api";
import { toast } from "sonner";
import { Card } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Copy, Facebook, Instagram, Save } from "lucide-react";

// Settings > Facebook and Instagram. Connects the Denplex Page (and the Instagram account linked
// to it) so the Marketing dashboard shows real numbers. Two ways in:
//   1. Connect with Facebook: the admin signs in with Facebook and picks the Page. The ERP keeps
//      the Page's own token, which doesn't expire.
//   2. A System User token pasted into the form below (for businesses that prefer it).
// Secrets go to the server encrypted and are never sent back; the fields stay blank after saving.

const fmt = (iso) => (iso ? new Date(iso).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }) : "");

function Field({ label, hint, children }) {
  return (
    <div>
      <Label className="text-sm text-slate-700">{label}</Label>
      <div className="mt-1">{children}</div>
      {hint ? <p className="text-xs text-slate-500 mt-1">{hint}</p> : null}
    </div>
  );
}

export default function MetaSettings() {
  const [m, setM] = useState(null);
  const [form, setForm] = useState({ app_id: "", login_config_id: "", app_secret: "", system_token: "" });
  const [busy, setBusy] = useState("");
  const [showToken, setShowToken] = useState(false);

  const load = async () => {
    try {
      const r = await api.get("/settings/meta");
      setM(r.data);
      setForm((f) => ({ ...f, app_id: r.data.app_id || "", login_config_id: r.data.login_config_id || "" }));
    } catch (e) { setM({ error: e?.response?.data?.detail || "Could not load the Meta settings" }); }
  };

  useEffect(() => { load(); }, []);

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));

  const saveApp = async () => {
    setBusy("app");
    try {
      const r = await api.put("/settings/meta", { app_id: form.app_id, login_config_id: form.login_config_id, app_secret: form.app_secret });
      setM(r.data); setForm((f) => ({ ...f, app_secret: "" })); toast.success("App details saved");
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not save"); }
    finally { setBusy(""); }
  };

  const connect = async () => {
    setBusy("connect");
    try {
      if (form.app_id !== (m?.app_id || "") || form.app_secret || form.login_config_id !== (m?.login_config_id || "")) {
        await api.put("/settings/meta", { app_id: form.app_id, login_config_id: form.login_config_id, app_secret: form.app_secret });
      }
      const r = await api.get("/settings/meta/oauth/start");
      window.location.href = r.data.auth_url;
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not start Facebook sign-in"); setBusy(""); }
  };

  const saveToken = async () => {
    setBusy("token");
    try {
      const r = await api.put("/settings/meta", { system_token: form.system_token });
      setM(r.data); setForm((f) => ({ ...f, system_token: "" })); toast.success("Connected with the system user token");
    } catch (e) { toast.error(e?.response?.data?.detail || "Meta didn't accept the token"); }
    finally { setBusy(""); }
  };

  const pickPage = async (id) => {
    setBusy("page");
    try { const r = await api.put("/settings/meta", { page_id: id }); setM(r.data); toast.success("Page changed"); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not switch Page"); }
    finally { setBusy(""); }
  };

  const disconnect = async () => {
    if (!window.confirm("Disconnect Facebook and Instagram? The Marketing dashboard goes back to sample numbers.")) return;
    setBusy("disconnect");
    try { await api.post("/settings/meta/disconnect"); toast.success("Disconnected"); load(); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not disconnect"); }
    finally { setBusy(""); }
  };

  const copy = (t) => { navigator.clipboard?.writeText(t); toast.success("Copied"); };

  if (!m) return <Card className="p-6 text-sm text-slate-500">Loading…</Card>;
  if (m.error) return <Card className="p-6 text-sm text-red-700">{m.error}</Card>;

  const secretReady = m.app_secret_set || m.webhook_app_secret_set || !!form.app_secret;
  const canConnect = !!form.app_id && secretReady;
  const fromRailway = m.connected && m.source === "railway";

  return (
    <div className="space-y-4">
      <Card className="p-6">
        {m.connected && !fromRailway ? (
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <h3 className="text-[15px] font-semibold text-slate-900">Connected</h3>
              <ul className="mt-2 space-y-1.5 text-sm text-slate-700">
                <li className="flex items-center gap-2"><Facebook className="w-4 h-4 text-[#1877F2]" /> {m.page?.name || "Facebook Page"}</li>
                <li className="flex items-center gap-2">
                  <Instagram className="w-4 h-4 text-[#C13584]" />
                  {m.instagram?.username ? `@${m.instagram.username}` : <span className="text-slate-500">No Instagram account is linked to this Page</span>}
                </li>
              </ul>
              <p className="text-xs text-slate-500 mt-3">
                {m.how === "system_user" ? "With a system user token" : "With Facebook sign-in"}
                {m.connected_by ? ` by ${m.connected_by}` : ""}{m.connected_at ? ` on ${fmt(m.connected_at)}` : ""}.
                {" "}The Page's own token is kept, so this doesn't need renewing.
              </p>
              {m.missing_permissions?.length ? (
                <div className="mt-3 text-sm text-amber-900 bg-amber-50 border-l-2 border-amber-400 px-3 py-2 max-w-xl" data-testid="meta-missing-perms">
                  <p className="font-medium">Facebook didn't give the ERP {m.missing_permissions.length === 1 ? "one permission" : `${m.missing_permissions.length} permissions`}, so some numbers stay empty.</p>
                  <p className="mt-1">Add {m.missing_permissions.length === 1 ? "it" : "them"} in the Meta app under Use cases, Customize, then press Reconnect:</p>
                  <ul className="mt-1.5 space-y-1">
                    {m.missing_permissions.map((p) => (
                      <li key={p.permission}><code className="text-[12px]">{p.permission}</code> for {p.for}, in <span className="whitespace-nowrap">{p.use_case}</span></li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {m.subscribe_error ? (
                <p className="text-xs text-amber-800 mt-2">Live comments and ad leads aren't switched on yet: {m.subscribe_error}</p>
              ) : null}
            </div>
            <div className="flex flex-col gap-2 items-end">
              {m.pages?.length > 1 ? (
                <select
                  value={m.page?.id || ""}
                  onChange={(e) => pickPage(e.target.value)}
                  disabled={busy === "page"}
                  className="h-9 rounded-sm border border-slate-300 bg-white px-2 text-sm"
                  aria-label="Facebook Page"
                >
                  {m.pages.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                </select>
              ) : null}
              <div className="flex gap-2">
                <Button variant="outline" className="rounded-sm" onClick={connect} disabled={!canConnect || !!busy}>Reconnect</Button>
                <Button variant="outline" className="rounded-sm text-red-700" onClick={disconnect} disabled={!!busy}>Disconnect</Button>
              </div>
            </div>
          </div>
        ) : (
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="max-w-xl">
              <h3 className="text-[15px] font-semibold text-slate-900">Connect the Denplex Facebook Page and Instagram</h3>
              <p className="text-sm text-slate-600 mt-1">
                Sign in with the Facebook account that manages the Page and choose the Page when asked. The Instagram account
                linked to it comes along. Followers, reach, posts, comments and ad leads then show on the Marketing dashboard.
              </p>
              {fromRailway ? <p className="text-xs text-slate-500 mt-2">A token set on the server is in use now. Connecting here replaces it.</p> : null}
            </div>
            <Button className="rounded-sm bg-[#1877F2] hover:bg-[#166FE0] text-white" onClick={connect} disabled={!canConnect || !!busy} data-testid="meta-connect">
              <Facebook className="w-4 h-4 mr-2" /> {busy === "connect" ? "Opening Facebook…" : "Connect with Facebook"}
            </Button>
          </div>
        )}
        {!canConnect ? (
          <p className="text-sm text-amber-800 bg-amber-50 border-l-2 border-amber-400 px-3 py-2 mt-4">
            Fill in the Meta app details below once, then the Connect button works.
          </p>
        ) : null}
      </Card>

      <Card className="p-6">
        <h3 className="text-[15px] font-semibold text-slate-900">Meta app</h3>
        <p className="text-sm text-slate-600 mt-1">
          The same Meta app the ERP already uses for WhatsApp. Find these under App settings, Basic, on developers.facebook.com.
        </p>
        <details className="mt-2 mb-4 text-sm text-slate-600">
          <summary className="cursor-pointer text-slate-700">Permissions the app needs before you connect</summary>
          <p className="mt-2">In the Meta app, open Use cases and press Customize on each one below, then Add next to each permission. If Facebook shows "Invalid Scopes" when you connect, one of these is missing.</p>
          <ul className="mt-2 space-y-1">
            <li><b>Manage everything on your Page:</b> pages_show_list, pages_read_engagement, read_insights, pages_manage_metadata, business_management, pages_manage_posts, pages_read_user_content, pages_manage_engagement</li>
            <li><b>Manage messaging &amp; content on Instagram</b>, under API setup with Facebook Login: instagram_basic, instagram_manage_insights, instagram_manage_comments, instagram_content_publish</li>
            <li><b>Capture &amp; manage ad leads with Marketing API:</b> leads_retrieval</li>
          </ul>
        </details>
        <div className="grid md:grid-cols-2 gap-4">
          <Field label="App ID">
            <Input value={form.app_id} onChange={set("app_id")} className="rounded-sm" inputMode="numeric" data-testid="meta-app-id" />
          </Field>
          <Field
            label="App Secret"
            hint={m.app_secret_set ? "Saved. Leave blank to keep it." : m.webhook_app_secret_set ? "Leave blank to use the App Secret already saved for WhatsApp." : "Shown once you press Show next to App Secret on Meta's page."}
          >
            <Input type="password" value={form.app_secret} onChange={set("app_secret")} placeholder={m.app_secret_set ? "••••••••" : ""} className="rounded-sm" autoComplete="new-password" data-testid="meta-app-secret" />
          </Field>
          <Field label="Login configuration ID (optional)" hint="Only if the app is a Business app using Facebook Login for Business.">
            <Input value={form.login_config_id} onChange={set("login_config_id")} className="rounded-sm" inputMode="numeric" />
          </Field>
          <Field label="Redirect URL" hint="Add this under Facebook Login, Settings, Valid OAuth Redirect URIs in the Meta app.">
            <div className="flex gap-2">
              <Input value={m.redirect_uri} readOnly className="rounded-sm text-slate-600" onFocus={(e) => e.target.select()} />
              <Button variant="outline" className="rounded-sm shrink-0" onClick={() => copy(m.redirect_uri)} aria-label="Copy redirect URL"><Copy className="w-4 h-4" /></Button>
            </div>
          </Field>
        </div>
        <div className="mt-4">
          <Button variant="outline" className="rounded-sm" onClick={saveApp} disabled={busy === "app"}><Save className="w-4 h-4 mr-1.5" /> Save app details</Button>
        </div>
      </Card>

      <Card className="p-6">
        <button type="button" className="text-sm text-slate-700 hover:text-slate-900 underline underline-offset-2" onClick={() => setShowToken((v) => !v)} aria-expanded={showToken}>
          Connect with a system user token instead
        </button>
        {showToken ? (
          <div className="mt-4 max-w-xl">
            <p className="text-sm text-slate-600 mb-3">
              In Meta Business Settings, open System users, assign the Page and the Instagram account to a system user, and generate a
              token that doesn't expire. Paste it here; it's stored encrypted and never shown again.
            </p>
            <Field label="System user token">
              <Input type="password" value={form.system_token} onChange={set("system_token")} className="rounded-sm" autoComplete="off" data-testid="meta-system-token" />
            </Field>
            <Button className="mt-3 rounded-sm" onClick={saveToken} disabled={!form.system_token || busy === "token"}>
              {busy === "token" ? "Checking with Meta…" : "Connect with this token"}
            </Button>
          </div>
        ) : null}
      </Card>
    </div>
  );
}
