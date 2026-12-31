import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import api from "@/lib/api";
import { toast } from "sonner";
import { Card } from "@/components/erp/Primitives";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Facebook, Instagram, Linkedin, Youtube, MapPin, Save, CheckCircle2, AlertTriangle, CircleDashed, PlugZap } from "lucide-react";

// Settings > Social posting. Where approved posts go and how: Instagram and Facebook through the
// ERP's own Meta connection (Settings, Facebook & Instagram), LinkedIn, YouTube and Google
// Business through one Windsor.ai API key. Also the posting plan's slots, hashtags and contact line.
// The API key is sent to the server encrypted and never comes back; the field stays blank.

const PLATFORM = {
  instagram: { label: "Instagram", icon: Instagram, color: "#C13584" },
  facebook: { label: "Facebook", icon: Facebook, color: "#1877F2" },
  linkedin: { label: "LinkedIn", icon: Linkedin, color: "#0A66C2" },
  youtube: { label: "YouTube", icon: Youtube, color: "#FF0000" },
  google_business: { label: "Google Business", icon: MapPin, color: "#34A853" },
};
const ORDER = ["instagram", "facebook", "linkedin", "youtube", "google_business"];
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const SET_LABEL = { brand: "Brand", fixtures: "Jigs and fixtures", machining: "Machining", industries: "Industries", local: "Local", export: "Export" };

function Field({ label, hint, children }) {
  return (
    <div>
      <Label className="text-sm text-slate-700">{label}</Label>
      <div className="mt-1">{children}</div>
      {hint ? <p className="text-xs text-slate-500 mt-1">{hint}</p> : null}
    </div>
  );
}

function State({ c }) {
  if (!c) return null;
  if (c.ok === true) return <span className="inline-flex items-center gap-1 text-xs text-emerald-700"><CheckCircle2 className="w-3.5 h-3.5" /> Ready</span>;
  if (c.ok === null) return <span className="inline-flex items-center gap-1 text-xs text-slate-500"><CircleDashed className="w-3.5 h-3.5" /> {c.why}</span>;
  return <span className="inline-flex items-start gap-1 text-xs text-amber-700"><AlertTriangle className="w-3.5 h-3.5 mt-px shrink-0" /> {c.why}</span>;
}

