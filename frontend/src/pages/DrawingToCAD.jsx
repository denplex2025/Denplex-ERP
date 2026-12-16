import { useCallback, useEffect, useRef, useState } from "react";
import api from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { AlertTriangle, Box, CheckCircle2, Download, FileUp, Loader2, Plus, RotateCcw, ScanSearch, Trash2, Wand2, XCircle } from "lucide-react";
import { toast } from "sonner";

// Drawing -> 3D CAD.
// 1) Upload a 2D drawing (PDF / image / DXF). The AI reads it into a part spec: a base body plus
//    machining features, each number cited from the drawing and marked high / medium / low confidence.
// 2) Review: every number is editable here. Low-confidence rows are highlighted.
// 3) Build: the CAD service models the spec exactly (CadQuery / OpenCASCADE) -> STEP + STL + views.
// 4) Optional AI cross-check of the built model against the drawing, with one-click fixes.

const O3DV_SRC = "https://cdn.jsdelivr.net/npm/online-3d-viewer@0.18.0/build/engine/o3dv.min.js";

// Difficulty picks how the drawing is read, and so what it costs. Costs are rough per-drawing estimates.
const LEVELS = [
  { v: "free", label: "Free (no AI)", hint: "No AI, no cost. A DXF or a PDF exported from CAD is read by code: the outline, holes and thickness are filled in for you. Scanned PDFs and photos can't be read this way, so you type those in." },
  { v: "simple", label: "Simple part (under ₹1)", hint: "Fastest and cheapest AI. Good for clean drawings of simple blocks, plates and pins." },
  { v: "normal", label: "Normal (about ₹6–17)", hint: "Reads most drawings well. The default." },
  { v: "complex", label: "Complex (about ₹13–35)", hint: "Most careful AI. For crowded sheets, many views, sections or tight tolerances." },
  { v: "gemini", label: "Google Gemini (about ₹4–13)", hint: "Google's Gemini 3.8 Flash reads the drawing instead of Claude. Needs a Gemini API key in the ERP settings. On Google's free tier Google may use the drawings to improve its products, so turn on billing before using it for customer drawings." },
];
const BASE_KINDS = [["prismatic", "Block (prismatic)"], ["plate_profile", "Plate with an outline"], ["turned", "Turned part"]];

const FEATURE_TYPES = ["hole", "bore", "pocket", "slot", "boss", "cut_block", "chamfer", "fillet",
  "groove", "cross_hole", "flat", "keyway", "thread", "note", "surface_finish"];
const FACES = ["", "top", "bottom", "front", "back", "left", "right", "axial_start", "axial_end"];
const EDGES = ["", "vertical_outer", "top_outer", "bottom_outer", "all_outer", "ends", "start", "end"];

// Feature columns shown in the review table: [key, header, width class, kind]
const COLS = [
  ["face", "Face", "w-24", "face"],
  ["x", "X", "w-16", "num"], ["y", "Y", "w-16", "num"], ["z", "Z", "w-16", "num"],
  ["diameter", "Ø", "w-16", "num"], ["depth", "Depth", "w-16", "num"], ["through", "Thru", "w-10", "bool"],
  ["length", "L", "w-16", "num"], ["width", "W", "w-16", "num"], ["height", "H", "w-16", "num"],
  ["radius", "R", "w-14", "num"], ["angle_deg", "Angle°", "w-16", "num"],
  ["count_u", "No. u", "w-14", "num"], ["count_v", "No. v", "w-14", "num"],
  ["pitch_u", "Pitch u", "w-16", "num"], ["pitch_v", "Pitch v", "w-16", "num"],
  ["pcd", "PCD", "w-16", "num"], ["start_angle_deg", "Start°", "w-14", "num"],
  ["thread", "Thread", "w-20", "text"], ["cbore_diameter", "CB Ø", "w-16", "num"], ["cbore_depth", "CB dp", "w-16", "num"],
  ["csk_diameter", "CSK Ø", "w-16", "num"], ["csk_angle_deg", "CSK°", "w-14", "num"],
  ["edges", "Edges", "w-28", "edges"],
];

const blankFeature = (id) => {
  const f = { id, type: "hole", confidence: "high", source: "added on review", note: null };
  COLS.forEach(([k]) => { f[k] = null; });
  f.face = "top";
  return f;
};

const fileToB64 = (f) => new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(String(r.result).split(",").pop()); r.onerror = rej; r.readAsDataURL(f); });
const b64ToBlob = (b64, type) => new Blob([Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))], { type });
const download = (b64, name, type) => {
  const url = URL.createObjectURL(b64ToBlob(b64, type));
  const a = document.createElement("a"); a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
};
const numOrNull = (v) => (v === "" || v == null ? null : (Number.isFinite(Number(v)) ? Number(v) : v));
const errMsg = (e, fallback) => e?.response?.data?.detail || fallback;

