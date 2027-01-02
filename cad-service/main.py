"""
Denplex CAD Service — reads STEP files (free, OpenCASCADE via CadQuery), extracts
geometry and renders 2D projection views. Runs as a small standalone microservice
because OpenCASCADE is too heavy for the main Railway backend.

The ERP calls POST /analyze with {step_base64} and gets back geometry + view PNGs,
which it feeds (with the user's prompt) to the AI fixture generator.
"""
import base64
import os
import tempfile
from typing import List, Optional
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="Denplex CAD Service", version="1.0")


class AnalyzeIn(BaseModel):
    step_base64: str
    views: int = 3


# Default view set for /analyze and /fixture-build. Drawing-to-CAD adds a front view (looking at
# the part from -Y, Z up) so its renders line up with a standard first-angle drawing layout.
VIEW_PLAN = [((1, 1, 1), (0, 0, 1), "iso"), ((0, 0, 1), (0, 1, 0), "top"), ((1, 0, 0), (0, 0, 1), "right")]
VIEW_PLAN_DRAWING = [((1, -1, 1), (0, 0, 1), "iso"), ((0, -1, 0), (0, 0, 1), "front"),
                     ((0, 0, 1), (0, 1, 0), "top"), ((1, 0, 0), (0, 0, 1), "right")]


def _render_views(wp, n, tmp, plan=None):
    """Shared SVG->PNG rendering, used by /analyze, /fixture-build and /build-part."""
    import cairosvg
    from cadquery import exporters
    views = []
    plan = plan or VIEW_PLAN
    for d, _up, name in plan[:max(0, min(int(n or 0), len(plan)))]:
        svgp = os.path.join(tmp, f"{name}.svg")
        try:
            exporters.export(wp, svgp, exportType="SVG",
                             opt={"width": 640, "height": 480, "projectionDir": d,
                                  "showAxes": False, "strokeWidth": 0.4,
                                  # cadquery's SVG default marginLeft/marginTop (200/20) is sized for
                                  # width=None auto-fit mode; with explicit width+height it instead
                                  # shoves the model off-canvas for anything wider than it is tall.
                                  # Small, roughly-square margins keep the model centred either way.
                                  "marginLeft": 25, "marginTop": 25})
            png = cairosvg.svg2png(url=svgp, output_width=640, output_height=480, background_color="white")
            views.append(base64.b64encode(png).decode())
        except Exception:
            pass
    return views


