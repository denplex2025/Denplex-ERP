"""Pictures for the machining check: the shaded part with each finding's number on it.

Drawn after the findings are saved, so a failed picture costs only the picture. VTK renders the part
the way main.py does (it needs the container's virtual display); the marks are drawn on top.
"""
import base64
import io
import math

from machinability import EPS, Mesh, _add, _unit

SIZE = (900, 640)
RED, AMBER, INK = (200, 30, 30), (180, 83, 9), (30, 30, 30)
# Eight corners to look from; the usual front-right-top one first, so ties go to the familiar view.
CORNERS = [(1, -1, 1), (-1, -1, 1), (1, 1, 1), (-1, 1, 1), (1, -1, -1), (-1, -1, -1), (1, 1, -1), (-1, 1, -1)]


def _points(f):
    """Where to point at a finding: the way in to it first, then the spot itself, worst place first."""
    return [q["mark"] for q in f["places"] if q.get("mark")] + [q["at"] for q in f["places"]]


def _choose(findings, seen):
    """At most two views, picked to show as many findings as they can."""
    def score(c, need):
        return sum(1 for f in need if seen[c][f["n"]])
    first = max(CORNERS, key=lambda c: (score(c, findings), -CORNERS.index(c)))
    left = [f for f in findings if not seen[first][f["n"]]]
    if not left:
        return [first]
    second = max(CORNERS, key=lambda c: (score(c, left), -CORNERS.index(c)))
    return [first, second] if score(second, left) else [first]


def draw(solid, findings):
    import vtk
    from PIL import Image, ImageDraw, ImageFont
    from vtkmodules.util.numpy_support import vtk_to_numpy

    bb = solid.BoundingBox()
    diag = max(math.sqrt(bb.xlen ** 2 + bb.ylen ** 2 + bb.zlen ** 2), 1e-3)
    mesh = Mesh(solid, diag * 3)

    def visible(p, corner):
        d = _unit(corner)
        # A mark sits on a surface or an edge: step off it a little toward the viewer before looking.
        return not mesh.blocked(_add(tuple(p), d, max(EPS * 5, diag * 0.002)), d)
    # For each corner and finding: the first of its points that can be seen from there, or None.
    seen = {c: {f["n"]: next((q for q in _points(f) if visible(q, c)), None) for f in findings} for c in CORNERS}

    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputData(mesh.poly)
    actor = vtk.vtkActor()
    actor.SetMapper(mapper)
    pr = actor.GetProperty()
    pr.SetColor(0.84, 0.85, 0.87)
    pr.SetAmbient(0.35)
    pr.SetDiffuse(0.7)
    # Triangles share points, so shading by point would round every corner off: keep faces flat.
    pr.SetInterpolationToFlat()
    clean = vtk.vtkCleanPolyData()              # joins faces along their edges, so only sharp ones are drawn
    clean.SetInputData(mesh.poly)
    edges = vtk.vtkFeatureEdges()
    edges.SetInputConnection(clean.GetOutputPort())
    edges.BoundaryEdgesOff()
    edges.FeatureEdgesOn()
    edges.SetFeatureAngle(25)
    edges.NonManifoldEdgesOff()
    edges.ManifoldEdgesOff()
    edges.ColoringOff()
    em = vtk.vtkPolyDataMapper()
    em.SetInputConnection(edges.GetOutputPort())
    ea = vtk.vtkActor()
    ea.SetMapper(em)
    ea.GetProperty().SetColor(0.15, 0.15, 0.17)
    ea.GetProperty().SetLineWidth(1.6)
    ren = vtk.vtkRenderer()
    ren.SetBackground(1, 1, 1)
    ren.AddActor(actor)
    ren.AddActor(ea)
    win = vtk.vtkRenderWindow()
    win.SetOffScreenRendering(1)
    win.SetMultiSamples(4)
    win.SetSize(*SIZE)
    win.AddRenderer(ren)
    cam = ren.GetActiveCamera()
    cam.ParallelProjectionOn()
    centre = ((bb.xmin + bb.xmax) / 2, (bb.ymin + bb.ymax) / 2, (bb.zmin + bb.zmax) / 2)

    out = []
    views = _choose(findings, seen)
    for corner in views:
        cam.SetFocalPoint(*centre)
        cam.SetPosition(*_add(centre, _unit(corner), diag * 3))
        cam.SetViewUp(0, 0, 1)
        ren.ResetCamera()
        cam.Zoom(1.25)
        ren.ResetCameraClippingRange()
        win.Render()
        grab = vtk.vtkWindowToImageFilter()
        grab.SetInput(win)
        grab.ReadFrontBufferOff()
        grab.Update()
        im = grab.GetOutput()
        w, h, _ = im.GetDimensions()
        arr = vtk_to_numpy(im.GetPointData().GetScalars()).reshape(h, w, -1)[::-1, :, :3]
        img = Image.fromarray(arr.copy())

        def spot(p):
            ren.SetWorldPoint(p[0], p[1], p[2], 1.0)
            ren.WorldToDisplay()
            x, y, _z = ren.GetDisplayPoint()
            return x, h - y
        pen = ImageDraw.Draw(img)
        font = ImageFont.load_default(size=20)
        taken = []
        shown = []
        for f in findings:
            colour = RED if f["level"] == "cannot" else AMBER
            for q in f["places"]:
                at = next((p for p in (q.get("mark"), q["at"]) if p and visible(p, corner)), None)
                if at:
                    x, y = spot(at)
                    pen.ellipse((x - 5, y - 5, x + 5, y + 5), fill=colour, outline="white", width=1)
        for f in findings:
            at = seen[corner][f["n"]]
            inside = at is None
            if inside:
                # Seen from nowhere: shown on the first picture as an outlined number, "inside the part".
                if corner != views[0] or any(seen[c][f["n"]] for c in views):
                    continue
                at = _points(f)[0]
            shown.append(f["n"])
            colour = RED if f["level"] == "cannot" else AMBER
            x, y = spot(at)
            lx, ly = _free_spot(x, y, w, h, taken)
            taken.append((lx, ly))
            pen.line((x, y, lx, ly), fill=colour, width=2)
            pen.ellipse((lx - 16, ly - 16, lx + 16, ly + 16), fill="white" if inside else colour,
                        outline=colour if inside else "white", width=2)
            pen.text((lx, ly), str(f["n"]), fill=colour if inside else "white", font=font, anchor="mm")
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        out.append({"png_base64": base64.b64encode(buf.getvalue()).decode(), "shows": shown})
    return out


def _free_spot(x, y, w, h, taken):
    """Where the number goes: a short way from its place, clear of the other numbers and the border."""
    for r in (38, 60, 85, 115, 150):
        for k in range(12):
            a = math.radians(-60 + k * 30)
            lx, ly = x + r * math.cos(a), y + r * math.sin(a)
            if 20 < lx < w - 20 and 20 < ly < h - 20 and all((lx - a_) ** 2 + (ly - b_) ** 2 > 38 ** 2 for a_, b_ in taken):
                return lx, ly
    return x, y