const Fld = ({ label, children }) => (<div><Label className="text-[11px] uppercase tracking-wider text-slate-500">{label}</Label><div className="mt-1">{children}</div></div>);
const ConfBadge = ({ c }) => {
  const cls = c === "low" ? "bg-amber-100 text-amber-800" : c === "medium" ? "bg-sky-100 text-sky-800" : "bg-emerald-100 text-emerald-800";
  return <span className={`text-[10px] px-1.5 py-0.5 rounded ${cls}`}>{c || "-"}</span>;
};
const StatusIcon = ({ s, msg }) => {
  if (!s) return <span className="text-slate-300">-</span>;
  const t = msg ? `${s}: ${msg}` : s;
  if (s === "ok") return <CheckCircle2 className="h-4 w-4 text-emerald-600" title={t} />;
  if (s === "failed") return <XCircle className="h-4 w-4 text-red-600" title={t} />;
  return <span className="text-[10px] text-slate-500" title={t}>{s}</span>;
};

export default function DrawingToCAD() {
  const [ovReady, setOvReady] = useState(!!window.OV);
  const [form, setForm] = useState({ part_name: "", material: "", notes: "", level: "normal", base_kind: "prismatic" });
  const free = form.level === "free";
  const levelInfo = LEVELS.find((l) => l.v === form.level) || LEVELS[2];
  const [reading, setReading] = useState(false);
  const [building, setBuilding] = useState(false);
  const [checking, setChecking] = useState(false);
  const [job, setJob] = useState(null);          // saved job (without big fields)
  const [spec, setSpec] = useState(null);        // spec under review
  const [drawing, setDrawing] = useState(null);  // { url, mime }
  const [built, setBuilt] = useState(null);      // build response
  const [check, setCheck] = useState(null);
  const [applied, setApplied] = useState({});
  const [jobs, setJobs] = useState([]);
  const fileRef = useRef(null);
  const viewerParent = useRef(null);
  const viewerRef = useRef(null);

  useEffect(() => {
    if (window.OV) { setOvReady(true); return; }
    const s = document.createElement("script");
    s.src = O3DV_SRC; s.async = true;
    s.onload = () => setOvReady(true);
    s.onerror = () => toast.error("Couldn't load the 3D viewer library.");
    document.body.appendChild(s);
  }, []);

  const loadJobs = useCallback(async () => {
    try { const r = await api.get("/drawing-cad", { silent: true }); setJobs(r.data || []); } catch { /* list is optional */ }
  }, []);
  useEffect(() => { loadJobs(); }, [loadJobs]);

  const showDrawing = (b64, mime) => {
    setDrawing((old) => { if (old?.url) URL.revokeObjectURL(old.url); return b64 ? { url: URL.createObjectURL(b64ToBlob(b64, mime)), mime } : null; });
  };

  const showModel = useCallback((stlB64) => {
    const OV = window.OV;
    if (!OV || !viewerParent.current || !stlB64) return;
    try { viewerRef.current?.Destroy?.(); } catch { /* ignore */ }
    viewerParent.current.innerHTML = "";
    const viewer = new OV.EmbeddedViewer(viewerParent.current, {
      backgroundColor: new OV.RGBAColor(247, 248, 250, 255),
      defaultColor: new OV.RGBColor(150, 160, 175),
      edgeSettings: new OV.EdgeSettings(true, new OV.RGBColor(40, 40, 50), 1),
    });
    const dt = new DataTransfer();
    dt.items.add(new File([b64ToBlob(stlB64, "model/stl")], "part.stl"));
    viewer.LoadModelFromFileList(dt.files);
    viewerRef.current = viewer;
  }, []);

  useEffect(() => { if (built?.stl_base64 && ovReady) showModel(built.stl_base64); }, [built, ovReady, showModel]);

  const resetResult = () => { setBuilt(null); setCheck(null); setApplied({}); };

  // ---- 1) read the drawing ----
  const read = async () => {
    const file = fileRef.current?.files?.[0];
    if (!file && !free) { toast.error("Pick a drawing first (PDF, PNG, JPG or DXF)."); return; }
    setReading(true); resetResult(); setSpec(null); setJob(null);
    const isDxf = !!file && file.name.toLowerCase().endsWith(".dxf");
    if (file && !isDxf) showDrawing(await fileToB64(file), file.type || (file.name.toLowerCase().endsWith(".pdf") ? "application/pdf" : "image/png"));
    else showDrawing(null);
    try {
      const fd = new FormData();
      if (file) fd.append("file", file);
      fd.append("part_name", form.part_name);
      fd.append("material", form.material);
      fd.append("notes", form.notes);
      fd.append("level", form.level);
      fd.append("base_kind", form.base_kind);
      const r = await api.post("/drawing-cad/extract", fd, { silent: true });
      if (r.data?.dxf_png_base64) showDrawing(r.data.dxf_png_base64, "image/png");
      setJob(r.data);
      setSpec(r.data.spec);
      const s = r.data.spec || {};
      const fr = r.data.free_read;
      if (free && fr?.ok) toast.success(fr.message || "Outline and holes read. Check them, then build the model.");
      else if (free && fr?.message) toast.warning(fr.message);
      else if (free) toast.success("Enter the size and features below, then build the model.");
      else if (s.drawing_readable === false) toast.warning("The drawing was hard to read. Check the notes below before building.");
      else toast.success("Drawing read. Check the numbers, then build the model.");
      loadJobs();
    } catch (e) {
      toast.error(errMsg(e, "Could not read the drawing."));
    }
    setReading(false);
  };

  // ---- 2) review edits ----
  const setTop = (k, v) => setSpec((s) => ({ ...s, [k]: v }));
  const setBase = (k, v) => setSpec((s) => ({ ...s, base: { ...(s.base || {}), [k]: v } }));
  const setFeat = (i, k, v) => setSpec((s) => ({ ...s, features: s.features.map((f, j) => (j === i ? { ...f, [k]: v } : f)) }));
  const delFeat = (i) => setSpec((s) => ({ ...s, features: s.features.filter((_, j) => j !== i) }));
  const addFeat = () => setSpec((s) => {
    const ids = new Set((s.features || []).map((f) => f.id));
    let n = (s.features || []).length + 1; while (ids.has(`F${n}`)) n++;
    return { ...s, features: [...(s.features || []), blankFeature(`F${n}`)] };
  });
  const setSection = (i, k, v) => setBase("sections", (spec.base.sections || []).map((r, j) => (j === i ? { ...r, [k]: numOrNull(v) } : r)));
  const profileText = (spec?.base?.profile_points || []).map((p) => p.join(", ")).join("\n");
  const setProfileText = (t) => setBase("profile_points", t.split("\n").map((l) => l.split(/[,\s]+/).filter(Boolean).map(Number)).filter((p) => p.length === 2 && p.every(Number.isFinite)));

  // ---- 3) build ----
  const pos = (v) => { const n = numOrNull(v); return n !== null && n > 0; };
  const missingForBuild = (sp) => {
    const b = sp?.base || {};
    if (b.kind === "turned") {
      const ok = (b.sections || []).some((r) => pos(r.length) && pos(r.diameter_start));
      return ok ? null : "Type at least one section (length and diameter) before building.";
    }
    if (b.kind === "plate_profile") {
      if ((b.profile_points || []).length < 3) return "Type the outline points (at least 3) before building.";
      return pos(b.height) ? null : "Type the thickness (height) before building.";
    }
    const gaps = [["length", b.length], ["width", b.width], ["height", b.height]].filter(([, v]) => !pos(v)).map(([k]) => k);
    return gaps.length ? `Type the ${gaps.join(", ").replace(/, ([^,]*)$/, " and $1")} of the block before building.` : null;
  };
  const buildGap = spec ? missingForBuild(spec) : null;

  const build = async () => {
    if (!job || !spec) return;
    if (buildGap) { toast.warning(buildGap); return; }
    setBuilding(true); setCheck(null); setApplied({});
    try {
      const clean = { ...spec, base: { ...spec.base, length: numOrNull(spec.base.length), width: numOrNull(spec.base.width), height: numOrNull(spec.base.height) } };
      const r = await api.post(`/drawing-cad/${job.id}/build`, { spec: clean, views: 4 }, { silent: true });
      setBuilt(r.data);
      const failed = (r.data.report || []).filter((x) => x.status === "failed").length;
      if (failed) toast.warning(`Model built, but ${failed} feature${failed > 1 ? "s" : ""} could not be made. See the status column.`);
      else toast.success("3D model built.");
      loadJobs();
    } catch (e) {
      toast.error(errMsg(e, "Could not build the model."));
    }
    setBuilding(false);
  };

  // ---- 4) AI cross-check ----
  const runCheck = async () => {
    if (!built?.views?.length) { toast.error("Build the model first."); return; }
    setChecking(true);
    try {
      const lv = free ? "normal" : form.level;
      const r = await api.post(`/drawing-cad/${job.id}/check`, { views: built.views, view_names: built.view_names, level: lv }, { silent: true });
      setCheck(r.data); setApplied({});
      toast.success(r.data.matches_drawing ? "The model matches the drawing." : `${(r.data.issues || []).length} difference(s) found.`);
    } catch (e) {
      toast.error(errMsg(e, "Could not check the model."));
    }
    setChecking(false);
  };

  const applyIssue = (idx, it) => {
    if (!it.field || it.suggested_value == null) return;
    if (it.feature_id) {
      const i = (spec.features || []).findIndex((f) => f.id === it.feature_id);
      if (i < 0) { toast.error(`Feature ${it.feature_id} is not in the list.`); return; }
      setFeat(i, it.field, it.suggested_value);
    } else if (["length", "width", "height", "kind"].includes(it.field)) {
      setBase(it.field, it.suggested_value);
    } else { toast.error("This one needs a manual change."); return; }
    setApplied((a) => ({ ...a, [idx]: true }));
  };

  // ---- reopen a saved job ----
  const openJob = async (id) => {
    resetResult();
    try {
      const r = await api.get(`/drawing-cad/${id}`);
      setJob(r.data); setSpec(r.data.spec || r.data.spec_ai);
      if (r.data.level) setForm((f) => ({ ...f, level: r.data.level }));
      if (r.data.check) setCheck(r.data.check);
      showDrawing(null);
      if (r.data.has_drawing) {
        const d = await api.get(`/drawing-cad/${id}/drawing`, { silent: true });
        showDrawing(d.data.data_base64, d.data.mime);
      }
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (e) { toast.error(errMsg(e, "Could not open this job.")); }
  };
  const deleteJob = async (id) => {
    if (!window.confirm("Delete this drawing job and its saved model?")) return;
    try { await api.delete(`/drawing-cad/${id}`); if (job?.id === id) { setJob(null); setSpec(null); resetResult(); showDrawing(null); } loadJobs(); }
    catch (e) { toast.error(errMsg(e, "Could not delete.")); }
  };

  const reportById = {};
  (built?.report || job?.report || []).forEach((r) => { reportById[r.id] = r; });
  const base = spec?.base || {};
  const geom = built?.geometry;
  const fileName = built?.file_name || "part";
  const aiCost = (job?.ai_runs || []).reduce((t, r) => t + (r.cost_usd || 0), 0);

  return (
    <div className="pb-10" data-testid="drawing-to-cad-page">
      <div className="flex items-center gap-2 mb-1">
        <Wand2 className="h-5 w-5 text-red-600" />
        <h1 className="text-xl font-bold font-display">Drawing → 3D CAD</h1>
        <span className="text-[11px] px-2 py-0.5 rounded-full bg-slate-100 text-slate-500">AI + parametric CAD</span>
      </div>
      <p className="text-sm text-slate-500 mb-4">
        Upload a 2D drawing. The AI reads the views and dimensions into a list of features, you check and correct the numbers,
        and the CAD engine builds an exact STEP model. Works for machined prismatic, plate and turned parts.
      </p>

      {/* Upload */}
      <div className="grid md:grid-cols-[1.3fr_1fr_1fr_1.2fr_1.4fr_auto] gap-3 items-end mb-4 bg-slate-50 border border-slate-200 rounded-md p-3">
        <Fld label="Drawing (PDF, PNG, JPG, DXF)">
          <input ref={fileRef} type="file" accept=".pdf,.png,.jpg,.jpeg,.webp,.dxf" disabled={reading} className="text-xs block w-full" data-testid="dcad-file" />
        </Fld>
        <Fld label="Part name (optional)"><Input value={form.part_name} onChange={(e) => setForm({ ...form, part_name: e.target.value })} /></Fld>
        <Fld label="Material (optional)"><Input value={form.material} onChange={(e) => setForm({ ...form, material: e.target.value })} placeholder="EN8, Al 6061…" /></Fld>
        <Fld label="Difficulty">
          <select className="h-9 w-full border rounded-md px-2 text-sm bg-white" value={form.level} disabled={reading}
            onChange={(e) => setForm({ ...form, level: e.target.value })} data-testid="dcad-level">
            {LEVELS.map((l) => <option key={l.v} value={l.v}>{l.label}</option>)}
          </select>
        </Fld>
        {free
          ? <Fld label="Part type (if typing it in)"><select className="h-9 w-full border rounded-md px-2 text-sm bg-white" value={form.base_kind} onChange={(e) => setForm({ ...form, base_kind: e.target.value })}>
              {BASE_KINDS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select></Fld>
          : <Fld label="Note for the AI (optional)"><Input value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} placeholder="e.g. model only the left part" /></Fld>}
        <Button onClick={read} disabled={reading} className="bg-red-600 hover:bg-red-700" data-testid="dcad-read">
          {reading ? <><Loader2 className="h-4 w-4 mr-1 animate-spin" /> {free ? "Starting…" : "Reading…"}</>
            : <><FileUp className="h-4 w-4 mr-1" /> {free ? "Start without AI" : "Read drawing"}</>}
        </Button>
      </div>
      <p className="text-xs text-slate-500 -mt-2 mb-4">{levelInfo.hint}{free ? " The drawing is optional." : ""}
        {reading && !free && " Reading takes from under a minute to about three minutes, depending on the difficulty."}</p>

      {/* Drawing and model side by side */}
      {(drawing || spec) && (
        <div className="grid lg:grid-cols-2 gap-4 mb-4">
          <div className="border border-slate-200 rounded-md bg-white h-[52vh] overflow-hidden flex items-center justify-center">
            {!drawing && <span className="text-sm text-slate-400">The drawing preview is not available.</span>}
            {drawing && drawing.mime === "application/pdf" && <iframe title="drawing" src={drawing.url} className="w-full h-full" />}
            {drawing && drawing.mime !== "application/pdf" && <img alt="drawing" src={drawing.url} className="max-w-full max-h-full object-contain" />}
          </div>
          <div ref={viewerParent} className="border border-slate-200 rounded-md bg-slate-50 h-[52vh] relative">
            {!built && (
              <div className="absolute inset-0 flex flex-col items-center justify-center text-slate-400 text-sm gap-2 pointer-events-none">
                <Box className="h-8 w-8" />
                <div>{building ? "Building the model…" : "The 3D model appears here after you build it."}</div>
              </div>
            )}
          </div>
        </div>
      )}

      {spec && (
        <div className="space-y-4">
          {/* What the free reader found */}
          {job?.free_read?.message && (
            <div className={`border rounded-md p-3 text-sm ${job.free_read.ok ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-amber-300 bg-amber-50 text-amber-900"}`} data-testid="dcad-free-read">
              {job.free_read.ok ? <CheckCircle2 className="h-4 w-4 inline mr-1 -mt-0.5" /> : <AlertTriangle className="h-4 w-4 inline mr-1 -mt-0.5" />}
              {job.free_read.message}
            </div>
          )}
          {/* What the AI was unsure about */}
          {((spec.uncertain || []).length > 0 || (spec.assumptions || []).length > 0 || (spec.not_modelled || []).length > 0 || spec.drawing_readable === false) && (
            <div className="border border-amber-200 bg-amber-50 rounded-md p-3 text-sm space-y-2">
              <div className="flex items-center gap-2 font-semibold text-amber-900"><AlertTriangle className="h-4 w-4" /> Check these before building</div>
              {spec.drawing_readable === false && <div className="text-amber-900">The AI found the drawing hard to read. Treat every number as a guess.</div>}
              {(spec.uncertain || []).length > 0 && <div><span className="font-medium">Unclear on the drawing:</span><ul className="list-disc ml-5">{spec.uncertain.map((t, i) => <li key={i}>{t}</li>)}</ul></div>}
              {(spec.assumptions || []).length > 0 && <div><span className="font-medium">Assumed:</span><ul className="list-disc ml-5">{spec.assumptions.map((t, i) => <li key={i}>{t}</li>)}</ul></div>}
              {(spec.not_modelled || []).length > 0 && <div><span className="font-medium">Not modelled:</span><ul className="list-disc ml-5">{spec.not_modelled.map((t, i) => <li key={i}>{t}</li>)}</ul></div>}
            </div>
          )}

          {/* Part and base body */}
          <div className="border border-slate-200 rounded-md p-3">
            <div className="flex items-center justify-between mb-2">
              <h2 className="font-semibold text-sm">Part and stock</h2>
              <span className="text-xs text-slate-500">{job?.code}{aiCost ? ` · AI cost so far about $${aiCost.toFixed(2)}` : ""}</span>
            </div>
            <div className="grid grid-cols-2 md:grid-cols-6 gap-3">
              <Fld label="Part name"><Input value={spec.part_name || ""} onChange={(e) => setTop("part_name", e.target.value)} /></Fld>
              <Fld label="Drawing no."><Input value={spec.drawing_number || ""} onChange={(e) => setTop("drawing_number", e.target.value)} /></Fld>
              <Fld label="Material"><Input value={spec.material || ""} onChange={(e) => setTop("material", e.target.value)} /></Fld>
              <Fld label="Projection"><div className="text-sm pt-2">{(spec.projection || "unknown").replace("_", " ")}</div></Fld>
              <Fld label="Body type">
                <select className="h-9 w-full border rounded-md px-2 text-sm" value={base.kind || "prismatic"} onChange={(e) => setBase("kind", e.target.value)}>
                  <option value="prismatic">Block (prismatic)</option>
                  <option value="plate_profile">Plate with outline</option>
                  <option value="turned">Turned (round)</option>
                </select>
              </Fld>
              <Fld label="Confidence"><div className="pt-2"><ConfBadge c={base.confidence} /></div></Fld>
            </div>
            <div className="mt-3">
              {base.kind === "prismatic" && (
                <div className="grid grid-cols-3 md:grid-cols-6 gap-3">
                  {["length", "width", "height"].map((k) => (
                    <Fld key={k} label={`${k} (mm)`}><Input type="number" value={base[k] ?? ""} onChange={(e) => setBase(k, e.target.value)} /></Fld>
                  ))}
                </div>
              )}
              {base.kind === "plate_profile" && (
                <div className="grid md:grid-cols-[160px_1fr] gap-3">
                  <Fld label="Thickness (mm)"><Input type="number" value={base.height ?? ""} onChange={(e) => setBase("height", e.target.value)} /></Fld>
                  <Fld label="Outline corners, one 'x, y' per line (top view, mm)">
                    <Textarea rows={5} defaultValue={profileText} key={job?.id + "-" + (base.profile_points || []).length} onBlur={(e) => setProfileText(e.target.value)} className="font-mono text-xs" />
                  </Fld>
                </div>
              )}
              {base.kind === "turned" && (
                <div>
                  <div className="text-xs text-slate-500 mb-1">Diameters from the left end (axial start) to the right end. A radius turns that step into a curve (a domed end). Bores, grooves, flats and holes go in the feature list.</div>
                  <table className="text-xs">
                    <thead><tr className="text-slate-500"><th className="px-1 text-left">#</th><th className="px-1">Length</th><th className="px-1">Ø start</th><th className="px-1">Ø end</th><th className="px-1" title="Leave empty for a straight step. A radius makes this section a curve, like a domed end.">Radius</th><th /></tr></thead>
                    <tbody>
                      {(base.sections || []).map((r, i) => (
                        <tr key={i}>
                          <td className="px-1">{i + 1}</td>
                          {["length", "diameter_start", "diameter_end"].map((k) => (
                            <td key={k} className="px-1"><Input type="number" className="h-7 w-24 text-xs" value={r[k] ?? ""} onChange={(e) => setSection(i, k, e.target.value)} /></td>
                          ))}
                          <td className="px-1"><Input type="number" placeholder="straight" className="h-7 w-20 text-xs" value={r.arc_radius ?? ""} onChange={(e) => setSection(i, "arc_radius", e.target.value)} /></td>
                          <td><button className="text-slate-400 hover:text-red-600" onClick={() => setBase("sections", base.sections.filter((_, j) => j !== i))}><Trash2 className="h-3.5 w-3.5" /></button></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <Button size="sm" variant="outline" className="mt-2 h-7 text-xs" onClick={() => setBase("sections", [...(base.sections || []), { length: 10, diameter_start: 20, diameter_end: 20 }])}><Plus className="h-3 w-3 mr-1" /> Add diameter step</Button>
                </div>
              )}
              {base.source && <div className="text-[11px] text-slate-400 mt-2">From: {base.source}</div>}
            </div>
          </div>

          {/* Features */}
          <div className="border border-slate-200 rounded-md p-3">
            <div className="flex items-center justify-between mb-2">
              <h2 className="font-semibold text-sm">Features <span className="text-slate-400 font-normal">({(spec.features || []).length}) · positions are from the bottom-left-front corner; turned parts from the left end, on the axis</span></h2>
              <Button size="sm" variant="outline" className="h-7 text-xs" onClick={addFeat}><Plus className="h-3 w-3 mr-1" /> Add feature</Button>
            </div>
            <div className="overflow-x-auto">
              <table className="text-xs min-w-max" data-testid="dcad-features">
                <thead>
                  <tr className="text-slate-500 border-b">
                    <th className="px-1 py-1 text-left">Built</th><th className="px-1 text-left">ID</th><th className="px-1 text-left">Type</th>
                    {COLS.map(([k, h]) => <th key={k} className="px-1 text-left">{h}</th>)}
                    <th className="px-1 text-left">Conf.</th><th className="px-1 text-left">From the drawing</th><th />
                  </tr>
                </thead>
                <tbody>
                  {(spec.features || []).map((f, i) => {
                    const rep = reportById[f.id];
                    const rowCls = rep?.status === "failed" ? "bg-red-50" : f.confidence === "low" ? "bg-amber-50" : "";
                    return (
                      <tr key={i} className={`border-b border-slate-100 ${rowCls}`}>
                        <td className="px-1"><StatusIcon s={rep?.status} msg={rep?.message} /></td>
                        <td className="px-1"><Input className="h-7 w-12 text-xs px-1" value={f.id || ""} onChange={(e) => setFeat(i, "id", e.target.value)} /></td>
                        <td className="px-1">
                          <select className="h-7 border rounded text-xs px-1" value={f.type} onChange={(e) => setFeat(i, "type", e.target.value)}>
                            {FEATURE_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
                          </select>
                        </td>
                        {COLS.map(([k, , w, kind]) => (
                          <td key={k} className="px-1">
                            {kind === "num" && <Input type="number" className={`h-7 ${w} text-xs px-1`} value={f[k] ?? ""} onChange={(e) => setFeat(i, k, numOrNull(e.target.value))} />}
                            {kind === "text" && <Input className={`h-7 ${w} text-xs px-1`} value={f[k] ?? ""} onChange={(e) => setFeat(i, k, e.target.value || null)} />}
                            {kind === "bool" && <input type="checkbox" checked={!!f[k]} onChange={(e) => setFeat(i, k, e.target.checked)} />}
                            {kind === "face" && (
                              <select className={`h-7 ${w} border rounded text-xs px-1`} value={f[k] || ""} onChange={(e) => setFeat(i, k, e.target.value || null)}>
                                {FACES.map((t) => <option key={t} value={t}>{t || "-"}</option>)}
                              </select>
                            )}
                            {kind === "edges" && (
                              <select className={`h-7 ${w} border rounded text-xs px-1`} value={f[k] || ""} onChange={(e) => setFeat(i, k, e.target.value || null)}>
                                {EDGES.map((t) => <option key={t} value={t}>{t || "-"}</option>)}
                              </select>
                            )}
                          </td>
                        ))}
                        <td className="px-1"><ConfBadge c={f.confidence} /></td>
                        <td className="px-1 max-w-[220px] truncate text-slate-500" title={[f.source, f.note].filter(Boolean).join(" · ")}>{f.source || f.note || ""}</td>
                        <td className="px-1"><button className="text-slate-400 hover:text-red-600" onClick={() => delFeat(i)} title="Remove"><Trash2 className="h-3.5 w-3.5" /></button></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {(built?.report || []).some((r) => r.status !== "ok" && r.message) && (
              <ul className="mt-2 text-xs text-slate-600 space-y-0.5">
                {built.report.filter((r) => r.status !== "ok" && r.message).map((r) => <li key={r.id}><strong>{r.id}</strong> ({r.status}): {r.message}</li>)}
              </ul>
            )}
          </div>

          {/* Tolerances */}
          {(spec.tolerances || []).length > 0 && (
            <div className="border border-slate-200 rounded-md p-3">
              <h2 className="font-semibold text-sm mb-1">Tolerances on the drawing <span className="text-slate-400 font-normal">(kept for inspection; the model is built at nominal size)</span></h2>
              <table className="text-xs">
                <thead><tr className="text-slate-500"><th className="px-2 text-left">Dimension</th><th className="px-2 text-left">Nominal</th><th className="px-2 text-left">+</th><th className="px-2 text-left">-</th><th className="px-2 text-left">As written</th><th className="px-2 text-left">Feature</th></tr></thead>
                <tbody>{spec.tolerances.map((t, i) => (
                  <tr key={i}><td className="px-2">{t.label}</td><td className="px-2">{t.nominal ?? ""}</td><td className="px-2">{t.tol_upper ?? ""}</td><td className="px-2">{t.tol_lower ?? ""}</td><td className="px-2">{t.raw_spec || ""}</td><td className="px-2">{t.feature_id || ""}</td></tr>
                ))}</tbody>
              </table>
            </div>
          )}

          {/* Actions */}
          <div className="flex flex-wrap items-center gap-2">
            <Button onClick={build} disabled={building} className="bg-red-600 hover:bg-red-700" data-testid="dcad-build">
              {building ? <><Loader2 className="h-4 w-4 mr-1 animate-spin" /> Building…</> : <><Box className="h-4 w-4 mr-1" /> {built ? "Rebuild model" : "Build 3D model"}</>}
            </Button>
            {buildGap && !building && <span className="text-sm text-amber-700" data-testid="dcad-build-gap">{buildGap}</span>}
            <Button variant="outline" onClick={runCheck} disabled={!built || checking} data-testid="dcad-check"
              title={free ? "Uses the Normal AI level" : undefined}>
              {checking ? <><Loader2 className="h-4 w-4 mr-1 animate-spin" /> Checking…</> : <><ScanSearch className="h-4 w-4 mr-1" /> AI cross-check with the drawing</>}
            </Button>
            {built?.step_base64 && <Button variant="outline" onClick={() => download(built.step_base64, `${fileName}.step`, "application/step")}><Download className="h-4 w-4 mr-1" /> STEP</Button>}
            {built?.stl_base64 && <Button variant="outline" onClick={() => download(built.stl_base64, `${fileName}.stl`, "model/stl")}><Download className="h-4 w-4 mr-1" /> STL</Button>}
            {!built && job?.has_step && <Button variant="outline" onClick={async () => {
              try { const r = await api.get(`/drawing-cad/${job.id}/step`, { responseType: "blob" }); const url = URL.createObjectURL(r.data); const a = document.createElement("a"); a.href = url; a.download = `${job.code}.step`; a.click(); }
              catch (e) { toast.error("Could not download the saved STEP."); }
            }}><Download className="h-4 w-4 mr-1" /> Last saved STEP</Button>}
            <Button variant="ghost" onClick={() => { if (job?.spec_ai) { setSpec(job.spec_ai); resetResult(); } }} title="Throw away your edits and go back to what the AI read"><RotateCcw className="h-4 w-4 mr-1" /> Back to AI reading</Button>
          </div>

          {/* Build result */}
          {geom && (
            <div className="flex flex-wrap gap-4 text-xs text-slate-600 border border-slate-200 rounded-md p-3">
              {geom.bbox_mm && <span>Size: <strong>{geom.bbox_mm.x} × {geom.bbox_mm.y} × {geom.bbox_mm.z} mm</strong></span>}
              {geom.volume_cm3 != null && <span>Volume: <strong>{geom.volume_cm3} cm³</strong></span>}
              {geom.mass_kg != null && <span>Mass: <strong>{geom.mass_kg} kg</strong> <span className="text-slate-400">at {geom.density_g_cm3} g/cm³</span></span>}
              {geom.valid === false && <span className="text-red-600 font-semibold">The solid is not valid. Check the features marked failed.</span>}
              {geom.solids > 1 && <span className="text-amber-700">The model came out as {geom.solids} separate pieces. A cut may run right through the part.</span>}
            </div>
          )}
          {built?.views?.length > 0 && (
            <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
              {built.views.map((v, i) => (
                <div key={i} className="border border-slate-200 rounded bg-white">
                  <img alt={built.view_names?.[i]} src={`data:image/png;base64,${v}`} className="w-full" />
                  <div className="text-[11px] text-center text-slate-500 pb-1">{built.view_names?.[i]} view</div>
                </div>
              ))}
            </div>
          )}

          {/* Cross-check */}
          {check && (
            <div className={`border rounded-md p-3 text-sm ${check.matches_drawing ? "border-emerald-200 bg-emerald-50" : "border-amber-200 bg-amber-50"}`}>
              <div className="font-semibold mb-1">{check.matches_drawing ? "The model matches the drawing" : "Differences found"}</div>
              <div className="text-slate-700 mb-2">{check.summary}</div>
              {(check.issues || []).length > 0 && (
                <ul className="space-y-1">
                  {check.issues.map((it, i) => (
                    <li key={i} className="flex items-start gap-2">
                      <span className={`text-[10px] px-1.5 py-0.5 rounded mt-0.5 ${it.severity === "high" ? "bg-red-100 text-red-800" : "bg-slate-200 text-slate-700"}`}>{it.severity}</span>
                      <span className="flex-1">{it.feature_id && <strong>{it.feature_id}: </strong>}{it.problem}
                        {it.field && it.suggested_value != null && <span className="text-slate-500"> ({it.field} → {String(it.suggested_value)})</span>}</span>
                      {it.field && it.suggested_value != null && (
                        <Button size="sm" variant="outline" className="h-6 text-xs" disabled={applied[i]} onClick={() => applyIssue(i, it)}>{applied[i] ? "Applied" : "Apply"}</Button>
                      )}
                    </li>
                  ))}
                </ul>
              )}
              {Object.keys(applied).length > 0 && <div className="text-xs text-slate-600 mt-2">Changes applied to the table. Rebuild the model to see them.</div>}
            </div>
          )}
        </div>
      )}

      {/* Recent jobs */}
      {jobs.length > 0 && (
        <div className="mt-8">
          <h2 className="font-semibold text-sm mb-2">Recent drawings</h2>
          <div className="overflow-x-auto border border-slate-200 rounded-md">
            <table className="w-full text-xs">
              <thead className="bg-slate-50 text-slate-500"><tr><th className="px-2 py-1 text-left">Code</th><th className="px-2 text-left">Part</th><th className="px-2 text-left">File</th><th className="px-2 text-left">Status</th><th className="px-2 text-left">By</th><th className="px-2 text-left">When</th><th className="px-2 text-left">AI cost</th><th /></tr></thead>
              <tbody>
                {jobs.map((j) => (
                  <tr key={j.id} className="border-t border-slate-100 hover:bg-slate-50">
                    <td className="px-2 py-1"><button className="text-red-700 hover:underline" onClick={() => openJob(j.id)}>{j.code}</button></td>
                    <td className="px-2">{j.part_name}</td>
                    <td className="px-2 text-slate-500">{j.filename}</td>
                    <td className="px-2">{j.status}</td>
                    <td className="px-2">{j.created_by_name}</td>
                    <td className="px-2">{(j.created_at || "").slice(0, 16).replace("T", " ")}</td>
                    <td className="px-2">{j.ai_cost_usd ? `$${j.ai_cost_usd}` : ""}</td>
                    <td className="px-2"><button className="text-slate-400 hover:text-red-600" onClick={() => deleteJob(j.id)} title="Delete"><Trash2 className="h-3.5 w-3.5" /></button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