export default function SocialSettings() {
  const [s, setS] = useState(null);
  const [key, setKey] = useState("");
  const [f, setF] = useState(null);
  const [busy, setBusy] = useState("");
  const [test, setTest] = useState(null);

  const take = (d) => {
    setS(d);
    setF({
      accounts: { ...d.accounts }, routes: { ...d.routes }, profile: { ...d.profile },
      default_platforms: [...d.default_platforms], ai_label: d.ai_label,
      slots: JSON.parse(JSON.stringify(d.slots)),
      hashtags: Object.fromEntries(Object.entries(d.hashtags).map(([k, v]) => [k, (v || []).join(" ")])),
    });
  };
  const load = async () => {
    try { take((await api.get("/settings/social-posting")).data); }
    catch (e) { setS({ error: e?.response?.data?.detail || "Could not load the posting settings" }); }
  };
  useEffect(() => { load(); }, []);

  if (!s) return <Card className="p-6 text-sm text-slate-500">Loading…</Card>;
  if (s.error) return <Card className="p-6 text-sm text-red-700">{s.error}</Card>;

  const save = async (extra = {}) => {
    setBusy("save");
    try {
      const body = {
        ...f, ...extra,
        windsor_api_key: key,
        hashtags: Object.fromEntries(Object.entries(f.hashtags).map(([k, v]) => [k, v.split(/[\s,]+/).filter(Boolean)])),
      };
      const r = await api.put("/settings/social-posting", body);
      take(r.data); setKey(""); setTest(null);
      toast.success("Posting settings saved");
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not save"); }
    finally { setBusy(""); }
  };
  const runTest = async () => {
    setBusy("test");
    try { setTest((await api.post("/settings/social-posting/test")).data); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not check the connections"); }
    finally { setBusy(""); }
  };

  const setAcc = (p, v) => setF((x) => ({ ...x, accounts: { ...x.accounts, [p]: v } }));
  const setRoute = (p, v) => setF((x) => ({ ...x, routes: { ...x.routes, [p]: v } }));
  const setProf = (k, v) => setF((x) => ({ ...x, profile: { ...x.profile, [k]: v } }));
  const toggleDefault = (p) => setF((x) => ({ ...x, default_platforms: x.default_platforms.includes(p) ? x.default_platforms.filter((y) => y !== p) : [...x.default_platforms, p] }));
  const toggleDay = (p, d) => setF((x) => {
    const days = x.slots[p]?.days || [];
    return { ...x, slots: { ...x.slots, [p]: { ...x.slots[p], days: days.includes(d) ? days.filter((y) => y !== d) : [...days, d].sort() } } };
  });
  const setTime = (p, t) => setF((x) => ({ ...x, slots: { ...x.slots, [p]: { ...x.slots[p], time: t } } }));
  const conn = test || s.connections;
  const needsMetaPerms = ["instagram", "facebook"].some((p) => f.routes[p] === "meta" && /permission/.test(s.connections?.[p]?.why || ""));

  return (
    <div className="space-y-4" data-testid="social-settings">
      <Card className="p-6">
        <h3 className="font-display text-lg font-semibold mb-1">Social posting</h3>
        <p className="text-sm text-slate-500 mb-4">
          Posts approved in Marketing, Posts go out from here. Instagram and Facebook use the Meta connection in{" "}
          <Link to="/app/settings?tab=meta" className="text-red-700 hover:underline">Facebook & Instagram</Link>; LinkedIn, YouTube and Google Business go through Windsor.ai.
        </p>

        <div className="grid md:grid-cols-2 gap-4 mb-5">
          <Field label="Windsor.ai API key"
            hint={<>In Windsor.ai, open Settings, API Access, copy the API key, and switch on write actions for the API there. {s.windsor_key_set ? <b>A key ending in {s.windsor_key_tail} is saved.</b> : "No key saved yet."}</>}>
            <Input type="password" autoComplete="off" className="rounded-sm" value={key} onChange={(e) => setKey(e.target.value)} placeholder={s.windsor_key_set ? "Leave blank to keep the saved key" : "Paste the API key"} />
          </Field>
          <div className="text-sm text-slate-600 bg-slate-50 rounded-sm px-3 py-2.5">
            Windsor.ai's free trial runs 30 days from when it was connected. After that LinkedIn, YouTube and Google Business need its Basic plan (3 platforms). Instagram and Facebook stay free on the Meta route.
          </div>
        </div>

        <div className="divide-y divide-slate-100 border-y border-slate-100">
          {ORDER.map((p) => {
            const P = PLATFORM[p];
            const options = s.route_options[p] || ["windsor"];
            return (
              <div key={p} className="py-3 grid md:grid-cols-12 gap-3 items-center">
                <div className="md:col-span-3 flex items-center gap-2 text-sm font-medium text-slate-800">
                  <P.icon className="w-4 h-4" style={{ color: P.color }} /> {P.label}
                </div>
                <div className="md:col-span-3">
                  {options.length > 1 ? (
                    <select className="h-9 w-full rounded-sm border border-slate-300 bg-white px-2 text-sm" value={f.routes[p]} onChange={(e) => setRoute(p, e.target.value)}>
                      <option value="meta">Meta connection (free)</option>
                      <option value="windsor">Windsor.ai</option>
                    </select>
                  ) : <span className="text-sm text-slate-500">Windsor.ai</span>}
                </div>
                <div className="md:col-span-3">
                  {f.routes[p] === "windsor" ? (
                    <Input className="rounded-sm h-9" value={f.accounts[p] || ""} onChange={(e) => setAcc(p, e.target.value)} placeholder="Windsor account id" />
                  ) : null}
                </div>
                <div className="md:col-span-3"><State c={conn?.[p]} /></div>
              </div>
            );
          })}
        </div>
        <p className="text-xs text-slate-500 mt-2">Account ids are the ones Windsor.ai shows for each connected account (for a Google Business location they start with locations/). Leave a platform empty if Denplex doesn't post there.</p>

        {needsMetaPerms ? (
          <div className="mt-4 text-sm text-amber-900 bg-amber-50 border-l-2 border-amber-400 px-3 py-2">
            To post to Instagram and Facebook directly, add <b>pages_manage_posts</b> (use case "Manage everything on your Page") and <b>instagram_content_publish</b> (use case "Manage messaging & content on Instagram") in the Meta app, add them to the Facebook Login for Business configuration if you use one, then press Reconnect in Facebook & Instagram.
          </div>
        ) : null}

        <div className="flex gap-2 mt-4">
          <Button className="rounded-sm bg-red-600 hover:bg-red-700" disabled={!!busy} onClick={() => save()}><Save className="w-4 h-4 mr-1.5" /> Save</Button>
          <Button variant="outline" className="rounded-sm" disabled={!!busy} onClick={runTest}><PlugZap className="w-4 h-4 mr-1.5" /> Check connections</Button>
        </div>
      </Card>

      <Card className="p-6">
        <h3 className="font-display text-lg font-semibold mb-1">Posting plan</h3>
        <p className="text-sm text-slate-500 mb-4">"Each platform at its best time" picks the next of these slots, in India time.</p>
        <div className="space-y-2">
          {ORDER.map((p) => {
            const P = PLATFORM[p];
            const slot = f.slots[p] || { days: [], time: "10:00" };
            return (
              <div key={p} className="flex flex-wrap items-center gap-2">
                <span className="w-40 inline-flex items-center gap-2 text-sm text-slate-800"><P.icon className="w-4 h-4" style={{ color: P.color }} /> {P.label}</span>
                {DAYS.map((d, i) => (
                  <button key={d} type="button" onClick={() => toggleDay(p, i)}
                    className={`text-xs px-2 py-1 rounded-sm border ${slot.days.includes(i) ? "bg-slate-900 text-white border-slate-900" : "border-slate-300 text-slate-500"}`}>{d}</button>
                ))}
                <Input type="time" className="rounded-sm h-8 w-28 ml-2" value={slot.time} onChange={(e) => setTime(p, e.target.value)} />
              </div>
            );
          })}
        </div>

        <div className="mt-5">
          <Label className="text-sm text-slate-700">New posts go to</Label>
          <div className="flex flex-wrap gap-4 mt-1.5">
            {ORDER.map((p) => (
              <label key={p} className="inline-flex items-center gap-1.5 text-sm">
                <input type="checkbox" className="accent-red-600" checked={f.default_platforms.includes(p)} onChange={() => toggleDefault(p)} /> {PLATFORM[p].label}
              </label>
            ))}
          </div>
        </div>

        <div className="grid md:grid-cols-3 gap-4 mt-5">
          <Field label="Website"><Input className="rounded-sm" value={f.profile.website || ""} onChange={(e) => setProf("website", e.target.value)} /></Field>
          <Field label="WhatsApp number shown in captions"><Input className="rounded-sm" value={f.profile.whatsapp || ""} onChange={(e) => setProf("whatsapp", e.target.value)} placeholder="+91 …" /></Field>
          <Field label="Company name"><Input className="rounded-sm" value={f.profile.company || ""} onChange={(e) => setProf("company", e.target.value)} /></Field>
        </div>
        <div className="grid md:grid-cols-3 gap-4 mt-4">
          <div className="md:col-span-2">
            <Field label="Closing line" hint="Every caption ends with this.">
              <Input className="rounded-sm" value={f.profile.cta_line || ""} onChange={(e) => setProf("cta_line", e.target.value)} />
            </Field>
          </div>
          <Field label="Email for enquiries" hint="Suggested comment replies give it to people who ask how to reach Denplex.">
            <Input className="rounded-sm" type="email" value={f.profile.email || ""} onChange={(e) => setProf("email", e.target.value)} placeholder="contact@denplex.co" data-testid="social-profile-email" />
          </Field>
        </div>

        <div className="mt-5">
          <Label className="text-sm text-slate-700">Hashtag sets</Label>
          <p className="text-xs text-slate-500 mb-2">Each post takes the brand set, its theme's set, then local and export tags: 12 on Instagram, 5 on Facebook and LinkedIn, 3 on YouTube.</p>
          <div className="grid md:grid-cols-2 gap-3">
            {Object.keys(SET_LABEL).map((k) => (
              <Field key={k} label={SET_LABEL[k]}>
                <Textarea rows={2} className="rounded-sm text-sm" value={f.hashtags[k] || ""} onChange={(e) => setF((x) => ({ ...x, hashtags: { ...x.hashtags, [k]: e.target.value } }))} />
              </Field>
            ))}
          </div>
        </div>

        <label className="flex items-center gap-2 mt-4 text-sm">
          <input type="checkbox" className="accent-red-600" checked={!!f.ai_label} onChange={(e) => setF((x) => ({ ...x, ai_label: e.target.checked }))} />
          Add Instagram's "AI info" label to posts sent through Windsor.ai (for reels made with AI)
        </label>

        <Button className="rounded-sm bg-red-600 hover:bg-red-700 mt-5" disabled={!!busy} onClick={() => save()}><Save className="w-4 h-4 mr-1.5" /> Save</Button>
      </Card>

      <CommentReplies />
    </div>
  );
}

const REPLY_PLATFORMS = ["facebook", "instagram", "linkedin", "youtube"];

/** Automatic comment replies. Off until an admin switches it on; switching on needs a second press. */
function CommentReplies() {
  const [c, setC] = useState(null);
  const [plats, setPlats] = useState(REPLY_PLATFORMS);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const load = async () => {
    try { const d = (await api.get("/settings/comment-replies")).data; setC(d); setPlats(d.auto_platforms); } catch { setC(false); }
  };
  useEffect(() => { load(); }, []);
  const put = async (auto) => {
    setBusy(true);
    try {
      const d = (await api.put("/settings/comment-replies", { auto, auto_platforms: plats })).data;
      setC((x) => ({ ...x, ...d })); setConfirm(false);
      toast.success(auto ? "Automatic replies are on" : "Automatic replies are off");
    } catch (e) { toast.error(e?.response?.data?.detail || "Couldn't save"); }
    finally { setBusy(false); }
  };
  if (c === false) return null;
  return (
    <Card className="p-5 mt-4" data-testid="comment-replies-settings">
      <h3 className="font-display text-lg font-semibold text-slate-900">Comment replies</h3>
      <p className="text-sm text-slate-600 mt-1">
        Every new comment on Facebook, Instagram, LinkedIn and YouTube gets an AI reply, ready on <Link to="/app/marketing/comments" className="text-red-700 hover:underline">Marketing, Comments</Link>.
        With automatic replies off, nothing goes out until someone presses Reply there.
      </p>
      {c ? (
        <>
          <p className={`mt-3 text-sm px-3 py-2 border-l-2 ${c.auto ? "bg-emerald-50 border-emerald-500 text-emerald-900" : "bg-slate-50 border-slate-300 text-slate-700"}`}>
            {c.auto ? `Automatic replies are on, since ${new Date(c.enabled_at).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" })}${c.enabled_by ? ` (switched on by ${c.enabled_by})` : ""}. ${c.auto_sent} sent so far.` : "Automatic replies are off."}
          </p>
          <div className="mt-3 text-sm text-slate-700">
            <p>When on, the ERP checks for new comments every 15 minutes and posts replies by itself, publicly, with no one checking them first, for:</p>
            <ul className="list-disc ml-5 mt-1">
              <li>thanks and praise</li>
              <li>people asking how to get in touch or describing a job (they get the enquiry email)</li>
            </ul>
            <p className="mt-1">Complaints, prices, delivery times, technical and other questions always wait for a person. Spam gets no reply. Only comments made after you switch it on are answered.</p>
          </div>
          <div className="mt-3 flex flex-wrap gap-4">
            {REPLY_PLATFORMS.map((p) => {
              const P = PLATFORM[p];
              return (
                <label key={p} className="inline-flex items-center gap-1.5 text-sm">
                  <input type="checkbox" className="accent-red-600" checked={plats.includes(p)} disabled={busy}
                    onChange={(e) => setPlats((x) => (e.target.checked ? [...x, p] : x.filter((y) => y !== p)))} />
                  <P.icon className="w-4 h-4" style={{ color: P.color }} />{P.label}
                </label>
              );
            })}
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-2">
            {c.auto ? (
              <>
                <Button variant="outline" className="rounded-sm" disabled={busy} onClick={() => put(true)}>Save platforms</Button>
                <Button variant="outline" className="rounded-sm" disabled={busy} onClick={() => put(false)} data-testid="comment-auto-off">Switch off</Button>
              </>
            ) : !confirm ? (
              <Button className="rounded-sm bg-red-600 hover:bg-red-700" disabled={busy || !plats.length} onClick={() => setConfirm(true)} data-testid="comment-auto-on">Switch on automatic replies</Button>
            ) : (
              <>
                <span className="text-sm text-slate-700">Replies will go out publicly as Denplex without anyone checking them.</span>
                <Button className="rounded-sm bg-red-600 hover:bg-red-700" disabled={busy} onClick={() => put(true)} data-testid="comment-auto-confirm">Yes, switch on</Button>
                <Button variant="ghost" className="rounded-sm" disabled={busy} onClick={() => setConfirm(false)}>Not yet</Button>
              </>
            )}
          </div>
        </>
      ) : <p className="mt-3 text-sm text-slate-500">Loading…</p>}
    </Card>
  );
}
