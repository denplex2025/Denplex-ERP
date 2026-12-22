// AI Fixture Concept generator, v2 (Dec 2026).
//
// Built to get the concept right the first time: the part's real faces and holes are read from
// its STEP file, the engineer confirms datums and the job, and the AI is only called once nothing
// that decides the design is missing. The ERP then checks the AI's scheme with arithmetic (3-2-1,
// pins, clamping force, tool access, machine fit), lets the AI fix hard errors once, builds a
// real 3D model, and waits for an engineer's approval. Edits in the scheme table rebuild for free;
// a revision in words costs one small AI call. The old generator stays at /app/fixture-concept-classic.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import api from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { PageHeader, Card, Th, Td, Empty, fmtDate } from "@/components/erp/Primitives";
import { AlertTriangle, CheckCircle2, ChevronDown, ChevronRight, CircleDashed, Download, ImagePlus, Loader2, Plus, Rotate3d, Settings2, Sparkles, Trash2, Upload, Wrench, XCircle } from "lucide-react";
import { toast } from "sonner";

const O3DV_SRC = "https://cdn.jsdelivr.net/npm/online-3d-viewer@0.18.0/build/engine/o3dv.min.js";
const OPS = [["milling", "VMC milling"], ["drilling", "Drilling"], ["turning", "Turning"], ["grinding", "Grinding"],
  ["welding", "Welding"], ["brazing", "Brazing"], ["assembly", "Assembly"], ["inspection", "Inspection"], ["leak_test", "Leak test"]];
const MACHINING = new Set(["milling", "drilling", "turning", "grinding"]);
const CLAMPING = [["manual", "Manual"], ["hydraulic", "Hydraulic"], ["pneumatic", "Pneumatic"]];
const LOC_TYPES = ["rest_pad", "round_pin", "diamond_pin", "side_stop", "v_block", "cradle_post", "comb_bar", "finger_plate", "finger_l"];
const BRAZING_STYLES = [["finger", "Separate finger plates"], ["top_bar", "One top bar"]];
const PART_ANGLES = [["auto", "Auto"], ["30", "30° lean"], ["90", "90°, upright"]];
const MAX_REFS = 4;
const SUP_TYPES = ["work_support", "adjustable_screw", "spring_support"];
const CLAMP_TYPES = ["swing_clamp", "strap_clamp", "screw_clamp", "cam_clamp", "wedge_clamp", "toggle_clamp", "push_cylinder"];
const MAKE_OR_BUY = [["made", "Make in-house"], ["bought", "Bought toggle clamps"], ["either", "Either, AI picks"]];
const nice = (s) => String(s || "").replace(/_/g, " ");
const rs = (n) => (n == null ? "—" : `₹${Math.round(n).toLocaleString("en-IN")}`);
const fileToB64 = (f) => new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsDataURL(f); });

const Field = ({ label, hint, children }) => (
  <label className="block">
    <span className="text-[13px] font-medium text-slate-600">{label}</span>
    <div className="mt-1">{children}</div>
    {hint && <span className="text-xs text-slate-500 mt-1 block">{hint}</span>}
  </label>
);

const Pills = ({ options, value, onChange, testid }) => (
  <div className="flex flex-wrap gap-1.5" data-testid={testid}>
    {options.map(([v, l]) => (
      <button key={v} type="button" onClick={() => onChange(v)}
        className={`h-10 px-3 rounded-md border text-sm ${value === v ? "border-red-600 bg-red-50 text-red-800 font-semibold" : "border-slate-300 bg-white hover:bg-slate-50"}`}>{l}</button>
    ))}
  </div>
);

const SEV = {
  ERROR: { cls: "text-red-700", icon: XCircle, label: "Error" },
  WARN: { cls: "text-amber-700", icon: AlertTriangle, label: "Look" },
  NOT_CHECKED: { cls: "text-slate-500", icon: CircleDashed, label: "Not checked" },
  OK: { cls: "text-green-700", icon: CheckCircle2, label: "Pass" },
};

const REVIEW_LABEL = { draft: "Draft, waiting for engineer check", checked: "Checked", approved: "Approved", rejected: "Sent back" };
const REVIEW_CLS = { draft: "bg-amber-100 text-amber-900", checked: "bg-sky-100 text-sky-900", approved: "bg-green-100 text-green-900", rejected: "bg-slate-200 text-slate-800" };

export default function FixtureStudio() {
  const [view, setView] = useState({ name: "list" });
  const [settingsOpen, setSettingsOpen] = useState(false);
  return (
    <div className="pb-12">
      {view.name === "list" && <ConceptList onNew={() => setView({ name: "new" })} onOpen={(id) => setView({ name: "concept", id })} onSettings={() => setSettingsOpen(true)} />}
      {view.name === "new" && <NewConcept onBack={() => setView({ name: "list" })} onStarted={(id) => setView({ name: "concept", id })} onSettings={() => setSettingsOpen(true)} />}
      {view.name === "concept" && <ConceptView id={view.id} onBack={() => setView({ name: "list" })} />}
      <PartsDialog open={settingsOpen} onOpenChange={setSettingsOpen} />
    </div>
  );
}

// ------------------------------------------------------------------ list