def _render_views_shaded(wp, n, tmp, plan=None):
    """Real shaded offscreen render via VTK (grey solid faces + dark edges, white background) —
    much closer to a SolidWorks/Fusion 'shaded with edges' view than the plain wireframe SVG export.
    Needs the container's virtual display (see Dockerfile: xvfb-run wraps the whole process) because
    VTK's render window talks to an X server even in offscreen mode."""
    import cadquery as cq
    import vtk

    stlp = os.path.join(tmp, "shaded.stl")
    cq.exporters.export(wp, stlp, tolerance=0.15, angularTolerance=0.3)

    reader = vtk.vtkSTLReader()
    reader.SetFileName(stlp)
    reader.Update()
    if reader.GetOutput().GetNumberOfPoints() == 0:
        raise RuntimeError("STL tessellation produced no geometry")

    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputConnection(reader.GetOutputPort())

    actor = vtk.vtkActor()
    actor.SetMapper(mapper)
    prop = actor.GetProperty()
    prop.SetColor(0.82, 0.82, 0.84)
    prop.SetAmbient(0.35)
    prop.SetDiffuse(0.7)
    prop.SetSpecular(0.15)
    prop.SetSpecularPower(20)
    # Raw per-triangle edges (EdgeVisibilityOn) draw every STL tessellation diagonal across flat
    # faces too, which looks like cross-hatching instead of clean CAD lines — especially bad on
    # square-on top/right views where a flat face fills the frame. Instead: shade with edges OFF,
    # and draw only real sharp/boundary edges via vtkFeatureEdges as a separate black line actor.
    prop.EdgeVisibilityOff()

    feat = vtk.vtkFeatureEdges()
    feat.SetInputConnection(reader.GetOutputPort())
    feat.BoundaryEdgesOn()
    feat.FeatureEdgesOn()
    feat.SetFeatureAngle(30)
    feat.NonManifoldEdgesOff()
    feat.ManifoldEdgesOff()
    feat.ColoringOff()
    edge_mapper = vtk.vtkPolyDataMapper()
    edge_mapper.SetInputConnection(feat.GetOutputPort())
    edge_actor = vtk.vtkActor()
    edge_actor.SetMapper(edge_mapper)
    edge_actor.GetProperty().SetColor(0.12, 0.12, 0.12)
    edge_actor.GetProperty().SetLineWidth(1.4)

    renderer = vtk.vtkRenderer()
    renderer.AddActor(actor)
    renderer.AddActor(edge_actor)
    renderer.SetBackground(1, 1, 1)

    renwin = vtk.vtkRenderWindow()
    renwin.SetOffScreenRendering(1)
    renwin.AddRenderer(renderer)
    renwin.SetSize(640, 480)

    cam = renderer.GetActiveCamera()
    cam.ParallelProjectionOn()

    plan = plan or VIEW_PLAN
    views = []
    for direction, up, _name in plan[:max(0, min(int(n or 0), len(plan)))]:
        renderer.ResetCamera()
        bounds = actor.GetBounds()
        cx = (bounds[0] + bounds[1]) / 2.0
        cy = (bounds[2] + bounds[3]) / 2.0
        cz = (bounds[4] + bounds[5]) / 2.0
        diag = ((bounds[1] - bounds[0]) ** 2 + (bounds[3] - bounds[2]) ** 2 + (bounds[5] - bounds[4]) ** 2) ** 0.5
        dist = max(diag, 1.0) * 2.0
        cam.SetFocalPoint(cx, cy, cz)
        cam.SetPosition(cx + direction[0] * dist, cy + direction[1] * dist, cz + direction[2] * dist)
        cam.SetViewUp(*up)
        renderer.ResetCamera()
        renderer.ResetCameraClippingRange()
        renwin.Render()

        w2i = vtk.vtkWindowToImageFilter()
        w2i.SetInput(renwin)
        w2i.SetInputBufferTypeToRGB()
        w2i.Update()
        writer = vtk.vtkPNGWriter()
        writer.SetWriteToMemory(1)
        writer.SetInputConnection(w2i.GetOutputPort())
        writer.Write()
        result = writer.GetResult()
        png_bytes = bytes(memoryview(result))
        if not png_bytes:
            raise RuntimeError("VTK produced an empty PNG")
        views.append(base64.b64encode(png_bytes).decode())
    return views


def _render_views_best(wp, n, tmp, plan=None):
    """Try the shaded VTK render first; silently fall back to the wireframe SVG render if VTK/xvfb
    isn't available or errors for any reason, so a rendering problem never breaks the whole request."""
    try:
        views = _render_views_shaded(wp, n, tmp, plan)
        if views:
            return views
    except Exception:
        pass
    return _render_views(wp, n, tmp, plan)


# ---------------- Fixture concept -> real parametric CAD (Phase C) ----------------
# The AI fixture generator now emits a numeric "geometry" spec (base plate + posts + clamps
# + a simple part proxy) alongside its text brief. This turns that spec into an actual
# CadQuery solid and renders it the same way as a real STEP part, so the PDF gets a genuine
# 3D render of the PROPOSED FIXTURE instead of an AI hand-drawn SVG sketch. It's a simplified
# parametric approximation (box/cylinder primitives) — not as polished as a hand-modelled
# SolidWorks assembly, but real solid geometry with correct proportions and topology.

class CutoutIn(BaseModel):
    x_mm: float = 0
    y_mm: float = 0
    w_mm: float = 30
    h_mm: float = 30

class BasePlateIn(BaseModel):
    length_mm: float = 200
    width_mm: float = 120
    thickness_mm: float = 12
    cutouts: List[CutoutIn] = []

