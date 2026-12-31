# Denplex CAD Service (Phase A — STEP geometry reader)

A small standalone microservice that reads **STEP** files using **CadQuery / OpenCASCADE**
(free, LGPL — no licence fees), extracts geometry (bounding box, volume, planar/cylindrical
faces, round/hole diameters) and renders 2D projection views (iso / top / right) as PNGs.

It runs **separately** from the main ERP backend because OpenCASCADE is too heavy to build on
the main Railway service. The ERP calls it over HTTP.

## Endpoints
- `GET /health` → `{ "ok": true }`
- `POST /analyze` body `{ "step_base64": "<base64 of a .step file>", "views": 3 }`
  → `{ "ok": true, "geometry": {...}, "views": ["<base64 png>", ...] }`
- `POST /build-part` body `{ "spec": {...}, "views": 4, "name": "part" }`
  → `{ "ok": true, "report": [...], "geometry": {...}, "step_base64": "...", "stl_base64": "...", "views": [...], "view_names": [...] }`.
  Builds a parametric solid (CadQuery) from a part spec: a prismatic block, an extruded plate profile
  or a turned part, plus machined features (holes, tapped holes, counterbores/countersinks, pockets,
  slots, bosses, cut blocks, chamfers, fillets, grooves, cross holes, flats, keyways, patterns).
  Used by the ERP's **Drawing → 3D CAD** page. The spec format is documented at the top of `part_builder.py`.
- `POST /machinability` body `{ "step_base64": "...", "material": "Aluminium", "axes": 3, "min_tool_mm": 3 }`
  → `{ "status": "cannot|hard|clear|not_checked", "findings": [...], "rules": [...], "pictures": [...] }`.
  The machining check on the ERP's **Machining Quote** page: sharp inside corners, small radii, narrow gaps, deep
  cuts and holes, thin walls, tall ribs, undercuts, angled faces and closed hollows. The rules, and the limits to
  tune for the shop, are at the top of `machinability.py`. It runs in its own process, one check at a time, and a
  part it can't judge is `not_checked` with a reason, never a pass. Tests: `python -m pytest tests/test_machinability.py`.
- `POST /dxf-render` body `{ "dxf_base64": "..." }` → `{ "png_base64": "...", "dimensions": [...], "texts": [...], "units": 4 }`.
  Renders a DXF drawing to PNG and lists its exact dimension values for the AI reader.

## Deploy on Railway (recommended — one-time)
1. In your Railway project, **New → Deploy from GitHub repo** (or "Empty Service").
2. Point it at this `cad-service/` folder (set **Root Directory = cad-service** if the repo
   has other folders). Railway auto-detects the **Dockerfile** and builds it.
   - First build is slow (CadQuery/OpenCASCADE is large) — that's expected, ~5–10 min.
3. Once it's live, copy the service's public URL (e.g. `https://denplex-cad-production.up.railway.app`).
4. In your **main ERP backend** service → Variables, add:
   `CAD_SERVICE_URL = https://denplex-cad-production.up.railway.app`
5. Redeploy the ERP backend. Now uploading a `.step` file in the AI Fixture Concept page will
   send it here for real geometry + rendered views.

## Alternatives to Railway
- **Render.com** / **Fly.io** — both deploy a Dockerfile the same way. Free/cheap tiers work
  (the service is only called on demand).
- A small VM (1–2 GB RAM) running `docker build` + `docker run -p 8000:8000`.

## Notes
- STEP only (Phase A). Native SolidWorks `.SLDPRT` / `.SLDASM` need Phase B (the SolidWorks-side
  bridge that exports STEP using your existing licence).
- If `CAD_SERVICE_URL` is not set, the ERP still works — it just falls back to the drawing/photo
  + STL bounding-box flow.

## Drawing → 3D CAD (new)
After pulling the code that adds `/build-part` and `/dxf-render`, **redeploy this service** so the
ERP's Drawing → 3D CAD page can build models. If the ERP shows "the CAD service is an older version",
this redeploy hasn't happened yet.