function ConceptList({ onNew, onOpen, onSettings }) {
  const [rows, setRows] = useState(null);
  useEffect(() => { api.get("/fixture/v2/concepts").then((r) => setRows(r.data || [])).catch(() => setRows([])); }, []);
  return (
    <>
      <PageHeader overline="Production" title="AI fixture concepts"
        subtitle="Upload the part's STEP file, confirm the datums and the job, and get a checked fixture concept with a 3D model, parts list and cost for an engineer to approve."
        actions={<>
          <Button variant="outline" onClick={onSettings}><Settings2 className="h-4 w-4 mr-1" /> Parts and prices</Button>
          <Button onClick={onNew} className="bg-red-600 hover:bg-red-700" data-testid="fx-new"><Plus className="h-4 w-4 mr-1" /> New concept</Button>
        </>} />
      <Card className="overflow-x-auto">
        {rows === null ? <div className="p-6 text-sm text-slate-500 flex items-center gap-2"><Loader2 className="h-4 w-4 animate-spin" /> Loading…</div>
          : !rows.length ? <Empty label="No fixture concepts yet. Start one with New concept." />
          : (
            <table className="w-full text-sm">
              <thead><tr><Th>Concept</Th><Th>Part</Th><Th>Operation</Th><Th>Status</Th><Th>Checks</Th><Th className="text-right">AI cost</Th><Th>Updated</Th></tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} className="hover:bg-slate-50 cursor-pointer" onClick={() => onOpen(r.id)}>
                    <Td className="font-medium text-slate-900">{r.code}<span className="text-slate-500 font-normal"> · rev {r.revision || 0}</span></Td>
                    <Td>{r.part_name || "—"}{r.customer ? <span className="text-slate-500"> · {r.customer}</span> : null}</Td>
                    <Td>{nice(r.operation)}</Td>
                    <Td>{r.status === "designing" ? <span className="text-sky-700">Designing: {r.stage}</span>
                      : r.status === "failed" ? <span className="text-red-700">Failed</span>
                      : <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${REVIEW_CLS[r.review?.status || "draft"]}`}>{REVIEW_LABEL[r.review?.status || "draft"]}</span>}</Td>
                    <Td>{r.checks?.counts ? (r.checks.counts.error ? <span className="text-red-700">{r.checks.counts.error} errors</span> : <span className="text-green-700">No errors</span>) : "—"}</Td>
                    <Td className="text-right tabular-nums">{rs(r.ai_cost_inr_total)}<span className="text-slate-500"> · {r.ai_runs_count || 0} runs</span></Td>
                    <Td>{fmtDate(r.updated_at)}</Td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
      </Card>
      <p className="text-xs text-slate-500 mt-3">The earlier generator is still at <Link className="underline" to="/app/fixture-concept-classic">the classic page</Link> until this one is settled.</p>
    </>
  );
}

// ------------------------------------------------------------------ new concept

function faceSummary(feat, d) {
  const fm = Object.fromEntries((feat?.faces || []).map((x) => [x.id, x]));
  const word = { "faces down": "bottom", "faces up": "top", "faces +X": "right", "faces -X": "left", "faces +Y": "back", "faces -Y": "front", angled: "angled" };
  const desc = (id) => { const x = fm[id]; return x ? `${word[x.label] || x.label} face, ${x.id} (${x.extent.filter((v) => v > 0).join(" × ")} mm)` : ""; };
  if (!d?.a) return "The AI will choose the faces when it designs. You can correct them afterwards.";
  let t = `Sits on the ${desc(d.a)}`;
  if (d.b) t += `, pushed against the ${desc(d.b)}`;
  return t + ". This is the ERP's first pick; the AI checks it against the part.";
}

function RefThumb({ id, mime }) {
  const [src, setSrc] = useState("");
  useEffect(() => {
    if (mime === "application/pdf") return;
    let live = true;
    api.get(`/fixture/v2/references/${id}/file`, { silent: true }).then((r) => { if (live) setSrc(`data:${r.data.mime};base64,${r.data.data}`); }).catch(() => {});
    return () => { live = false; };
  }, [id, mime]);
  if (mime === "application/pdf") return <div className="h-10 w-10 shrink-0 grid place-items-center rounded border border-slate-200 text-[10px] text-slate-500">PDF</div>;
  return src ? <img src={src} alt="" className="h-10 w-10 shrink-0 object-cover rounded border border-slate-200" /> : <div className="h-10 w-10 shrink-0 rounded bg-slate-100" />;
}

function NewConcept({ onBack, onStarted, onSettings }) {
  const [machines, setMachines] = useState([]);
  const [settings, setSettings] = useState(null);
  const [stepB64, setStepB64] = useState("");
  const [stepName, setStepName] = useState("");
  const [drawing, setDrawing] = useState({ b64: "", mime: "", name: "" });
  const [feat, setFeat] = useState(null);
  const [views, setViews] = useState([]);
  const [reading, setReading] = useState(false);
  const [ready, setReady] = useState(null);
  const [busy, setBusy] = useState(false);
  const [facesOpen, setFacesOpen] = useState(false);
  const [refs, setRefs] = useState([]);            // this part's own concept or reference photos
  const [library, setLibrary] = useState([]);      // saved Denplex references for the chosen operation
  const [refIds, setRefIds] = useState([]);
  const [f, setF] = useState({
    part_name: "", customer: "", material: "", operation: "milling", machine_id: "", clamping: "hydraulic",
    pressure_bar: "", batch_qty: "", stations: "", part_tol_mm: "", tool_dia_mm: "", ap_mm: "",
    make_or_buy: "either", brazing_style: "finger", check_holes: false, part_angle: "auto",
    part_flexible: false, machined_text: "", notes: "", datums: { a: "", b: "", c: "" },
    machined_faces: [], machined_holes: [], part_size_mm: { x: "", y: "", z: "" },
  });
  const set = (k, v) => setF((p) => ({ ...p, [k]: v }));

  useEffect(() => {
    api.get("/machines").then((r) => setMachines((Array.isArray(r.data) ? r.data : []).filter((m) => m.is_active !== false))).catch(() => {});
    api.get("/fixture/v2/settings").then((r) => setSettings(r.data)).catch(() => {});
  }, []);
  useEffect(() => {
    setRefIds([]);
    api.get(`/fixture/v2/references?operation=${f.operation}`).then((r) => setLibrary(Array.isArray(r.data) ? r.data : [])).catch(() => setLibrary([]));
  }, [f.operation]);
  useEffect(() => {
    if (!settings) return;
    setF((p) => (p.pressure_bar ? p : { ...p, pressure_bar: p.clamping === "pneumatic" ? settings.pneumatic_bar : settings.hydraulic_bar }));
  }, [settings]);

  const onStep = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setReading(true); setFeat(null); setViews([]);
    try {
      const b64 = await fileToB64(file);
      setStepB64(b64); setStepName(file.name);
      const r = await api.post("/fixture/v2/part", { step_base64: b64 });
      const ft = r.data?.features;
      setFeat(ft); setViews(r.data?.views || []);
      const sd = ft?.suggested_datums || {};
      setF((p) => ({ ...p, datums: { a: sd.a || "", b: sd.b || "", c: sd.c || "" }, machined_faces: [], machined_holes: [],
        part_name: p.part_name || file.name.replace(/\.(step|stp)$/i, "") }));
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Could not read the STEP file.");
      setStepB64(""); setStepName("");
    }
    setReading(false);
  };

  const onDrawing = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setDrawing({ b64: await fileToB64(file), mime: file.type || "application/pdf", name: file.name });
  };

  const onRefs = async (e) => {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    const room = MAX_REFS - refs.length - refIds.length;
    if (files.length > room) toast.error(`Up to ${MAX_REFS} photos per concept; ${room > 0 ? `${room} more fit` : "remove one first"}.`);
    const add = [];
    for (const file of files.slice(0, Math.max(room, 0))) {
      if (file.size > 4 * 1024 * 1024) { toast.error(`${file.name} is over 4 MB. Send a smaller photo.`); continue; }
      add.push({ data: await fileToB64(file), mime: file.type || "image/jpeg", name: file.name, note: "" });
    }
    setRefs((p) => [...p, ...add]);
  };
  const saveRefToLibrary = async (i) => {
    const r = refs[i];
    try {
      const res = await api.post("/fixture/v2/references", { operation: f.operation, title: f.part_name || r.name, note: r.note, data: r.data, mime: r.mime, name: r.name });
      setLibrary((p) => [res.data, ...p]);
      toast.success("Saved. It will be offered for the next " + nice(f.operation) + " fixture.");
    } catch (err) { toast.error(err?.response?.data?.detail || "Could not save (managers and admins only)."); }
  };
  const toggleLib = (id) => setRefIds((p) => (p.includes(id) ? p.filter((x) => x !== id) : (p.length + refs.length < MAX_REFS ? [...p, id] : (toast.error(`Up to ${MAX_REFS} photos per concept.`), p))));

  const inputs = useMemo(() => ({ ...f, has_drawing: !!drawing.b64, part_file_name: stepName,
    reference_ids: refIds, reference_count: refs.length + refIds.length,
    batch_qty: f.batch_qty === "" ? null : Number(f.batch_qty), pressure_bar: f.clamping === "manual" ? null : Number(f.pressure_bar) || null,
    stations: f.stations === "" ? null : Number(f.stations), part_tol_mm: f.part_tol_mm === "" ? null : Number(f.part_tol_mm),
    tool_dia_mm: f.tool_dia_mm === "" ? null : Number(f.tool_dia_mm), ap_mm: f.ap_mm === "" ? null : Number(f.ap_mm) }), [f, drawing.b64, stepName, refIds, refs.length]);

  // Readiness is checked on the server's rules as the form changes, so the button only lights up
  // when the AI has everything it needs.
  useEffect(() => {
    const t = setTimeout(() => {
      api.post("/fixture/v2/readiness", { inputs, features: feat }, { silent: true }).then((r) => setReady(r.data)).catch(() => {});
    }, 350);
    return () => clearTimeout(t);
  }, [inputs, feat]);

  const toggle = (k, id) => setF((p) => ({ ...p, [k]: p[k].includes(id) ? p[k].filter((x) => x !== id) : [...p[k], id] }));
  const setDatum = (d, id) => setF((p) => {
    const nd = { ...p.datums };
    Object.keys(nd).forEach((k) => { if (nd[k] === id) nd[k] = ""; });
    nd[d] = id;
    return { ...p, datums: nd };
  });

  const generate = async () => {
    setBusy(true);
    try {
      const r = await api.post("/fixture/v2/generate", { inputs: { ...inputs, features: feat }, step_base64: stepB64,
        drawing_base64: drawing.b64, drawing_mime: drawing.mime, references: refs });
      toast.success("Designing. This takes one to three minutes.");
      onStarted(r.data.id);
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Could not start the design.");
    }
    setBusy(false);
  };

  return (
    <>
      <PageHeader overline={<button className="hover:underline" onClick={onBack}>AI fixture concepts</button>} title="New fixture concept"
        subtitle="Everything the design depends on is asked here first, so the first concept is the right one." />
      <div className="flex flex-wrap gap-5 items-start">
        <div className="flex-[999_1_560px] min-w-0 flex flex-col gap-4">
          <Card className="p-4">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="text-[17px] font-semibold">Part</h2>
              {feat && <span className="text-sm text-green-700">{stepName} read · {feat.bbox_mm.x} × {feat.bbox_mm.y} × {feat.bbox_mm.z} mm</span>}
            </div>
            <div className="grid sm:grid-cols-2 gap-3 mt-3">
              <Field label="3D model (STEP), strongly preferred">
                <label className="flex items-center gap-2 h-11 px-3 border border-dashed border-slate-300 rounded-md cursor-pointer hover:bg-slate-50 text-sm">
                  {reading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
                  <span className="truncate">{reading ? "Reading faces and holes…" : stepName || "Choose .step / .stp"}</span>
                  <input type="file" accept=".step,.stp" className="sr-only" onChange={onStep} />
                </label>
              </Field>
              <Field label="Drawing (PDF or image), for tolerances and notes">
                <label className="flex items-center gap-2 h-11 px-3 border border-dashed border-slate-300 rounded-md cursor-pointer hover:bg-slate-50 text-sm">
                  <Upload className="h-4 w-4" /><span className="truncate">{drawing.name || "Optional"}</span>
                  <input type="file" accept=".pdf,image/*" className="sr-only" onChange={onDrawing} />
                </label>
              </Field>
            </div>
            {!feat && drawing.b64 && (
              <div className="grid grid-cols-3 gap-3 mt-3">
                {["x", "y", "z"].map((k) => (
                  <Field key={k} label={`Part size ${k.toUpperCase()} (mm)`}>
                    <Input type="number" value={f.part_size_mm[k]} onChange={(e) => set("part_size_mm", { ...f.part_size_mm, [k]: e.target.value })} />
                  </Field>
                ))}
              </div>
            )}
            {views.length > 0 && (
              <div className="grid grid-cols-3 gap-2 mt-3">
                {views.map((v, i) => <img key={i} src={`data:image/png;base64,${v}`} alt={["Iso view", "Top view", "Right view"][i]} className="border border-slate-200 rounded bg-white w-full" />)}
              </div>
            )}
            {feat && (
              <>
                {feat.tubes && ["brazing", "welding"].includes(f.operation) ? (
                  <div className="mt-4 rounded-md border border-green-200 bg-green-50 px-3 py-2.5 text-sm" data-testid="fx-tube-plan">
                    <div className="font-medium text-green-900">Pipe with child tubes: your standard brazing fixture</div>
                    <div className="text-green-900 mt-0.5">Main pipe Ø{feat.tubes.main_od}{feat.tubes.legs?.length > 1 ? " (U shape)" : ""} with {feat.tubes.children?.length} child tube{feat.tubes.children?.length === 1 ? "" : "s"}. {f.brazing_style === "top_bar"
                      ? "The ERP lays it on U-slot posts with the child tubes held in one slotted top bar, sized from the part itself."
                      : "The ERP cuts everything from 10 mm MS on the laser: a base with most of it cut away, and a slotted finger plate for the main pipe and for each child tube's end."} No AI is needed, so it costs nothing.</div>
                    <div className="mt-2.5 text-[13px] font-medium text-green-900">Tube holders</div>
                    <div className="mt-1" data-testid="fx-brazing-style"><Pills options={BRAZING_STYLES} value={f.brazing_style} onChange={(v) => set("brazing_style", v)} /></div>
                    <div className="mt-2.5 text-[13px] font-medium text-green-900">Part angle</div>
                    <div className="mt-1" data-testid="fx-part-angle"><Pills options={PART_ANGLES} value={f.part_angle} onChange={(v) => set("part_angle", v)} /></div>
                    <div className="mt-1 text-xs text-green-800">
                      {f.part_angle === "auto"
                        ? `Small assemblies (up to 400 mm) lean the child tubes back 30°, so the flux spreads, they stay seated and the brazer sees the joints. Bigger ones stand them at 90°, brazed from the top.${ready?.tubes?.angle ? ` This one: ${ready.tubes.angle.lean_deg ? "30° lean" : "90°, upright"} (${ready.tubes.angle.size_mm} mm).` : ""}`
                        : f.part_angle === "30" ? "Child tubes lean back 30°." : "Child tubes stand at 90°, brazed from the top."}
                    </div>
                    <label className="mt-2.5 flex items-center gap-2 text-[13px] text-green-900" data-testid="fx-check-holes"><input type="checkbox" checked={!!f.check_holes} onChange={(e) => set("check_holes", e.target.checked)} className="h-4 w-4 accent-red-600" /> Add a row of holes to check the part after brazing</label>
                  </div>
                ) : (
                <div className="mt-4 rounded-md border border-slate-200 bg-slate-50 px-3 py-2.5 text-sm">
                  <div className="font-medium text-slate-800">How the AI will hold it</div>
                  <div className="text-slate-700 mt-0.5">{faceSummary(feat, f.datums)}</div>
                  <button type="button" onClick={() => setFacesOpen((v) => !v)} className="mt-1.5 inline-flex items-center gap-1 text-[13px] text-red-700 hover:underline" data-testid="fx-faces-toggle">
                    {facesOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />} Change the faces (optional)
                  </button>
                </div>
                )}
                {facesOpen && (<>
                <p className="text-xs text-slate-500 mt-3 mb-2">A is the face it sits on, B the face it is pushed against, C the third. Tick a face only if it gets machined in this setup. You can leave all of this as it is.</p>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm min-w-[560px]">
                    <thead><tr><Th>Face</Th><Th>Faces</Th><Th>Size (mm)</Th><Th className="text-center">A</Th><Th className="text-center">B</Th><Th className="text-center">C</Th><Th className="text-center">Machined</Th></tr></thead>
                    <tbody>
                      {feat.faces.map((fc) => (
                        <tr key={fc.id}>
                          <Td className="font-medium">{fc.id}</Td>
                          <Td>{fc.label}</Td>
                          <Td className="tabular-nums">{fc.extent.filter((v) => v > 0).join(" × ")}</Td>
                          {["a", "b", "c"].map((d) => (
                            <Td key={d} className="text-center"><input type="radio" aria-label={`${fc.id} as datum ${d.toUpperCase()}`} name={`datum-${d}`} checked={f.datums[d] === fc.id} onChange={() => setDatum(d, fc.id)} className="h-4 w-4 accent-red-600" /></Td>
                          ))}
                          <Td className="text-center"><input type="checkbox" aria-label={`${fc.id} machined`} checked={f.machined_faces.includes(fc.id)} onChange={() => toggle("machined_faces", fc.id)} className="h-4 w-4 accent-red-600" /></Td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {feat.holes?.length > 0 && (
                  <>
                    <h3 className="text-sm font-semibold mt-4 mb-1">Holes and bosses</h3>
                    <div className="overflow-x-auto">
                      <table className="w-full text-sm min-w-[520px]">
                        <thead><tr><Th>Hole</Th><Th>Diameter</Th><Th>Centre x, y, z</Th><Th>Kind</Th><Th className="text-center">Machined here</Th></tr></thead>
                        <tbody>
                          {feat.holes.map((h) => (
                            <tr key={h.id}>
                              <Td className="font-medium">{h.id}</Td>
                              <Td className="tabular-nums">Ø{h.diameter_mm}{h.kind === "hole" ? (h.through ? ", through" : `, blind ${h.length_mm}`) : ""}</Td>
                              <Td className="tabular-nums">{h.center.join(", ")}</Td>
                              <Td>{h.kind}</Td>
                              <Td className="text-center"><input type="checkbox" aria-label={`${h.id} machined`} checked={f.machined_holes.includes(h.id)} onChange={() => toggle("machined_holes", h.id)} className="h-4 w-4 accent-red-600" /></Td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <p className="text-xs text-slate-500 mt-2">Unticked holes are treated as finished before this setup, so pins may go in them.</p>
                  </>
                )}
                </>)}
              </>
            )}
          </Card>

          <Card className="p-4">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="text-[17px] font-semibold">Concept and reference photos</h2>
              <span className="text-xs text-slate-500">Optional · up to {MAX_REFS}</span>
            </div>
            <p className="text-sm text-slate-600 mt-1">Add a photo or sketch of a fixture you already make for parts like this. The AI keeps the same concept and changes only what this part needs.</p>
            {library.length > 0 && (
              <div className="mt-3">
                <div className="text-[13px] font-medium text-slate-600 mb-1.5">Saved {nice(f.operation)} references</div>
                <div className="flex flex-wrap gap-2">
                  {library.map((r) => (
                    <button key={r.id} type="button" onClick={() => toggleLib(r.id)} aria-pressed={refIds.includes(r.id)}
                      className={`flex items-center gap-2 h-auto min-h-11 px-2.5 py-1.5 rounded-md border text-left text-sm ${refIds.includes(r.id) ? "border-red-600 bg-red-50 text-red-900" : "border-slate-300 bg-white hover:bg-slate-50"}`}>
                      <RefThumb id={r.id} mime={r.mime} />
                      <span className="max-w-[180px]"><span className="font-medium block truncate">{r.title}</span>{r.note && <span className="text-xs text-slate-500 block truncate">{r.note}</span>}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
            {refs.length > 0 && (
              <div className="mt-3 flex flex-col gap-2">
                {refs.map((r, i) => (
                  <div key={i} className="flex items-center gap-3">
                    {r.mime === "application/pdf" ? <div className="h-14 w-14 grid place-items-center rounded border border-slate-200 text-xs text-slate-500">PDF</div>
                      : <img src={r.data} alt={r.name} className="h-14 w-14 object-cover rounded border border-slate-200" />}
                    <Input value={r.note} onChange={(e) => setRefs((p) => p.map((x, j) => (j === i ? { ...x, note: e.target.value } : x)))} placeholder="What to copy, e.g. same posts and comb bar" className="flex-1" />
                    <Button type="button" variant="outline" className="h-11" onClick={() => saveRefToLibrary(i)} title="Keep it for the next fixture of this kind">Save for next time</Button>
                    <Button type="button" variant="ghost" className="h-11 w-11 p-0" aria-label={`Remove ${r.name}`} onClick={() => setRefs((p) => p.filter((_, j) => j !== i))}><Trash2 className="h-4 w-4" /></Button>
                  </div>
                ))}
              </div>
            )}
            <label className="mt-3 flex items-center gap-2 h-11 px-3 border border-dashed border-slate-300 rounded-md cursor-pointer hover:bg-slate-50 text-sm w-fit">
              <ImagePlus className="h-4 w-4" /><span>Add photos or sketches</span>
              <input type="file" accept="image/*,.pdf" multiple className="sr-only" onChange={onRefs} data-testid="fx-refs" />
            </label>
          </Card>
        </div>

        <Card className="flex-[1_1_340px] min-w-0 p-4 flex flex-col gap-4">
          <h2 className="text-[17px] font-semibold">Job</h2>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Part name"><Input value={f.part_name} onChange={(e) => set("part_name", e.target.value)} /></Field>
            <Field label="Customer"><Input value={f.customer} onChange={(e) => set("customer", e.target.value)} /></Field>
          </div>
          <Field label="Material"><Input value={f.material} onChange={(e) => set("material", e.target.value)} placeholder="EN8, SS304, FG260, Al 6061…" /></Field>
          <Field label="Operation"><Pills options={OPS} value={f.operation} onChange={(v) => set("operation", v)} testid="fx-op" /></Field>
          <Field label="Machine (optional)" hint={f.machine_id ? "" : "Left blank, the AI keeps the fixture to a typical VMC table, so it also suits outside work."}>
            <select value={f.machine_id} onChange={(e) => set("machine_id", e.target.value)} className="w-full h-11 text-[15px] border border-slate-300 rounded-md px-2 bg-white">
              <option value="">AI decides</option>
              {machines.map((m) => <option key={m.id || m._id} value={m.id || m._id}>{m.name}{m.travel_x_mm ? ` · ${m.travel_x_mm} × ${m.travel_y_mm}` : ""}{m.rotary_table_model ? ` · ${m.rotary_table_model}` : ""}</option>)}
            </select>
          </Field>
          <Field label="Clamping"><Pills options={CLAMPING} value={f.clamping} onChange={(v) => { set("clamping", v); if (settings) set("pressure_bar", v === "pneumatic" ? settings.pneumatic_bar : settings.hydraulic_bar); }} /></Field>
          {f.clamping === "manual" && <Field label="Manual clamps" hint="Made in-house: strap, screw, cam and wedge clamps, sized and drawn by the ERP."><Pills options={MAKE_OR_BUY} value={f.make_or_buy} onChange={(v) => set("make_or_buy", v)} /></Field>}
          <div className="grid grid-cols-2 gap-3">
            <Field label="Batch (parts per month or order)"><Input type="number" value={f.batch_qty} onChange={(e) => set("batch_qty", e.target.value)} /></Field>
            {f.clamping !== "manual"
              ? <Field label="Shop pressure (bar)"><Input type="number" value={f.pressure_bar} onChange={(e) => set("pressure_bar", e.target.value)} /></Field>
              : <Field label="Parts per load"><Input type="number" value={f.stations} onChange={(e) => set("stations", e.target.value)} placeholder="AI decides" /></Field>}
          </div>
          <div className="grid grid-cols-3 gap-3">
            <Field label="Tightest tol. (mm)"><Input type="number" step="0.01" value={f.part_tol_mm} onChange={(e) => set("part_tol_mm", e.target.value)} placeholder="0.05" /></Field>
            <Field label="Tool dia (mm)"><Input type="number" value={f.tool_dia_mm} onChange={(e) => set("tool_dia_mm", e.target.value)} placeholder="AI picks" /></Field>
            <Field label="Depth of cut"><Input type="number" value={f.ap_mm} onChange={(e) => set("ap_mm", e.target.value)} placeholder="2" /></Field>
          </div>
          {f.clamping !== "manual" && <Field label="Parts per load"><Input type="number" value={f.stations} onChange={(e) => set("stations", e.target.value)} placeholder="AI decides" /></Field>}
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.part_flexible} onChange={(e) => set("part_flexible", e.target.checked)} className="h-4 w-4 accent-red-600" /> Thin-walled or flexible part</label>
          <Field label="What is machined or done in this setup"><Textarea rows={2} value={f.machined_text} onChange={(e) => set("machined_text", e.target.value)} placeholder={MACHINING.has(f.operation) ? "Face mill the top, bore Ø62 H7" : "Braze the four tube joints at the header"} /></Field>
          <Field label="Notes for the designer"><Textarea rows={2} value={f.notes} onChange={(e) => set("notes", e.target.value)} /></Field>

          <div className="rounded-md border border-slate-200 bg-slate-50 p-3 text-sm">
            {ready?.ready
              ? <div className="text-green-800 font-medium">Ready to design.</div>
              : <div className="font-medium text-slate-800">Before the AI can design it:</div>}
            {!!ready?.missing?.length && <ul className="list-disc pl-5 mt-1 text-slate-700 space-y-0.5">{ready.missing.map((m) => <li key={m}>{m}</li>)}</ul>}
            {!!ready?.warnings?.length && <ul className="list-disc pl-5 mt-1 text-amber-800 space-y-0.5">{ready.warnings.map((m) => <li key={m}>{m}</li>)}</ul>}
            {ready?.plan === "tube_template" && <div className="text-xs text-green-800 mt-2">No AI cost for the first concept. A change asked in words later costs about {rs(ready.estimate?.fix_or_revision_inr)}.</div>}
            {ready?.estimate && ready?.plan !== "tube_template" && <div className="text-xs text-slate-600 mt-2">AI cost, roughly: first concept {rs(ready.estimate.first_inr)}, each revision {rs(ready.estimate.fix_or_revision_inr)}, worst case for three runs {rs(ready.estimate.worst_case_three_runs_inr)}. Edits you type into the scheme are free.</div>}
          </div>
          <Button onClick={generate} disabled={!ready?.ready || busy} className="h-12 bg-red-600 hover:bg-red-700 text-[15px]" data-testid="fx-generate">
            {busy ? <Loader2 className="h-4 w-4 animate-spin mr-1" /> : <Sparkles className="h-4 w-4 mr-1" />} Generate concept
          </Button>
          <button type="button" onClick={onSettings} className="text-xs text-slate-500 underline text-left">Rates, materials and parts prices</button>
        </Card>
      </div>
    </>
  );
}

// ------------------------------------------------------------------ one concept

function ConceptView({ id, onBack }) {
  const [c, setC] = useState(null);
  const [tab, setTab] = useState("model");
  const [retrying, setRetrying] = useState(false);
  const load = useCallback(() => api.get(`/fixture/v2/concepts/${id}`, { silent: true }).then((r) => setC(r.data)).catch(() => toast.error("Could not load the concept.")), [id]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (c?.status !== "designing") return undefined;
    const t = setInterval(load, 4000);
    return () => clearInterval(t);
  }, [c?.status, load]);

  const retry = async () => {
    setRetrying(true);
    try { await api.post(`/fixture/v2/concepts/${id}/retry`); await load(); }
    catch (err) { toast.error(err?.response?.data?.detail || "Could not start it again."); }
    setRetrying(false);
  };
  if (!c) return <div className="p-6 text-sm text-slate-500 flex items-center gap-2"><Loader2 className="h-4 w-4 animate-spin" /> Loading…</div>;
  const rv = c.review?.status || "draft";
  const header = (
    <PageHeader overline={<button className="hover:underline" onClick={onBack}>AI fixture concepts</button>}
      title={c.scheme?.fixture_type || c.part_name || c.code}
      subtitle={`${c.code} · ${c.part_name || "part"}${c.customer ? ` · ${c.customer}` : ""} · ${nice(c.operation)}${c.machine_name ? ` · ${c.machine_name}` : ""} · rev ${c.revision || 0}`}
      actions={c.status === "draft" || c.scheme ? <>
        <span className={`px-3 py-1.5 rounded-full text-[13px] font-semibold ${REVIEW_CLS[rv]}`}>{REVIEW_LABEL[rv]}</span>
        {c.build?.files?.step && <DownloadBtn id={c.id} kind="fixture_step" label="Download STEP" name={`${c.code}_rev${c.revision}.step`} />}
        {c.build?.files?.made && <DownloadBtn id={c.id} kind="made_zip" label="Made parts (STEP)" name={`${c.code}_rev${c.revision}_made_parts.zip`} />}
        {c.build?.files?.dxf && <DownloadBtn id={c.id} kind="dxf_zip" label="Laser files (DXF)" name={`${c.code}_rev${c.revision}_laser_dxf.zip`} />}
      </> : null} />
  );
  if (c.status === "designing") {
    return (<>{header}<Card className="p-8 text-center"><Loader2 className="h-6 w-6 animate-spin mx-auto text-red-600" /><div className="mt-3 font-medium">{c.stage || "Designing"}…</div><div className="text-sm text-slate-500 mt-1">The ERP checks the AI's scheme and fixes hard errors once before showing it. One to three minutes.</div></Card></>);
  }
  if (c.status === "failed" && !c.scheme) {
    const spent = (c.ai_runs || []).reduce((t, r) => t + (r.cost_inr || 0), 0);
    return (<>{header}<Card className="p-6"><div className="text-red-700 font-medium">The design did not finish.</div><div className="text-sm text-slate-600 mt-1">{c.error}</div>
      {spent > 0 && <div className="text-xs text-slate-500 mt-1">AI spend on this concept so far: {rs(spent)}</div>}
      <Button className="mt-4 bg-red-600 hover:bg-red-700" disabled={retrying} onClick={retry}>{retrying ? <Loader2 className="h-4 w-4 animate-spin mr-1" /> : null} Try again</Button>
      <div className="text-xs text-slate-500 mt-2">Uses the same part, drawing and job details; nothing to enter again.</div></Card></>);
  }
  const counts = c.checks?.counts || {};
  return (
    <>
      {header}
      {c.scheme?.summary && <p className="text-[15px] text-slate-700 -mt-2 mb-4 max-w-4xl">{c.scheme.summary}</p>}
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList>
          <TabsTrigger value="model">3D model</TabsTrigger>
          <TabsTrigger value="scheme">Scheme</TabsTrigger>
          <TabsTrigger value="checks">Checks {counts.error ? <span className="text-red-700">({counts.error})</span> : null}</TabsTrigger>
          <TabsTrigger value="bom">Parts and cost</TabsTrigger>
          <TabsTrigger value="review">Review</TabsTrigger>
        </TabsList>
        <TabsContent value="model"><ModelTab c={c} /></TabsContent>
        <TabsContent value="scheme"><SchemeTab c={c} onSaved={setC} /></TabsContent>
        <TabsContent value="checks"><ChecksTab c={c} /></TabsContent>
        <TabsContent value="bom"><BomTab c={c} /></TabsContent>
        <TabsContent value="review"><ReviewTab c={c} onChanged={setC} reload={load} /></TabsContent>
      </Tabs>
    </>
  );
}

function DownloadBtn({ id, kind, label, name }) {
  const go = async () => {
    try {
      const r = await api.get(`/fixture/v2/concepts/${id}/file/${kind}`, { responseType: "blob" });
      const url = URL.createObjectURL(r.data);
      const a = document.createElement("a"); a.href = url; a.download = name; a.click(); URL.revokeObjectURL(url);
    } catch { toast.error("Download failed."); }
  };
  return <Button variant="outline" onClick={go}><Download className="h-4 w-4 mr-1" /> {label}</Button>;
}

function ModelTab({ c }) {
  const ref = useRef(null);
  const [state, setState] = useState("idle");
  useEffect(() => {
    if (!c.build?.files?.glb || !ref.current) return undefined;
    let viewer = null; let alive = true;
    const run = async () => {
      setState("loading");
      try {
        if (!window.OV) {
          await new Promise((res, rej) => { const s = document.createElement("script"); s.src = O3DV_SRC; s.onload = res; s.onerror = rej; document.body.appendChild(s); });
        }
        const r = await api.get(`/fixture/v2/concepts/${c.id}/file/fixture_glb`, { responseType: "blob", silent: true });
        if (!alive || !ref.current) return;
        ref.current.innerHTML = "";
        const OV = window.OV;
        viewer = new OV.EmbeddedViewer(ref.current, { backgroundColor: new OV.RGBAColor(247, 248, 250, 255), edgeSettings: new OV.EdgeSettings(true, new OV.RGBColor(45, 45, 55), 1) });
        const dt = new DataTransfer(); dt.items.add(new File([r.data], "fixture.glb"));
        viewer.LoadModelFromFileList(dt.files);
        setState("ready");
      } catch { setState("error"); }
    };
    run();
    return () => { alive = false; try { viewer?.Destroy?.(); } catch { /* ignore */ } };
  }, [c.id, c.revision, c.build?.files?.glb]);
  const views = c.build?.views || [];
  return (
    <div className="flex flex-wrap gap-5 items-start">
      <div className="flex-[999_1_560px] min-w-0">
        {c.build?.error && <div className="text-sm text-red-700 mb-2">{c.build.error}</div>}
        <div ref={ref} className="w-full h-[56vh] min-h-[320px] border border-slate-200 rounded-md bg-slate-50 relative">
          {state !== "ready" && <div className="absolute inset-0 flex flex-col items-center justify-center text-slate-500 text-sm gap-2 pointer-events-none"><Rotate3d className="h-7 w-7" />{state === "loading" ? "Loading the 3D model…" : state === "error" ? "The 3D viewer could not load; the pictures below are the same model." : "No 3D model."}</div>}
        </div>
        <p className="text-xs text-slate-500 mt-1">Drag to rotate, scroll to zoom. Red: clamps. Dark: locators. Blue: your part, from its STEP file.</p>
      </div>
      <div className="flex-[1_1_300px] min-w-0 flex flex-col gap-3">
        {(c.inputs?.datums_suggested || !c.inputs?.machine_id || c.inputs?.reference_count > 0) && (
          <Card className="p-4 text-sm flex flex-col gap-1">
            <div className="font-semibold">What the AI chose for you</div>
            {c.inputs?.datums_suggested && <div>Faces: {faceSummary(c.features, c.inputs?.datums).replace(" This is the ERP's first pick; the AI checks it against the part.", "")} If that is wrong, say so under Review and revise.</div>}
            {!c.inputs?.machine_id && <div>Machine: none chosen, so the plate is kept to a typical VMC table.</div>}
            {c.inputs?.reference_count > 0 && <div>Followed {c.inputs.reference_count} reference photo{c.inputs.reference_count > 1 ? "s" : ""}.</div>}
          </Card>
        )}
        {c.build?.plate && (
          <Card className="p-4 text-sm">
            <div className="font-semibold mb-1">Size</div>
            <div>Sub-plate {c.build.plate.length_mm} × {c.build.plate.width_mm} × {c.build.plate.thickness_mm} mm</div>
            <div>Overall height {c.build.overall_mm?.z} mm · about {c.build.fixture_mass_kg} kg</div>
            <div>{c.scheme?.stations || 1} part{(c.scheme?.stations || 1) > 1 ? "s" : ""} per load</div>
          </Card>
        )}
        <div className="grid grid-cols-3 gap-2">
          {views.map((v, i) => <img key={i} src={`data:image/png;base64,${v}`} alt={["Iso", "Top", "Right"][i]} className="border border-slate-200 rounded bg-white w-full" />)}
        </div>
      </div>
    </div>
  );
}

function SchemeTab({ c, onSaved }) {
  const [s, setS] = useState(() => JSON.parse(JSON.stringify(c.scheme || {})));
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => { setS(JSON.parse(JSON.stringify(c.scheme || {}))); setDirty(false); }, [c.revision, c.scheme]);
  const upd = (group, i, k, v) => { setS((p) => { const n = { ...p, [group]: [...(p[group] || [])] }; n[group][i] = { ...n[group][i], [k]: v }; return n; }); setDirty(true); };
  const remove = (group, i) => { setS((p) => ({ ...p, [group]: p[group].filter((_, j) => j !== i) })); setDirty(true); };
  const add = (group) => {
    const base = group === "locators" ? { id: `L${(s.locators || []).length + 1}`, datum: "A", type: "rest_pad", x: 0, y: 0, dia_mm: 20, hole_id: null, face: null, length_mm: null, floating: false, reason: "added by engineer" }
      : group === "supports" ? { id: `S${(s.supports || []).length + 1}`, type: "work_support", x: 0, y: 0, dia_mm: 25, reason: "added by engineer" }
      : { id: `C${(s.clamps || []).length + 1}`, type: "swing_clamp", x: 0, y: 0, z: 0, face: null, side: null, pushes_onto: "", bears_on: "flange", reason: "added by engineer" };
    setS((p) => ({ ...p, [group]: [...(p[group] || []), base] })); setDirty(true);
  };
  const save = async () => {
    setBusy(true);
    try {
      const num = (o) => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, ["x", "y", "z", "dia_mm", "length_mm"].includes(k) && v !== null && v !== "" ? Number(v) : (v === "" ? null : v)]));
      const scheme = { ...s, locators: (s.locators || []).map(num), supports: (s.supports || []).map(num), clamps: (s.clamps || []).map(num) };
      const r = await api.post(`/fixture/v2/concepts/${c.id}/edit`, { scheme, note: "edited in the scheme table" });
      onSaved(r.data); toast.success("Rebuilt and checked. No AI cost.");
    } catch (err) { toast.error(err?.response?.data?.detail || "Could not rebuild."); }
    setBusy(false);
  };
  const cell = "h-9 w-full min-w-[64px] border border-slate-300 rounded px-1.5 text-sm bg-white";
  // A plain function, not a component: a component defined here would remount on every keystroke
  // and the cell being typed in would lose focus.
  const renderTable = (group, cols) => (
    <div className="overflow-x-auto">
      <table className="w-full text-sm min-w-[720px]">
        <thead><tr>{cols.map(([k, l]) => <Th key={k}>{l}</Th>)}<Th>Why</Th><Th /></tr></thead>
        <tbody>
          {(s[group] || []).map((row, i) => (
            <tr key={i}>
              {cols.map(([k, , opts]) => (
                <Td key={k} className="py-1.5">
                  {opts ? (
                    <select className={cell} value={row[k] ?? ""} onChange={(e) => upd(group, i, k, e.target.value || null)}>
                      {opts.map((o) => <option key={o} value={o}>{nice(o) || "—"}</option>)}
                    </select>
                  ) : <input className={cell} value={row[k] ?? ""} onChange={(e) => upd(group, i, k, e.target.value)} />}
                </Td>
              ))}
              <Td className="text-xs text-slate-500 max-w-[220px]">{row.reason}</Td>
              <Td><button type="button" className="text-xs text-red-700 underline" onClick={() => remove(group, i)}>Remove</button></Td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
  const holes = ["", ...((c.features?.holes || []).map((h) => h.id))];
  return (
    <div className="flex flex-col gap-5">
      <p className="text-sm text-slate-600">Positions are millimetres on the part as it sits in the fixture: datum A down, datum B to the front. Pins snap to the centre of the hole you pick. Changing numbers here rebuilds the model and re-runs every check with no AI cost.</p>
      <section><h3 className="font-semibold mb-2">Locators</h3>
        {renderTable("locators", [["id", "Id"], ["datum", "Datum", ["A", "B", "C"]], ["type", "Type", LOC_TYPES], ["x", "x"], ["y", "y"], ["dia_mm", "Dia"], ["hole_id", "Hole", holes], ["face", "Face", ["", "-x", "+x", "-y", "+y"]]])}
        <button type="button" onClick={() => add("locators")} className="text-sm underline mt-1">Add locator</button></section>
      <section><h3 className="font-semibold mb-2">Supports</h3>
        {renderTable("supports", [["id", "Id"], ["type", "Type", SUP_TYPES], ["x", "x"], ["y", "y"], ["dia_mm", "Dia"]])}
        <button type="button" onClick={() => add("supports")} className="text-sm underline mt-1">Add support</button></section>
      <section><h3 className="font-semibold mb-2">Clamps</h3>
        {renderTable("clamps", [["id", "Id"], ["type", "Type", CLAMP_TYPES], ["x", "x"], ["y", "y"], ["z", "z (face height)"], ["pushes_onto", "Pushes onto"], ["bears_on", "Bears on", ["flange", "rib", "boss", "solid_wall", "thin_wall", "finished_face", "weld_joint", "braze_joint", "machined_datum"]], ["face", "Face (side push)", ["", "-x", "+x", "-y", "+y"]], ["toggle_style", "Toggle style", ["", "vertical", "horizontal", "push_pull"]]])}
        <button type="button" onClick={() => add("clamps")} className="text-sm underline mt-1">Add clamp</button></section>
      <div className="flex flex-wrap gap-2 items-center">
        <Button onClick={save} disabled={!dirty || busy} className="bg-red-600 hover:bg-red-700">{busy ? <Loader2 className="h-4 w-4 animate-spin mr-1" /> : <Wrench className="h-4 w-4 mr-1" />} Save and rebuild (free)</Button>
        {dirty && <span className="text-sm text-amber-800">Unsaved changes</span>}
      </div>
      <div className="grid md:grid-cols-2 gap-4">
        <ListBlock title="Poka-yoke" items={[c.scheme?.poka_yoke]} />
        <ListBlock title="Questions for the engineer" items={c.scheme?.open_questions} />
        <ListBlock title="Operator steps" items={c.scheme?.operator_steps} />
        <ListBlock title="Access and chips" items={c.scheme?.access_notes} />
        <ListBlock title="Risks" items={c.scheme?.risks} />
        <ListBlock title="Assumptions" items={c.scheme?.assumptions} />
      </div>
    </div>
  );
}

const ListBlock = ({ title, items }) => {
  const arr = (items || []).filter((x) => String(x || "").trim());
  if (!arr.length) return null;
  return (<Card className="p-4"><div className="font-semibold text-sm mb-1">{title}</div><ul className="list-disc pl-5 text-sm text-slate-700 space-y-0.5">{arr.map((x, i) => <li key={i}>{x}</li>)}</ul></Card>);
};

function ChecksTab({ c }) {
  const ch = c.checks || {}; const cl = c.clamping || {}; const cu = c.cutting || {};
  return (
    <div className="flex flex-wrap gap-5 items-start">
      <Card className="flex-[999_1_520px] min-w-0 p-4">
        <div className="flex flex-wrap justify-between gap-2 items-baseline mb-2">
          <h3 className="font-semibold">Rule checks</h3>
          <span className="text-sm">{ch.counts?.error ? <span className="text-red-700 font-semibold">{ch.counts.error} to fix</span> : <span className="text-green-700 font-semibold">No errors</span>}{` · ${ch.counts?.warn || 0} to look at · ${ch.counts?.not_checked || 0} not checked`}</span>
        </div>
        <ul className="flex flex-col gap-2 text-sm">
          {(ch.findings || []).map((f, i) => { const S = SEV[f.severity] || SEV.WARN; const I = S.icon; return (
            <li key={i} className="flex gap-2"><I className={`h-4 w-4 mt-0.5 shrink-0 ${S.cls}`} /><span><span className={`font-semibold ${S.cls}`}>{S.label}</span> <span className="text-slate-500">{f.rule}</span><br />{f.message}</span></li>); })}
          {(ch.passed || []).map((f, i) => (
            <li key={`p${i}`} className="flex gap-2"><CheckCircle2 className="h-4 w-4 mt-0.5 shrink-0 text-green-700" /><span><span className="font-semibold text-green-700">Pass</span> {f.message}</span></li>))}
        </ul>
      </Card>
      <Card className="flex-[1_1_320px] min-w-0 p-4 text-sm leading-6">
        <h3 className="font-semibold mb-1">Clamping force, worked out</h3>
        <div>Cutting force: <strong>{cu.force_n != null ? `${Math.round(cu.force_n).toLocaleString("en-IN")} N` : "—"}</strong> <span className="text-slate-500">({cu.method}{cu.detail ? `; ${cu.detail}` : ""})</span></div>
        <div>Friction {cl.mu}{cl.coolant ? " (coolant)" : ""}, safety factor {cl.sf}, vibration {cl.f_vibration_n} N</div>
        <div>Needed: <strong>{cl.formula}</strong></div>
        <div>Given: <strong className={cl.f_clamp_n >= cl.required_n ? "text-green-700" : "text-red-700"}>{Math.round(cl.f_clamp_n || 0).toLocaleString("en-IN")} N</strong>{cl.margin_pct != null ? `, ${cl.margin_pct}% margin` : ""}</div>
        <ul className="mt-2 text-slate-700 flex flex-col gap-1.5">{(c.scheme?.clamps || []).map((k) => (
          <li key={k.id}>{k.id}: {k.size || nice(k.type)}, <strong>{Math.round(k.force_n || 0).toLocaleString("en-IN")} N</strong>{k.made ? <span className="ml-1 text-[12px] px-1.5 rounded bg-orange-100 text-orange-800">made in-house</span> : null}
            {k.calc && <div className="text-xs text-slate-500">{k.calc}</div>}
            {k.strength?.text && k.made && <div className={`text-xs ${k.strength.ok ? "text-green-700" : "text-red-700"}`}>{k.strength.text}</div>}</li>))}</ul>
        <p className="text-xs text-slate-500 mt-2">Friction-only sum, as the fixture rules require. Where the cut pushes into a locator the real margin is larger.</p>
      </Card>
    </div>
  );
}

function BomTab({ c }) {
  const b = c.bom || {};
  return (
    <div className="flex flex-col gap-3">
      <Card className="overflow-x-auto">
        <table className="w-full text-sm min-w-[560px]">
          <thead><tr><Th>Item</Th><Th className="text-right">Qty</Th><Th className="text-right">Rate</Th><Th className="text-right">Amount</Th><Th className="text-right">Lead days</Th></tr></thead>
          <tbody>{(b.lines || []).map((l, i) => (
            <tr key={i}><Td>{l.item}</Td><Td className="text-right tabular-nums">{l.qty}</Td><Td className="text-right tabular-nums">{l.unit_price_inr ? rs(l.unit_price_inr) : <span className="text-amber-700">set price</span>}</Td><Td className="text-right tabular-nums">{rs(l.amount_inr)}</Td><Td className="text-right">{l.lead_days || "—"}</Td></tr>))}</tbody>
          <tfoot><tr><Td className="font-semibold">Total of priced lines</Td><Td /><Td /><Td className="text-right font-semibold tabular-nums">{rs(b.total_known_inr)}</Td><Td className="text-right">{b.lead_time_days ? `${b.lead_time_days} days` : "—"}</Td></tr></tfoot>
        </table>
      </Card>
      {!!b.made_parts?.length && (
        <Card className="overflow-x-auto p-0">
          <div className="px-4 pt-3 font-semibold text-sm">Made in-house ({b.made_hours} h in the toolroom)</div>
          <table className="w-full text-sm min-w-[620px]">
            <thead><tr><Th>Part</Th><Th>Size</Th><Th>Material</Th><Th className="text-right">Qty</Th><Th className="text-right">kg each</Th><Th className="text-right">Hours each</Th></tr></thead>
            <tbody>{b.made_parts.map((m, i) => (
              <tr key={i}><Td className="font-medium">{m.name}</Td><Td>{m.size}</Td><Td className="text-slate-600">{m.material || "—"}</Td><Td className="text-right tabular-nums">{m.qty}</Td><Td className="text-right tabular-nums">{m.mass_kg}</Td><Td className="text-right tabular-nums">{m.hours}</Td></tr>))}</tbody>
          </table>
          <p className="text-xs text-slate-500 px-4 pb-3">Each part's STEP is in Made parts (STEP) at the top, for its drawing. Sizes come from the clamping force and a bending check; see Checks.</p>
        </Card>)}
      {b.laser && !!b.missing_rates?.length && <p className="text-sm text-amber-800">To price the laser-cut parts, fill in {b.missing_rates.join(" and ")} once in Parts and prices, under Rates and Raw material.</p>}
      {!b.laser && !!b.unpriced?.length && <p className="text-sm text-amber-800">{b.unpriced.length} lines have no price yet. Fill them once in Parts and prices on the concepts list; every concept after that is priced.</p>}
      {b.laser
        ? <p className="text-xs text-slate-500">Every part is cut on the laser from MS plate: steel by weight at the MS rate, plus {b.laser_cut_m} m of cutting at the laser rate. No machining. Tack welding the fingers in is part of Development and assembly. Laser files (DXF) at the top has one DXF for each different part.</p>
        : <p className="text-xs text-slate-500">Plate machining is a rule of thumb (1.5 h plus about 10 min per mounted element) at the machine's rate, drilling at the drilling rate, made parts by weight and hours. Design, development and transport are added as the percentages in Rates. Lead time is the longest bought-out item plus machining and 3 days for assembly.</p>}
    </div>
  );
}

function ReviewTab({ c, onChanged, reload }) {
  const [req, setReq] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState("");
  const runs = c.ai_runs || [];
  const revisions = runs.filter((r) => r.kind === "revision").length;
  const revise = async () => {
    setBusy("revise");
    try { const r = await api.post(`/fixture/v2/concepts/${c.id}/revise`, { request: req }); onChanged(r.data); setReq(""); toast.success("Revised and checked."); }
    catch (err) { toast.error(err?.response?.data?.detail || "Revision failed."); }
    setBusy("");
  };
  const review = async (status) => {
    setBusy(status);
    try { await api.post(`/fixture/v2/concepts/${c.id}/review`, { status, note }); setNote(""); await reload(); toast.success(status === "approved" ? "Approved." : "Saved."); }
    catch (err) { toast.error(err?.response?.data?.detail || "Could not save."); }
    setBusy("");
  };
  const est = c.estimate?.fix_or_revision_inr;
  return (
    <div className="flex flex-wrap gap-5 items-start">
      <div className="flex-[999_1_520px] min-w-0 flex flex-col gap-4">
        <Card className="p-4">
          <h3 className="font-semibold">Engineer review</h3>
          <p className="text-sm text-slate-600 mt-1">Nothing goes to a customer or a quotation until this concept is approved. Approval is blocked while Checks shows errors.</p>
          <Textarea rows={2} className="mt-3" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note for the record (what you checked, what to change)" />
          <div className="flex flex-wrap gap-2 mt-3">
            <Button variant="outline" disabled={!!busy} onClick={() => review("checked")}>Mark checked</Button>
            <Button variant="outline" disabled={!!busy} onClick={() => review("rejected")}>Send back</Button>
            <Button disabled={!!busy || !!c.checks?.counts?.error} onClick={() => review("approved")} className="bg-red-600 hover:bg-red-700">Approve rev {c.revision}</Button>
          </div>
        </Card>
        <Card className="p-4">
          <h3 className="font-semibold">Ask the AI for a change</h3>
          <p className="text-sm text-slate-600 mt-1">Say exactly what to change; the rest stays as it is. One small AI call{est ? `, about ${rs(est)}` : ""}. Moving or swapping a single element is free in the Scheme tab.</p>
          {revisions >= 2 && <p className="text-sm text-amber-800 mt-1">This concept has had {revisions} AI revisions. If it is still off, check the datums and the machined faces: a wrong input costs more than the AI.</p>}
          <Textarea rows={3} className="mt-3" value={req} onChange={(e) => setReq(e.target.value)} placeholder="Use two hydraulic swing clamps on the flange instead of strap clamps; keep the pins as they are." />
          <Button className="mt-3" disabled={req.trim().length < 4 || !!busy} onClick={revise}>{busy === "revise" ? <Loader2 className="h-4 w-4 animate-spin mr-1" /> : <Sparkles className="h-4 w-4 mr-1" />} Revise with AI</Button>
        </Card>
      </div>
      <div className="flex-[1_1_320px] min-w-0 flex flex-col gap-4">
        <Card className="p-4 text-sm">
          <div className="font-semibold">AI spend on this concept</div>
          <div className="text-2xl font-bold mt-1 tabular-nums">{rs(c.ai_cost_inr_total)}</div>
          <ul className="mt-2 text-slate-700 space-y-0.5">{runs.map((r, i) => <li key={i}>{nice(r.kind)} · {rs(r.cost_inr)}{r.note ? <span className="text-slate-500"> · {r.note}</span> : null}</li>)}</ul>
        </Card>
        <Card className="p-4 text-sm">
          <div className="font-semibold mb-1">History</div>
          <ul className="space-y-1">{(c.history || []).slice().reverse().map((h) => (
            <li key={h.rev}>Rev {h.rev}: {nice(h.kind)}{h.request ? ` (“${h.request.slice(0, 80)}”)` : ""} · {h.errors ? `${h.errors} errors` : "no errors"} <span className="text-slate-500">· {fmtDate(h.at)}</span></li>))}
            {(c.review?.notes || []).slice().reverse().map((n, i) => <li key={`n${i}`} className="text-slate-600">{REVIEW_LABEL[n.status] || n.status} by {n.by}{n.note ? `: ${n.note}` : ""}</li>)}
          </ul>
        </Card>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ parts and prices

function PartsDialog({ open, onOpenChange }) {
  const [s, setS] = useState(null);
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState("rates");
  useEffect(() => { if (open) api.get("/fixture/v2/settings").then((r) => setS(r.data)).catch(() => {}); }, [open]);
  const upd = (i, k, v) => setS((p) => { const parts = [...p.parts]; parts[i] = { ...parts[i], [k]: v }; return { ...p, parts }; });
  const updM = (i, k, v) => setS((p) => { const materials = [...p.materials]; materials[i] = { ...materials[i], [k]: v }; return { ...p, materials }; });
  const save = async () => {
    setBusy(true);
    try { const r = await api.put("/fixture/v2/settings", s); setS(r.data); toast.success("Saved."); onOpenChange(false); }
    catch (err) { toast.error(err?.response?.data?.detail || "Could not save (managers and admins only)."); }
    setBusy(false);
  };
  const num = (k, label, hint) => <Field label={label} hint={hint}><Input type="number" value={s[k] ?? ""} onChange={(e) => setS({ ...s, [k]: e.target.value })} /></Field>;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-3xl max-h-[90vh] overflow-y-auto">
        <DialogHeader><DialogTitle>Rates, materials and parts</DialogTitle></DialogHeader>
        <p className="text-sm text-slate-600 -mt-1">Used only to price the fixture. The AI designs without them, so fill them in when you have time.</p>
        {!s ? <Loader2 className="h-4 w-4 animate-spin" /> : (
          <Tabs value={tab} onValueChange={setTab}>
            <TabsList className="flex-wrap h-auto">
              <TabsTrigger value="rates">Rates</TabsTrigger>
              <TabsTrigger value="materials">Raw material</TabsTrigger>
              <TabsTrigger value="parts">Bought parts</TabsTrigger>
              <TabsTrigger value="refs">Reference photos</TabsTrigger>
            </TabsList>
            <TabsContent value="rates" className="mt-3">
              <h3 className="text-sm font-semibold mb-2">Per hour (₹)</h3>
              <div className="grid sm:grid-cols-3 gap-3">
                {num("machine_rate_inr", "Machining (VMC)", "Used when the machine has no rate of its own.")}
                {num("lathe_rate_inr", "Lathe")}
                {num("drilling_rate_inr", "Drilling")}
              </div>
              <h3 className="text-sm font-semibold mt-4 mb-2">Laser cutting (₹ per metre of cut)</h3>
              <div className="grid sm:grid-cols-3 gap-3">
                {num("laser_rate_per_m_inr", "MS plate, up to 10 mm", "Prices brazing fixtures cut on the laser.")}
              </div>
              <h3 className="text-sm font-semibold mt-4 mb-2">Added on top (% of parts and machining)</h3>
              <div className="grid sm:grid-cols-3 gap-3">
                {num("design_pct", "Design %")}
                {num("development_assembly_pct", "Development and assembly %")}
                {num("transport_pct", "Transport %")}
              </div>
              <h3 className="text-sm font-semibold mt-4 mb-2">Other</h3>
              <div className="grid sm:grid-cols-3 gap-3">
                {num("hydraulic_bar", "Hydraulic pressure (bar)")}
                {num("pneumatic_bar", "Pneumatic pressure (bar)")}
                {num("usd_inr", "US dollar in rupees", "For the AI's cost.")}
              </div>
            </TabsContent>
            <TabsContent value="materials" className="mt-3">
              <div className="overflow-x-auto">
                <table className="w-full text-sm min-w-[480px]">
                  <thead><tr><Th>Material</Th><Th className="text-right">Density (g/cc)</Th><Th className="text-right">Rate (₹ per kg)</Th><Th /></tr></thead>
                  <tbody>{s.materials.map((m, i) => (
                    <tr key={i}>
                      <Td><input className="h-9 w-full min-w-[140px] border border-slate-300 rounded px-2" value={m.name} onChange={(e) => updM(i, "name", e.target.value)} aria-label="Material name" /></Td>
                      <Td className="text-right"><input className="h-9 w-24 border border-slate-300 rounded px-2 text-right" type="number" step="0.01" value={m.density} onChange={(e) => updM(i, "density", e.target.value)} aria-label={`${m.name} density`} /></Td>
                      <Td className="text-right"><input className="h-9 w-28 border border-slate-300 rounded px-2 text-right" type="number" value={m.rate_per_kg_inr || ""} onChange={(e) => updM(i, "rate_per_kg_inr", e.target.value)} aria-label={`${m.name} rate per kg`} /></Td>
                      <Td className="text-right"><button type="button" className="h-9 w-9 grid place-items-center text-slate-500 hover:text-red-700" aria-label={`Remove ${m.name}`} onClick={() => setS({ ...s, materials: s.materials.filter((_, j) => j !== i) })}><Trash2 className="h-4 w-4" /></button></Td>
                    </tr>))}
                  </tbody>
                </table>
              </div>
              <Button type="button" variant="outline" className="mt-2" onClick={() => setS({ ...s, materials: [...s.materials, { name: "", density: 7.85, rate_per_kg_inr: 0 }] })}><Plus className="h-4 w-4 mr-1" /> Add a material</Button>
              <p className="text-xs text-slate-500 mt-2">The plate and each made part are priced by weight at these rates. A removed standard material comes back with no rate.</p>
            </TabsContent>
            <TabsContent value="parts" className="mt-3">
              <div className="overflow-x-auto">
                <table className="w-full text-sm min-w-[520px]">
                  <thead><tr><Th>Item</Th><Th className="text-right">Price each (₹)</Th><Th className="text-right">Lead days</Th></tr></thead>
                  <tbody>{s.parts.map((p, i) => (
                    <tr key={p.key}><Td>{p.name}</Td>
                      <Td className="text-right"><input className="h-9 w-28 border border-slate-300 rounded px-2 text-right" type="number" value={p.unit_price_inr || ""} onChange={(e) => upd(i, "unit_price_inr", e.target.value)} /></Td>
                      <Td className="text-right"><input className="h-9 w-20 border border-slate-300 rounded px-2 text-right" type="number" value={p.lead_days || ""} onChange={(e) => upd(i, "lead_days", e.target.value)} /></Td></tr>))}
                  </tbody>
                </table>
              </div>
              <p className="text-xs text-slate-500 mt-2">One price per kind for now (for example your usual Ø40 swing clamp). Sizes show on each concept's parts list.</p>
            </TabsContent>
            <TabsContent value="refs" className="mt-3"><ReferenceLibrary /></TabsContent>
            {tab !== "refs" && <div className="flex justify-end gap-2 mt-4"><Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button><Button onClick={save} disabled={busy} className="bg-red-600 hover:bg-red-700">Save</Button></div>}
          </Tabs>
        )}
      </DialogContent>
    </Dialog>
  );
}

function ReferenceLibrary() {
  const [op, setOp] = useState("brazing");
  const [rows, setRows] = useState([]);
  const [draft, setDraft] = useState({ title: "", note: "", data: "", mime: "", name: "" });
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => api.get(`/fixture/v2/references?operation=${op}`).then((r) => setRows(Array.isArray(r.data) ? r.data : [])).catch(() => {}), [op]);
  useEffect(() => { load(); }, [load]);
  const pick = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    if (file.size > 4 * 1024 * 1024) { toast.error("That file is over 4 MB. Send a smaller photo."); return; }
    setDraft((d) => ({ ...d, data: "", mime: file.type || "image/jpeg", name: file.name, title: d.title || file.name.replace(/\.[a-z0-9]+$/i, "") }));
    const data = await fileToB64(file);
    setDraft((d) => ({ ...d, data }));
  };
  const add = async () => {
    setBusy(true);
    try { await api.post("/fixture/v2/references", { operation: op, ...draft }); setDraft({ title: "", note: "", data: "", mime: "", name: "" }); load(); toast.success("Saved."); }
    catch (err) { toast.error(err?.response?.data?.detail || "Could not save (managers and admins only)."); }
    setBusy(false);
  };
  const del = async (r) => {
    if (!window.confirm(`Delete the reference "${r.title}"? Concepts already made keep their copy.`)) return;
    try { await api.delete(`/fixture/v2/references/${r.id}`); load(); }
    catch (err) { toast.error(err?.response?.data?.detail || "Could not delete."); }
  };
  return (
    <div>
      <p className="text-sm text-slate-600">Photos or sketches of fixtures Denplex already makes. Pick one on a new concept and the AI keeps that concept, changing only what the part needs.</p>
      <div className="mt-3"><Pills options={OPS} value={op} onChange={setOp} /></div>
      <div className="mt-3 flex flex-col gap-2">
        {rows.length === 0 && <div className="text-sm text-slate-500">None saved for {nice(op)} yet.</div>}
        {rows.map((r) => (
          <div key={r.id} className="flex items-center gap-3 border border-slate-200 rounded-md p-2">
            <RefThumb id={r.id} mime={r.mime} />
            <div className="flex-1 min-w-0"><div className="font-medium truncate">{r.title}</div>{r.note && <div className="text-xs text-slate-500 truncate">{r.note}</div>}</div>
            <button type="button" className="h-10 w-10 grid place-items-center text-slate-500 hover:text-red-700" aria-label={`Delete ${r.title}`} onClick={() => del(r)}><Trash2 className="h-4 w-4" /></button>
          </div>
        ))}
      </div>
      <div className="mt-4 rounded-md border border-slate-200 p-3 flex flex-col gap-2">
        <div className="text-sm font-semibold">Add a {nice(op)} reference</div>
        <label className="flex items-center gap-2 h-11 px-3 border border-dashed border-slate-300 rounded-md cursor-pointer hover:bg-slate-50 text-sm">
          <ImagePlus className="h-4 w-4" /><span className="truncate">{draft.name || "Choose a photo, sketch or PDF"}</span>
          <input type="file" accept="image/*,.pdf" className="sr-only" onChange={pick} />
        </label>
        <div className="grid sm:grid-cols-2 gap-2">
          <Input value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} placeholder="Name, e.g. D-head brazing, 4 pass" />
          <Input value={draft.note} onChange={(e) => setDraft({ ...draft, note: e.target.value })} placeholder="What to keep, e.g. cradle posts and comb bar, no clamps" />
        </div>
        <Button onClick={add} disabled={busy || !draft.data || !draft.title.trim()} className="self-end bg-red-600 hover:bg-red-700">{busy ? <Loader2 className="h-4 w-4 animate-spin mr-1" /> : <Plus className="h-4 w-4 mr-1" />} Save reference</Button>
      </div>
    </div>
  );
}