class PostIn(BaseModel):
    x_mm: float = 0
    y_mm: float = 0
    height_mm: float = 60
    width_mm: float = 20
    top: str = "v_groove"          # v_groove | flat | pin
    pin_diameter_mm: float = 8

class ClampIn(BaseModel):
    x_mm: float = 0
    y_mm: float = 0
    height_mm: float = 60

class PartProxyIn(BaseModel):
    type: str = "none"             # tube | block | none
    length_mm: float = 100
    diameter_mm: float = 20
    x_mm: float = 0
    y_mm: float = 0
    z_mm: float = 0
    axis: str = "x"                # x | y

class FixtureBuildIn(BaseModel):
    base_plate: BasePlateIn = BasePlateIn()
    posts: List[PostIn] = []
    clamps: List[ClampIn] = []
    part_proxy: Optional[PartProxyIn] = None
    views: int = 3


def _build_fixture_solid(spec: "FixtureBuildIn"):
    import cadquery as cq
    bp = spec.base_plate

    plate = (cq.Workplane("XY")
             .box(bp.length_mm, bp.width_mm, bp.thickness_mm)
             .translate((bp.length_mm / 2, bp.width_mm / 2, bp.thickness_mm / 2)))
    for c in (bp.cutouts or []):
        cutter = (cq.Workplane("XY")
                  .box(max(c.w_mm, 1), max(c.h_mm, 1), bp.thickness_mm + 4)
                  .translate((c.x_mm, c.y_mm, bp.thickness_mm / 2)))
        try:
            plate = plate.cut(cutter)
        except Exception:
            pass

    combined = plate
    for p in (spec.posts or []):
        w = max(p.width_mm, 6)
        h = max(p.height_mm, 10)
        post = (cq.Workplane("XY").box(w, w, h).translate((0, 0, h / 2)))
        if p.top == "v_groove":
            depth = w * 0.4
            pts = [(-w, h), (0, h - depth), (w, h)]
            try:
                tool = (cq.Workplane("XZ")
                        .polyline(pts).close()
                        .extrude(w * 2)
                        .translate((0, -w, 0)))
                post = post.cut(tool)
            except Exception:
                pass
        elif p.top == "pin":
            try:
                pin = (cq.Workplane("XY")
                       .circle(max(p.pin_diameter_mm, 2) / 2)
                       .extrude(h * 0.3)
                       .translate((0, 0, h)))
                post = post.union(pin)
            except Exception:
                pass
        post = post.translate((p.x_mm, p.y_mm, bp.thickness_mm))
        try:
            combined = combined.union(post)
        except Exception:
            pass

    for c in (spec.clamps or []):
        ch = max(c.height_mm, 20)
        try:
            base = cq.Workplane("XY").box(15, 15, ch).translate((0, 0, ch / 2))
            arm = cq.Workplane("XY").box(45, 12, 10).translate((22, 0, ch - 5))
            clamp = base.union(arm).translate((c.x_mm, c.y_mm, bp.thickness_mm))
            combined = combined.union(clamp)
        except Exception:
            pass

    pp = spec.part_proxy
    if pp and pp.type in ("tube", "block"):
        try:
            length = max(pp.length_mm, 10)
            dia = max(pp.diameter_mm, 4)
            if pp.type == "tube":
                proxy = cq.Workplane("YZ").circle(dia / 2).extrude(length)
                if pp.axis == "x":
                    proxy = proxy.rotate((0, 0, 0), (0, 1, 0), 90)
            else:
                if pp.axis == "x":
                    proxy = cq.Workplane("XY").box(length, dia, dia)
                else:
                    proxy = cq.Workplane("XY").box(dia, length, dia)
            proxy = proxy.translate((pp.x_mm, pp.y_mm, pp.z_mm))
            combined = combined.union(proxy)
        except Exception:
            pass

    return combined


@app.post("/fixture-build")
def fixture_build(spec: FixtureBuildIn):
    tmp = tempfile.mkdtemp()
    try:
        solid = _build_fixture_solid(spec)
    except Exception as e:
        raise HTTPException(400, f"Could not build fixture geometry: {e}")
    views = []
    try:
        views = _render_views_best(solid, spec.views, tmp)
    except Exception:
        views = []
    if not views:
        raise HTTPException(502, "Fixture geometry built but rendering failed (no views produced).")
    return {"ok": True, "views": views, "view_count": len(views)}


@app.get("/health")
def health():
    return {"ok": True, "service": "denplex-cad"}


@app.post("/analyze")
def analyze(inp: AnalyzeIn):
    import cadquery as cq
    from cadquery import exporters

    raw = base64.b64decode((inp.step_base64 or "").split(",")[-1])
    if not raw:
        raise HTTPException(400, "Empty STEP payload")
    tmp = tempfile.mkdtemp()
    sp = os.path.join(tmp, "part.step")
    with open(sp, "wb") as fh:
        fh.write(raw)

    try:
        wp = cq.importers.importStep(sp)
    except Exception as e:
        raise HTTPException(400, f"Could not read STEP: {e}")

    geom = {}
    try:
        solid = wp.val()
        bb = solid.BoundingBox()
        geom["bbox_mm"] = {"x": round(bb.xlen, 2), "y": round(bb.ylen, 2), "z": round(bb.zlen, 2)}
        try:
            geom["volume_cm3"] = round(solid.Volume() / 1000.0, 2)
        except Exception:
            pass
        planar = 0
        cyl = 0
        dias = []
        try:
            faces = solid.Faces()
        except Exception:
            faces = []
        for f in faces:
            try:
                gt = f.geomType()
            except Exception:
                gt = ""
            if gt == "PLANE":
                planar += 1
            elif gt == "CYLINDER":
                cyl += 1
                try:
                    dias.append(round(f.radius() * 2, 1))
                except Exception:
                    pass
        geom["planar_faces"] = planar
        geom["cylindrical_faces"] = cyl
        if dias:
            from collections import Counter
            geom["hole_or_round_diameters_mm"] = [d for d, _ in Counter(dias).most_common(12)]
    except Exception as e:
        geom["warning"] = f"geometry partial: {e}"

    # Tessellate to STL mesh for the in-ERP viewer (most reliable CadQuery export; no WASM in browser)
    mesh_b64 = ""
    mesh_fmt = ""
    try:
        meshp = os.path.join(tmp, "model.stl")
        cq.exporters.export(wp, meshp, tolerance=0.1, angularTolerance=0.2)
        with open(meshp, "rb") as fh:
            mesh_b64 = base64.b64encode(fh.read()).decode()
        mesh_fmt = "stl"
    except Exception:
        # fallback: try GLB
        try:
            asm = cq.Assembly(wp)
            glbp = os.path.join(tmp, "model.glb")
            asm.save(glbp)
            with open(glbp, "rb") as fh:
                mesh_b64 = base64.b64encode(fh.read()).decode()
            mesh_fmt = "glb"
        except Exception:
            mesh_b64 = ""; mesh_fmt = ""

    try:
        views = _render_views_best(wp, inp.views, tmp)
    except Exception:
        views = []

    return {"ok": True, "geometry": geom, "views": views, "view_count": len(views),
            "mesh_base64": mesh_b64, "mesh_format": mesh_fmt}


# ---------------- Machining check (can this part be milled as drawn?) ----------------
class MachinabilityIn(BaseModel):
    step_base64: str
    min_tool_mm: Optional[float] = None      # smallest end mill the shop uses; None = the check's own default
    material: str = ""                       # the ERP's material name; only metal or plastic matters here
    axes: int = 3
    simultaneous_axes: int = 3
    picture: bool = True


@app.post("/machinability")
def machinability_check(inp: MachinabilityIn):
    """Findings for the Machining Quote page. A part that can't be judged is a normal answer with
    status "not_checked" and a reason, never an error and never a pass. Runs in its own process."""
    import machinability as mc
    try:
        raw = base64.b64decode((inp.step_base64 or "").split(",")[-1])
    except Exception:
        raw = b""
    if not raw:
        raise HTTPException(400, "Empty STEP payload")
    return mc.check_bytes(raw, {"min_tool_mm": inp.min_tool_mm, "material": inp.material, "axes": inp.axes,
                                "simultaneous_axes": inp.simultaneous_axes}, picture=inp.picture)


# ---------------- Drawing-to-CAD (2D drawing -> reviewed part spec -> STEP/STL) ----------------
# The ERP's AI reads a 2D drawing into a "part spec" (base body + machining features, see
# part_builder.py for the format and coordinate system). A person reviews and corrects that spec
# in the ERP, then the ERP posts it here to build the real solid.

class BuildPartIn(BaseModel):
    spec: dict
    views: int = 4           # 0 = no renders (faster); up to 4 = iso, front, top, right
    name: str = "part"


@app.post("/build-part")
def build_part_endpoint(inp: BuildPartIn):
    from part_builder import build_part, geometry_summary, export_files
    try:
        wp, report, frame = build_part(inp.spec or {})
    except Exception as e:
        raise HTTPException(400, f"Could not build the base body: {e}")
    try:
        geom = geometry_summary(wp, inp.spec or {}, frame)
    except Exception as e:
        geom = {"warning": f"geometry partial: {e}"}
    safe = "".join(ch for ch in (inp.name or "part") if ch.isalnum() or ch in "-_") or "part"
    try:
        files = export_files(wp, safe)
    except Exception as e:
        raise HTTPException(500, f"Part built but export failed: {e}")
    views = []
    if inp.views:
        try:
            views = _render_views_best(wp, inp.views, files["tmp"], VIEW_PLAN_DRAWING)
        except Exception:
            views = []
    return {"ok": True, "report": report, "geometry": geom,
            "step_base64": files["step_base64"], "stl_base64": files["stl_base64"],
            "views": views, "view_names": [p[2] for p in VIEW_PLAN_DRAWING[:len(views)]]}


class DxfIn(BaseModel):
    dxf_base64: str


@app.post("/dxf-render")
def dxf_render(inp: DxfIn):
    """Render a DXF drawing to a PNG the vision model can read, and pull out the exact dimension
    values and text the file carries (a DXF stores each dimension's true measurement, which is
    more reliable than reading digits off a picture)."""
    import io
    import ezdxf
    from ezdxf import recover
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from ezdxf.addons.drawing import RenderContext, Frontend
    from ezdxf.addons.drawing.matplotlib import MatplotlibBackend

    raw = base64.b64decode((inp.dxf_base64 or "").split(",")[-1])
    if not raw:
        raise HTTPException(400, "Empty DXF payload")
    tmp = tempfile.mkdtemp()
    p = os.path.join(tmp, "drawing.dxf")
    with open(p, "wb") as fh:
        fh.write(raw)
    try:
        doc, _auditor = recover.readfile(p)
    except Exception as e:
        raise HTTPException(400, f"Could not read DXF: {e}")
    msp = doc.modelspace()

    dims, texts = [], []
    for e in msp:
        t = e.dxftype()
        try:
            if t == "DIMENSION":
                meas = None
                try:
                    meas = e.get_measurement()
                    if hasattr(meas, "magnitude"):
                        meas = None   # angular/ordinate vectors: keep the override text only
                except Exception:
                    meas = None
                dims.append({"measurement": round(float(meas), 4) if isinstance(meas, (int, float)) else None,
                             "text": (e.dxf.get("text") or "").strip(), "dimtype": int(e.dimtype) & 7})
            elif t in ("TEXT", "MTEXT"):
                txt = e.plain_text() if t == "MTEXT" else e.dxf.text
                txt = (txt or "").strip()
                if txt:
                    texts.append(txt[:200])
        except Exception:
            continue

    fig = plt.figure(figsize=(16, 11.3), dpi=150)
    ax = fig.add_axes([0, 0, 1, 1])
    try:
        from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy, ColorPolicy
        cfg = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.BLACK)
        ctx = RenderContext(doc)
        Frontend(ctx, MatplotlibBackend(ax), config=cfg).draw_layout(msp, finalize=True)
        ax.set_facecolor("white")
        buf = io.BytesIO()
        fig.savefig(buf, format="png", facecolor="white", dpi=150)
        png_b64 = base64.b64encode(buf.getvalue()).decode()
    except Exception as e:
        raise HTTPException(500, f"Could not render DXF: {e}")
    finally:
        plt.close(fig)
    return {"ok": True, "png_base64": png_b64, "dimensions": dims[:400], "texts": texts[:300],
            "units": int(doc.header.get("$INSUNITS", 0))}


class DrawingGeometryIn(BaseModel):
    file_base64: str
    kind: str                # "dxf" or "pdf"
    part_name: str = ""
    material: str = ""


@app.post("/drawing-geometry")
def drawing_geometry(inp: DrawingGeometryIn):
    """Free reader: the outline and holes of a DXF or CAD-exported PDF, read with geometry code (no AI).
    Returns a draft part spec for the review screen, or ok=false with a plain reason (e.g. a scanned PDF)."""
    from drawing_reader import read_drawing
    raw = base64.b64decode((inp.file_base64 or "").split(",")[-1])
    if not raw:
        raise HTTPException(400, "Empty file")
    try:
        return read_drawing(raw, (inp.kind or "").lower(), inp.part_name, inp.material)
    except Exception as e:
        return {"ok": False, "reason": "error", "message": f"The free reader could not read this file ({str(e)[:200]}). "
                                                           "Type the part in below, or use an AI level."}


# ---------------- Fixture generator v2 (part reading + real fixture assembly) ----------------
# See fixture_v2.py. /fixture-v2/part lists the part's faces and holes (optionally after turning
# it onto its datums); /fixture-v2/build builds the checked scheme into a STEP + GLB assembly.

class FixtureV2PartIn(BaseModel):
    step_base64: str
    orient: Optional[dict] = None      # {"a": [nx,ny,nz], "b": [nx,ny,nz]} outward normals of datums A, B
    views: int = 3


@app.post("/fixture-v2/part")
def fixture_v2_part(inp: FixtureV2PartIn):
    import fixture_v2 as fx
    raw = base64.b64decode((inp.step_base64 or "").split(",")[-1])
    if not raw:
        raise HTTPException(400, "Empty STEP payload")
    try:
        feat, shape = fx.read_part(raw, inp.orient)
    except Exception as e:
        raise HTTPException(400, f"Could not read the STEP part: {e}")
    views = []
    if inp.views:
        import cadquery as cq
        try:
            views = _render_views_best(cq.Workplane("XY").add(shape), inp.views, tempfile.mkdtemp())
        except Exception:
            views = []
    return {"ok": True, "features": feat, "views": views}


class FixtureV2BuildIn(BaseModel):
    spec: dict
    part_step_base64: str = ""
    orient: Optional[dict] = None
    views: int = 3


@app.post("/fixture-v2/build")
def fixture_v2_build(inp: FixtureV2BuildIn):
    import fixture_v2 as fx
    part_shape = None
    if inp.part_step_base64:
        try:
            raw = base64.b64decode(inp.part_step_base64.split(",")[-1])
            part_shape, _m, _s = fx.oriented_part(raw, inp.orient)
        except Exception:
            part_shape = None       # build around a box of the part's size instead
    try:
        res = fx.build_fixture(inp.spec, part_shape)
    except Exception as e:
        raise HTTPException(400, f"Could not build the fixture: {e}")
    views = []
    try:
        views = _render_views_best(res["compound"], inp.views, tempfile.mkdtemp())
    except Exception:
        views = []
    files = res.pop("files", {})
    res.pop("compound", None)
    return {"ok": True, **res, "views": views,
            "step_base64": base64.b64encode(files["step"]).decode() if files.get("step") else "",
            "glb_base64": base64.b64encode(files["glb"]).decode() if files.get("glb") else "",
            "made_zip_base64": base64.b64encode(files["made_zip"]).decode() if files.get("made_zip") else "",
            "dxf_zip_base64": base64.b64encode(files["dxf_zip"]).decode() if files.get("dxf_zip") else ""}
