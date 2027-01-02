"""
Machining check: can this STEP part be milled as drawn, and what will make it expensive?

Reads one solid with OpenCASCADE (through CadQuery) and measures it exactly, face by face and edge
by edge. It never changes the part and never prices anything. The Machining Quote page shows the
result beside the quote, so a failed or slow check must never stop a price.

What it looks for (each is a RULE below):
  sharp_corner   inside corners no round cutter can make (a pocket corner drawn square)
  small_radius   inside corner radii smaller than the shop's smallest cutter
  tool_reach     cutting that needs a long thin tool: depth against the widest tool that fits
  narrow_gap     slots and gaps narrower than the smallest cutter
  deep_hole      hole depth against its diameter
  small_hole     holes under 1 mm
  thin_wall      walls too thin to survive cutting
  tall_wall      ribs that are tall for their thickness, so they shake
  undercut       faces no straight tool sees; made with a T-slot or groove cutter, or not at all
  tilted_access  faces the CHOSEN machine only reaches with the part tilted
  closed_void    a hollow with no way in

Two levels only: "cannot" (can't be milled as drawn) and "hard" (can be made, costs more).

THE LIMITS ARE GENERAL PRACTICE, NOT DENPLEX'S OWN. Hole, wall and cavity figures are the usual
published CNC design-guide ones; figures marked "working limit" are ours and are there to be tuned.
All of them are in LIMITS, and every finding carries the value measured and the limit it was held to.

A RULE THAT COULD NOT BE JUDGED IS "not_checked", NEVER "passed". The same goes for the whole part:
two bodies in one file, no closed solid, too many faces or running out of time all say so.

Method, in one paragraph: points are spread over every face, and straight lines are cast from them
through the solid. Inward gives wall thickness, outward gives gaps, and along the tool directions
gives what a cutter can see. An inside edge is makeable when a square end mill standing on one of
its two faces has a clear way in, or a V cutter between them has.

Known blind spots, listed to the user in NOT_COVERED: tolerances, threads, finish, clamping, tool
holder clashes. Freeform (spline) surfaces are sampled for reach and thickness, but their smallest
curvature is not measured.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

Vec = Tuple[float, float, float]

LIMITS = {
    "min_tool_mm": 3.0,          # smallest end mill the shop uses; the page can change it
    "micro_tool_mm": 1.0,        # under this, milling is not realistic (wire-cut, EDM, saw) - working limit
    "reach_hard": 5.0,           # depth / widest tool that fits - working limit (guides say 4)
    "reach_cannot": 20.0,        # - working limit
    "hole_hard": 10.0,           # depth / diameter: 4 is easy, 10 is typical, 40 is the most possible
    "hole_cannot": 40.0,
    "hole_small_mm": 1.0,
    "wall_metal_hard": 0.8, "wall_metal_cannot": 0.5,
    "wall_plastic_hard": 1.5, "wall_plastic_cannot": 1.0,
    "rib_ratio": 8.0,            # height / thickness of a standing wall - working limit
    "max_faces": 3000,
}
PLASTICS = {"nylon", "teflon", "delrin", "ptfe", "pom", "abs", "peek", "hdpe", "acrylic"}

RULES = {
    "closed_void": "Closed hollows",
    "sharp_corner": "Sharp inside corners",
    "small_radius": "Small corner radii",
    "narrow_gap": "Narrow slots and gaps",
    "tool_reach": "Deep, narrow cutting",
    "undercut": "Undercuts",
    "tilted_access": "Angled faces",
    "deep_hole": "Deep holes",
    "small_hole": "Very small holes",
    "thin_wall": "Thin walls",
    "tall_wall": "Tall thin ribs",
}
NOT_COVERED = ["tolerances", "threads", "surface finish", "clamping", "tool holder clashes"]

EPS = 0.02          # mm a sample point is lifted off its face before a line is cast from it
MAX_PLACES = 8      # places listed per finding; the count is always the full one


class NotChecked(Exception):
    """The part could not be judged. The message is shown to the person."""


# ---------------------------------------------------------------- vectors

def _dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def _add(a, b, k=1.0): return (a[0] + k * b[0], a[1] + k * b[1], a[2] + k * b[2])
def _neg(a): return (-a[0], -a[1], -a[2])
def _len(a): return math.sqrt(_dot(a, a))
def _dist(a, b): return _len(_add(a, b, -1.0))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a):
    n = _len(a)
    return (a[0] / n, a[1] / n, a[2] / n) if n > 1e-12 else (0.0, 0.0, 0.0)


# ---------------------------------------------------------------- reading the part

class Face:
    __slots__ = ("i", "shape", "kind", "area", "samples", "radius", "axis", "origin", "angle",
                 "lo", "hi", "concave", "full")


class Edge:
    __slots__ = ("faces", "pts", "length")


class Mesh:
    """The part as fine triangles, for the yes-or-no question "is the way clear?", which is asked tens
    of thousands of times. The triangles stay within half of EPS of the true surface, so a point lifted
    EPS off a face is always on the open side of them. Measurements never come from here."""

    def __init__(self, solid, far: float):
        import numpy as np
        from vtkmodules.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray
        from vtkmodules.vtkCommonCore import mutable, vtkPoints
        from vtkmodules.vtkCommonDataModel import vtkCellArray, vtkPolyData, vtkStaticCellLocator
        verts, tris = solid.tessellate(EPS / 2, 0.2)
        if not tris:
            raise ValueError("no triangles")
        pts = vtkPoints()
        pts.SetData(numpy_to_vtk(np.array([v.toTuple() for v in verts], dtype=float), deep=True))
        t = np.array(tris, dtype=np.int64)
        cells = vtkCellArray()
        cells.SetCells(len(t), numpy_to_vtkIdTypeArray(
            np.hstack([np.full((len(t), 1), 3, dtype=np.int64), t]).ravel(), deep=True))
        self.poly = vtkPolyData()
        self.poly.SetPoints(pts)
        self.poly.SetPolys(cells)
        self.find = vtkStaticCellLocator()
        self.find.SetDataSet(self.poly)
        self.find.BuildLocator()
        self.far = far
        self._out = (mutable(0.0), [0.0] * 3, [0.0] * 3, mutable(0))

    def blocked(self, p: Vec, d: Vec) -> bool:
        t, x, pc, sub = self._out
        # Not 0: with no tolerance a line through the seam between two triangles slips past both.
        return bool(self.find.IntersectWithLine(p, _add(p, d, self.far), 1e-5, t, x, pc, sub))


class Caster:
    """Exact line-against-face hits. A line is only tried on faces whose box it passes through, nearest
    box first: on a 400-face part that is a few faces instead of all of them."""

    def __init__(self, faces, far: float):
        import numpy as np
        from OCP.BRepBndLib import BRepBndLib
        from OCP.Bnd import Bnd_Box
        self.np, self.far = np, far
        self.faces, self._tools = faces, [None] * len(faces)
        self.bad: set = set()                   # faces OpenCASCADE can't cross with a line
        lo, hi = [], []
        for f in faces:
            b = Bnd_Box()
            BRepBndLib.AddOptimal_s(f, b, False, False)
            c = b.Get()
            lo.append(c[:3])
            hi.append(c[3:])
        self.lo, self.hi = np.array(lo) - 1e-3, np.array(hi) + 1e-3
        self.last = None                        # (face number, u, v) of the last nearest hit

    def _tool(self, i):
        if self._tools[i] is None:
            from OCP.IntCurvesFace import IntCurvesFace_Intersector
            self._tools[i] = IntCurvesFace_Intersector(self.faces[i], 1e-6)
        return self._tools[i]

    def first(self, p: Vec, d: Vec, any_hit: bool = False) -> Optional[float]:
        from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
        np = self.np
        self.last = None
        dd = np.array([c if abs(c) > 1e-12 else 1e-12 for c in d])
        a, b = (self.lo - p) / dd, (self.hi - p) / dd
        enter = np.minimum(a, b).max(axis=1)
        leave = np.maximum(a, b).min(axis=1)
        maybe = np.nonzero((leave >= enter) & (leave > 1e-7))[0]
        if not len(maybe):
            return None
        line = gp_Lin(gp_Pnt(*p), gp_Dir(*d))
        best = None
        for i in maybe[np.argsort(enter[maybe])]:
            if best is not None and enter[i] > best:
                break
            try:
                tool = self._tool(int(i))
                tool.Perform(line, 1e-7, self.far)
                if not tool.IsDone():
                    raise RuntimeError("no answer")
                for k in range(1, tool.NbPnt() + 1):
                    w = tool.WParameter(k)
                    if best is None or w < best:
                        best = w
                        self.last = (int(i), tool.UParameter(k), tool.VParameter(k))
            except Exception:
                self.bad.add(int(i))
                continue
            if any_hit and best is not None:
                return best
        return best


class Part:
    """One solid, with its faces sampled, its inside edges listed and a line caster over it."""

    def __init__(self, solid, deadline: float):
        self.solid = solid
        self.deadline = deadline
        bb = solid.BoundingBox()
        self.box = ((bb.xmin, bb.ymin, bb.zmin), (bb.xmax, bb.ymax, bb.zmax))
        self.size = (bb.xlen, bb.ylen, bb.zlen)
        self.diag = _len(self.size)
        self._caster = Caster([f.wrapped for f in solid.Faces()], self.diag * 2.0)
        self.flawed = False
        self.unread_faces = 0
        self.unread_edges = 0
        try:
            self._mesh = Mesh(solid, self.diag * 2.0)
        except Exception as e:
            print(f"machining check: no mesh, using exact lines: {e!r}", file=sys.stderr)
            self._mesh = None
        self.faces: List[Face] = []
        self.edges: List[Edge] = []

    def tick(self):
        if time.monotonic() > self.deadline:
            raise TimeoutError()

    # ---- lines through the solid
    def cast(self, p: Vec, d: Vec) -> Optional[float]:
        """Distance from p to the first surface along d, or None when nothing is in the way."""
        return self._caster.first(p, d)

    def clear(self, p: Vec, d: Vec, exact: bool = False) -> bool:
        """Nothing in the way along d. The mesh can only err one way, by calling a line that skims a
        curved wall blocked, so anything that turns on a "blocked" is asked again with exact=True."""
        if self._mesh is not None and not exact:
            return not self._mesh.blocked(p, d)
        return self._caster.first(p, d, any_hit=True) is None

    # ---- faces and edges
    def read(self):
        for i, f in enumerate(self.solid.Faces()):
            self.tick()
            try:
                self.faces.append(_read_face(i, f))
            except Exception:
                self.unread_faces += 1
        self._read_edges()

    def _read_edges(self):
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
        from OCP.TopExp import TopExp
        from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape, TopTools_ShapeMapHasher
        from OCP.TopoDS import TopoDS
        hasher = TopTools_ShapeMapHasher
        index: Dict[int, List[Face]] = {}
        for f in self.faces:
            index.setdefault(hasher.HashCode_s(f.shape, 2 ** 31 - 1), []).append(f)
        emap = TopTools_IndexedDataMapOfShapeListOfShape()
        TopExp.MapShapesAndAncestors_s(self.solid.wrapped, TopAbs_EDGE, TopAbs_FACE, emap)
        for k in range(1, emap.Extent() + 1):
            self.tick()
            e = TopoDS.Edge_s(emap.FindKey(k))
            owners = []
            for s in emap.FindFromIndex(k):
                hit = next((f for f in index.get(hasher.HashCode_s(s, 2 ** 31 - 1), []) if f.shape.IsSame(s)), None)
                if hit is not None and hit not in owners:
                    owners.append(hit)
            if len(owners) != 2:
                continue            # a seam, or an edge of a face that could not be read
            try:
                ed = _read_edge(e, owners)
            except Exception:
                self.unread_edges += 1
                continue
            if ed is not None:
                self.edges.append(ed)


def _face_normal(props, u, v):
    from OCP.gp import gp_Pnt, gp_Vec
    p, n = gp_Pnt(), gp_Vec()
    props.Normal(u, v, p, n)
    nn = (n.X(), n.Y(), n.Z())
    if _len(nn) < 1e-12:
        raise ValueError("no normal here")
    return (p.X(), p.Y(), p.Z()), _unit(nn)


def _read_face(i: int, cqf) -> Face:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepGProp import BRepGProp_Face
    from OCP.BRepTopAdaptor import BRepTopAdaptor_FClass2d
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_IN
    from OCP.gp import gp_Pnt2d

    f = Face()
    f.i, f.shape, f.kind, f.area = i, cqf.wrapped, cqf.geomType(), cqf.Area()
    f.radius = f.axis = f.origin = None
    f.angle = f.lo = f.hi = 0.0
    f.concave = f.full = False

    u0, u1, v0, v1 = BRepTools.UVBounds_s(f.shape)
    props = BRepGProp_Face(f.shape)
    inside = BRepTopAdaptor_FClass2d(f.shape, 1e-7)
    # More points on bigger faces, never fewer than a 3 x 3 grid inside the outline.
    n = 3 if f.area < 100 else (4 if f.area < 2500 else 6)
    f.samples = []
    for grid in (n, 9, 21):                     # a thin or ragged face needs a finer grid to be hit
        for a in range(grid):
            for b in range(grid):
                u = u0 + (u1 - u0) * (a + 0.5) / grid
                v = v0 + (v1 - v0) * (b + 0.5) / grid
                if inside.Perform(gp_Pnt2d(u, v)) != TopAbs_IN:
                    continue
                try:
                    f.samples.append(_face_normal(props, u, v))
                except ValueError:
                    continue
        if len(f.samples) >= 3:
            break
    if not f.samples:
        raise ValueError("no point found on this face")
    if len(f.samples) > 36:
        f.samples = f.samples[:: len(f.samples) // 36 + 1]

    if f.kind == "CYLINDER":
        cyl = BRepAdaptor_Surface(f.shape).Cylinder()
        ax = cyl.Axis()
        d, o = ax.Direction(), ax.Location()
        f.radius, f.axis = cyl.Radius(), (d.X(), d.Y(), d.Z())
        f.origin = (o.X(), o.Y(), o.Z())
        f.angle = u1 - u0
        base = _dot(f.origin, f.axis)
        f.lo, f.hi = base + v0, base + v1
        p, nrm = f.samples[len(f.samples) // 2]
        rel = _add(p, f.origin, -1.0)
        radial = _add(rel, f.axis, -_dot(rel, f.axis))
        f.concave = _dot(radial, nrm) < 0       # the outside of the metal points at the axis
        f.full = f.angle > 2 * math.pi - 0.02
    return f


def _read_edge(e, owners) -> Optional[Edge]:
    """The edge if it is a sharp inside (concave) one, else None."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepGProp import BRepGProp_Face
    from OCP.GCPnts import GCPnts_AbscissaPoint
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Pnt, gp_Vec

    if BRep_Tool.Degenerated_s(e):
        return None
    crv = BRepAdaptor_Curve(e)
    t0, t1 = crv.FirstParameter(), crv.LastParameter()
    length = GCPnts_AbscissaPoint.Length_s(crv)
    if length < 0.05:
        return None

    def side(face):
        """(normal at t, sign of the edge's direction round this face)"""
        ex = TopExp_Explorer(face.shape, TopAbs_EDGE)
        while ex.More():
            c = TopoDS.Edge_s(ex.Current())
            if c.IsSame(e):
                return -1.0 if c.Orientation() == TopAbs_REVERSED else 1.0
            ex.Next()
        raise ValueError("edge not on its face")

    s1 = side(owners[0])
    pcs = []
    for f in owners:
        pc = BRep_Tool.CurveOnSurface_s(e, f.shape, 0.0, 0.0)
        if pc is None:
            raise ValueError("no curve on the face")
        pcs.append((pc, BRepGProp_Face(f.shape)))
    pts = []
    for k in (0.2, 0.5, 0.8):
        t = t0 + (t1 - t0) * k
        p, tv = gp_Pnt(), gp_Vec()
        crv.D1(t, p, tv)
        tan = _unit((tv.X(), tv.Y(), tv.Z()))
        ns = []
        for pc, props in pcs:
            uv = pc.Value(t)
            ns.append(_face_normal(props, uv.X(), uv.Y())[1])
        n1, n2 = ns
        if _dot(n1, n2) > math.cos(math.radians(20)):
            return None                         # smooth, or so blunt that the cutter's flank makes it
        into = _cross(n1, (tan[0] * s1, tan[1] * s1, tan[2] * s1))    # into face 1, square to the edge
        if _dot(into, n2) <= 1e-6:
            return None                         # an outside edge
        pts.append(((p.X(), p.Y(), p.Z()), tan, n1, n2))
    ed = Edge()
    ed.faces, ed.pts, ed.length = owners, pts, length
    return ed


def load_solid(path: str):
    import cadquery as cq
    try:
        vals = cq.importers.importStep(path).vals()
    except Exception:
        raise NotChecked("The STEP file could not be read.")
    solids = [s for v in vals for s in v.Solids()]
    if not solids:
        raise NotChecked("The file holds surfaces only, not a closed solid part.")
    if len(solids) > 1:
        raise NotChecked(f"The file holds {len(solids)} separate bodies. Check one part at a time.")
    s = solids[0]
    if not s.isValid():
        try:
            fixed = s.fix().Solids()
            if len(fixed) == 1 and abs(fixed[0].Volume() - s.Volume()) < 0.001 * abs(s.Volume()):
                s = fixed[0]
        except Exception:
            pass                                # measured as it is; see Part.flawed
    if s.Volume() <= 0 or (len(s.Shells()) > 1 and not s.isValid()):
        raise NotChecked("The solid in this file is damaged. Export the STEP again from your CAD.")
    n = len(s.Faces())
    if n > LIMITS["max_faces"]:
        raise NotChecked(f"The part has {n} faces, more than this check can measure ({LIMITS['max_faces']}).")
    return s


# ---------------------------------------------------------------- tool directions

def part_frame(part: Part) -> List[Vec]:
    """The three square directions the part is built on, whatever way it lies in the file."""
    votes: List[List[Any]] = []
    for f in part.faces:
        if f.kind == "PLANE":
            d, w = f.samples[0][1], f.area
        elif f.kind == "CYLINDER":
            d, w = f.axis, f.area
        else:
            continue
        for row in votes:
            if abs(_dot(row[0], d)) > 0.9999:
                row[1] += w
                break
        else:
            votes.append([d, w])
    if not votes:
        return [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
    votes.sort(key=lambda r: -r[1])
    z = votes[0][0]
    x = next((d for d, _ in votes[1:] if abs(_dot(d, z)) < 0.001), None)
    if x is None:
        t = (1.0, 0.0, 0.0) if abs(z[0]) < 0.9 else (0.0, 1.0, 0.0)
        x = _unit(_cross(t, z))
    return [x, _cross(z, x), z]


def _ring(axis: Vec, step_deg: float) -> List[Vec]:
    t = (1.0, 0.0, 0.0) if abs(axis[0]) < 0.9 else (0.0, 1.0, 0.0)
    a = _unit(_cross(t, axis))
    b = _cross(axis, a)
    out = []
    for k in range(int(round(360 / step_deg))):
        g = math.radians(k * step_deg)
        out.append(_add((a[0] * math.cos(g), a[1] * math.cos(g), a[2] * math.cos(g)), b, math.sin(g)))
    return out


def _dome() -> List[Vec]:
    """About 200 directions spread evenly over the whole sphere."""
    n, out = 200, []
    for k in range(n):
        z = 1 - 2 * (k + 0.5) / n
        r = math.sqrt(1 - z * z)
        g = k * math.pi * (3 - math.sqrt(5))
        out.append((r * math.cos(g), r * math.sin(g), z))
    return out


# ---------------------------------------------------------------- the check

class Findings:
    def __init__(self):
        self.rows: Dict[Tuple[str, str], List[dict]] = {}

    def add(self, rule, level, at, value, limit, mark=None, **more):
        """`at` is where it was measured; `mark` is where to point at it from outside, like a hole's mouth."""
        row = {"at": [round(c, 2) for c in at], "value": round(value, 2), "limit": round(limit, 2), **more}
        if mark is not None:
            row["mark"] = [round(c, 2) for c in mark]
        self.rows.setdefault((rule, level), []).append(row)


class Check:
    def __init__(self, part: Part, opts: Dict[str, Any]):
        self.p = part
        self.lim = dict(LIMITS)
        t = opts.get("min_tool_mm")
        if t:
            self.lim["min_tool_mm"] = min(max(float(t), 0.2), 50.0)
        self.material = str(opts.get("material") or "")
        self.plastic = self.material.strip().lower() in PLASTICS
        self.axes = int(opts.get("axes") or 3)
        self.simultaneous = int(opts.get("simultaneous_axes") or self.axes)
        self.out = Findings()
        self.status: Dict[str, dict] = {k: {"status": "not_checked", "note": ""} for k in RULES}
        self.frame = part_frame(part)
        x, y, z = self.frame
        self.square = [z, _neg(z), x, _neg(x), y, _neg(y)]
        self.kinds = {f.i: f.kind for f in part.faces}
        self._stuck_edges: Dict[Edge, bool] = {}
        self.undercuts: Dict[int, tuple] = {}     # face number -> (rank, sort key, figures, point)

    # ---- run every rule; one that fails or runs out of time is "not checked", the rest still count
    def run(self):
        steps = [
            (("closed_void",), self.voids),
            (("deep_hole", "small_hole"), self.holes),
            (("undercut", "tilted_access"), self.access),
            (("sharp_corner",), self.sharp_corners),
            (("small_radius",), self.radii),
            (("narrow_gap", "tool_reach"), self.gaps),
            (("thin_wall", "tall_wall"), self.walls),
        ]
        late = False
        for names, fn in steps:
            if late:
                note = "ran out of time"
            else:
                try:
                    fn()
                    note = None
                except TimeoutError:
                    late, note = True, "ran out of time"
                except Exception as e:
                    print(f"machining check: {fn.__name__} failed: {e!r}", file=sys.stderr)
                    note = "could not be measured on this part"
            for n in names:
                found = any(r == n for r, _ in self.out.rows)
                if note:
                    self.status[n] = {"status": "not_checked", "note": note}
                elif self._partly(n):
                    self.status[n] = {"status": "not_checked", "note": self._partly(n)}
                else:
                    self.status[n] = {"status": "found" if found else "passed", "note": ""}

    def _partly(self, rule):
        if rule == "closed_void":
            return ""
        if self.p.flawed:
            return "the model has small errors, so a pass can't be trusted"
        if self.p.unread_faces or self.p._caster.bad:
            return f"{self.p.unread_faces + len(self.p._caster.bad)} face(s) could not be measured"
        if rule == "sharp_corner" and self.p.unread_edges:
            return f"{self.p.unread_edges} edge(s) could not be read"
        return ""

    # ---- hollows
    def voids(self):
        shells = self.p.solid.Shells()
        if len(shells) < 2:
            return
        shells.sort(key=lambda s: -s.BoundingBox().DiagonalLength)
        for s in shells[1:]:
            c = s.BoundingBox().center
            self.out.add("closed_void", "cannot", (c.x, c.y, c.z), s.BoundingBox().DiagonalLength, 0)

    # ---- holes: inside cylinders that close on themselves, split faces joined first
    def bores(self) -> List[dict]:
        if hasattr(self, "_bores"):
            return self._bores
        groups: List[dict] = []
        for f in self.p.faces:
            if f.kind != "CYLINDER" or not f.concave:
                continue
            for g in groups:
                if abs(g["r"] - f.radius) > 1e-3 or abs(_dot(g["axis"], f.axis)) < 0.99999:
                    continue
                rel = _add(f.origin, g["origin"], -1.0)
                if _len(_add(rel, g["axis"], -_dot(rel, g["axis"]))) > 1e-3:
                    continue
                s = 1.0 if _dot(g["axis"], f.axis) > 0 else -1.0
                lo, hi = sorted((s * f.lo, s * f.hi))
                if lo > g["hi"] + 0.01 or hi < g["lo"] - 0.01:
                    continue                    # same line, but another hole further along
                g["lo"], g["hi"] = min(g["lo"], lo), max(g["hi"], hi)
                g["faces"].append(f)
                break
            else:
                groups.append({"r": f.radius, "axis": f.axis, "origin": f.origin,
                               "lo": f.lo, "hi": f.hi, "faces": [f]})
        for g in groups:
            area = sum(f.area for f in g["faces"])
            depth = max(g["hi"] - g["lo"], 1e-6)
            g["depth"] = depth
            g["wrap"] = area / (2 * math.pi * g["r"] * depth)      # 1.0 is a whole hole
            g["angle"] = max(f.angle for f in g["faces"])
            if len(g["faces"]) > 1:
                g["angle"] = min(sum(f.angle for f in g["faces"]), 2 * math.pi)
            mid = (g["lo"] + g["hi"]) / 2 - _dot(g["origin"], g["axis"])
            g["centre"] = _add(g["origin"], g["axis"], mid)
            g["hole"] = g["angle"] > math.radians(300) and g["wrap"] > 0.5
        self._bores = groups
        return groups

    def holes(self):
        for g in self.bores():
            self.p.tick()
            if not g["hole"]:
                continue
            d = 2 * g["r"]
            ratio = g["depth"] / d
            at = g["centre"]
            way = self._way_out(at, [g["axis"], _neg(g["axis"])])
            mark = _add(at, way, g["depth"] / 2) if way else None
            if d < self.lim["hole_small_mm"] - 1e-6:
                self.out.add("small_hole", "hard", at, d, self.lim["hole_small_mm"], mark, depth=round(g["depth"], 2))
            for level, lim in (("cannot", self.lim["hole_cannot"]), ("hard", self.lim["hole_hard"])):
                if ratio > lim + 1e-6:
                    self.out.add("deep_hole", level, at, ratio, lim, mark, diameter=round(d, 2), depth=round(g["depth"], 2))
                    break

    def _way_out(self, p: Vec, dirs: List[Vec]) -> Optional[Vec]:
        return next((d for d in dirs if self.p.clear(p, d)), None)

    def _mouth(self, f: Face, pt: Vec, n: Vec) -> Optional[Vec]:
        """The top of this wall straight above pt, where a slot or pocket opens."""
        spans = self._spans(f)
        best = None
        for k, d in enumerate(self.square):
            if abs(_dot(d, n)) <= 0.05 and self._sees(pt, n, d):
                up = spans[k][1] - _dot(pt, d)
                if best is None or up < best[0]:
                    best = (up, _add(pt, d, up))
        return best[1] if best else None

    # ---- what a straight tool can see
    def _sees(self, pt: Vec, n: Vec, d: Vec, exact: bool = False) -> bool:
        return _dot(n, d) > -1e-4 and self.p.clear(_add(pt, n, EPS), d, exact)

    def _first_way(self, pt: Vec, n: Vec, dirs: List[Vec]) -> Optional[Vec]:
        """The first of dirs a straight tool sees this point from. A "none" is always an exact one."""
        for exact in (False, True):
            got = next((d for d in dirs if self._sees(pt, n, d, exact)), None)
            if got is not None:
                return got
        return None

    def access(self):
        # Directions other features of this part already ask for: angled faces and angled holes.
        named: List[Vec] = []
        for f in self.p.faces:
            d = f.samples[0][1] if f.kind == "PLANE" else (f.axis if f.kind == "CYLINDER" else None)
            if d and len(named) < 60 and not any(abs(_dot(d, e)) > 0.9999 for e in self.square + named):
                named += [d, _neg(d)]
        dome = _dome()
        tilted: List[Tuple[Face, Vec, Vec, Vec]] = []
        hidden: Dict[int, List[tuple]] = {}
        # A hole is made along its own axis, however much of its wall can be seen from elsewhere.
        self._leaning = {}
        for g in self.bores():
            if g["hole"] and not any(abs(_dot(g["axis"], d)) > 0.9999 for d in self.square):
                way = next((d for d in (g["axis"], _neg(g["axis"])) if self.p.clear(g["centre"], d)), None)
                if way:
                    self._leaning.update({f.i: way for f in g["faces"]})
                    f = g["faces"][0]
                    tilted.append((f, f.samples[0][0], f.samples[0][1], way))
        for f in self.p.faces:
            self.p.tick()
            if f.i in self._leaning:
                continue
            for pt, n in f.samples:
                if self._first_way(pt, n, self.square):
                    continue
                got = self._first_way(pt, n, [n] + named)
                side = None
                if got is None:
                    # A groove first, a lucky line of sight second: a slanting look into a groove
                    # doesn't mean a cutter can stand there and make it.
                    side = self._side_cutter(pt, n)
                    if side is None or side[0] > side[1]:
                        got = next((d for d in dome if self._sees(pt, n, d)), None)
                if got is not None:
                    tilted.append((f, pt, n, got))
                else:
                    hidden.setdefault(f.i, []).append((pt, side))
        for i, pts in hidden.items():
            self.undercuts[i] = min((self._rank(side) + (pt,) for pt, side in pts), key=lambda r: r[:2])
        # An inside edge can be part of a groove too, where the groove's faces are seen from its end.
        for e in self.p.edges:
            self.p.tick()
            row = self._groove_edge(e)
            if row:
                for f in e.faces:
                    if f.i not in self.undercuts or row[:2] < self.undercuts[f.i][:2]:
                        self.undercuts[f.i] = row
        self._undercut_findings()
        self._tilted([t for t in tilted if t[0].i not in self.undercuts])

    @staticmethod
    def _rank(side):
        """(0 no way in, 1 too far in, 2 a groove cutter reaches; then the deepest first), and the figures."""
        if side is None:
            return 0, 0.0, None
        return (1 if side[0] > side[1] else 2), -side[0], side

    def _undercut_findings(self):
        """One finding per groove: its floor and two sides are one job, not three."""
        group = {i: i for i in self.undercuts}

        def root(i):
            while group[i] != i:
                i = group[i]
            return i
        for e in self.p.edges:
            a, b = (f.i for f in e.faces)
            if a in group and b in group:
                group[root(a)] = root(b)
        best: Dict[int, tuple] = {}
        for i, row in self.undercuts.items():
            r = root(i)
            if r not in best or row[:2] < best[r][:2]:
                best[r] = row
        for rank, _, side, pt in best.values():
            self.out.add("undercut", "hard" if rank == 2 else "cannot", pt, side[0] if side else 0,
                         side[1] if side else 0, blind=side is None)

    def _side_cutter(self, pt: Vec, n: Vec) -> Optional[Tuple[float, float]]:
        """For a face nothing straight sees: (how far it sits past the opening, half the opening).

        A T-slot or groove cutter goes in through the opening and then sideways to the face. The most
        a disc that fits the opening reaches past its edge is half the opening's width.
        """
        return self._through_opening(_add(pt, n, EPS), n, [d for d in self.square if abs(_dot(d, n)) < 0.01])

    def _through_opening(self, start: Vec, move: Vec, ways: List[Vec]) -> Optional[Tuple[float, float]]:
        """Walk from `start` along `move`: where does the way out along one of `ways` open, and how wide?"""
        gap = self.p.cast(start, move)
        if gap is None or gap < 0.05:
            return None
        best, steps = None, 25
        cell = gap / steps
        for d in ways:
            lo = None
            for k in range(steps + 1):
                open_here = k < steps and self.p.clear(_add(start, move, cell * (k + 0.5)), d)
                if open_here and lo is None:
                    lo = k
                elif not open_here and lo is not None:
                    past, half = lo * cell, (k - lo) * cell / 2
                    if best is None or past * best[1] < best[0] * half:
                        best = (past, half)
                    lo = None
        return best

    def _groove_edge(self, e: Edge):
        """The undercut row for an inside edge at the bottom or top of a T-slot or dovetail, else None."""
        if not self._stuck(e):
            return None
        p, tan, n1, n2 = e.pts[1]
        q = _add(p, _unit(_add(n1, n2)), EPS * 2)
        best = None
        for floor, wall in ((n1, n2), (n2, n1)):
            along = _cross(floor, tan)          # along the floor, away from the wall
            if _dot(along, wall) < 0:
                along = _neg(along)
            got = self._through_opening(q, along, [floor, _neg(floor)])
            if got and (best is None or got[0] * best[1] < best[0] * got[1]):
                best = got
        return self._rank(best) + (p,) if best else None

    def _tilted(self, tilted):
        """Faces seen only with the part tilted, held against what the chosen machine can do."""
        if not tilted:
            return
        if self.axes >= 5:
            return
        rest = tilted
        if self.axes == 4:
            # One rotary axis: the part may turn about any ONE of its square directions.
            best = None
            for ax in self.frame:
                ring = _ring(ax, 7.5)
                left = []
                for f, pt, n, got in tilted:
                    self.p.tick()
                    square_to = _unit(_add(n, ax, -_dot(n, ax))) if abs(_dot(n, ax)) < 0.999 else None
                    dirs = ([got] if abs(_dot(got, ax)) < 0.02 else []) + ([square_to] if square_to else []) + ring
                    if f.i in self._leaning:
                        ok = abs(_dot(got, ax)) < 0.002
                    else:
                        ok = any(self._sees(pt, n, d) for d in dirs) or any(
                            self._sees(pt, n, d, True) for d in dirs[:2])
                    if not ok:
                        left.append((f, pt, n, got))
                if best is None or len(left) < len(best):
                    best = left
            rest = best or []
        seen: Dict[int, tuple] = {}
        for f, pt, n, got in rest:
            seen.setdefault(f.i, (f, pt, n, got))
        for f, pt, n, got in seen.values():
            lean = math.degrees(math.acos(min(1.0, max(abs(_dot(got, q)) for q in self.frame))))
            self.out.add("tilted_access", "hard", pt, lean, 0, face=f.i)

    # ---- inside edges
    def _stuck(self, e: Edge) -> bool:
        """No straight tool makes this inside edge."""
        if e not in self._stuck_edges:
            stuck = 0
            for p, _tan, n1, n2 in e.pts:
                mid = _unit(_add(n1, n2))
                q = _add(p, mid, EPS * 2)       # just off both faces
                # A square end mill standing on either face, or a V cutter pointing between them. The V
                # counts only where a cutter would really stand: along one of the part's own directions,
                # or on a V that is itself at an angle.
                v = any(_dot(mid, d) > 0.999 for d in self.square) or not any(
                    max(_dot(n1, d), _dot(n2, d)) > 0.999 for d in self.square)
                if not any(self.p.clear(q, d, exact) for exact in (False, True)
                           for d in ([n1, n2, mid] if v else [n1, n2])):
                    stuck += 1
            self._stuck_edges[e] = stuck >= 2
        return self._stuck_edges[e]

    def sharp_corners(self):
        for e in self.p.edges:
            self.p.tick()
            if e.faces[0].i in self.undercuts or e.faces[1].i in self.undercuts:
                continue                        # a groove cutter's edge: the undercut rule has it
            if self._stuck(e):
                p, tan, n1, n2 = e.pts[1]
                way = self._way_out(_add(p, _unit(_add(n1, n2)), EPS * 2), [tan, _neg(tan)])
                self.out.add("sharp_corner", "cannot", p, 0, self.lim["min_tool_mm"] / 2,
                             _add(p, way, e.length / 2) if way else None, height=round(e.length, 2))

    def _corner_faces(self):
        """Inside cylinders that are not holes: rounded corners, slot ends, floor radii."""
        for g in self.bores():
            if g["hole"]:
                continue
            f = max(g["faces"], key=lambda q: q.area)
            if f.i in self.undercuts:
                continue
            yield g, f

    def _made_from_side(self, f: Face) -> bool:
        """True when a ball nose, or a cutter from an open side, sweeps this radius."""
        for d in self.square:
            if abs(_dot(d, f.axis)) > 0.01:
                continue
            if all(self._sees(pt, n, d) or self._sees(pt, n, d, True) for pt, n in f.samples):
                return True
        return False

    def radii(self):
        need = self.lim["min_tool_mm"] / 2
        for g, f in self._corner_faces():
            self.p.tick()
            r = g["r"]
            if r >= need - 1e-6:
                continue
            level = "cannot" if r < self.lim["micro_tool_mm"] / 2 - 1e-6 else "hard"
            pt, n = f.samples[len(f.samples) // 2]
            self.out.add("small_radius", level, pt, r, need, self._mouth(f, pt, n), height=round(g["depth"], 2))

    # ---- gaps, and how long and thin the tool has to be
    def _reach(self, f: Face, pt: Vec, n: Vec) -> Optional[float]:
        """Least depth a tool runs down to the bottom of this wall, over the ways in. None: no way."""
        spans = self._spans(f)
        for exact in (False, True):
            ways = [spans[k][1] - spans[k][0] for k, d in enumerate(self.square)
                    if abs(_dot(d, n)) <= 0.05 and self._sees(pt, n, d, exact)]
            if ways:
                return min(ways)
        return None

    def _spans(self, f: Face):
        cache = getattr(self, "_span_cache", None)
        if cache is None:
            cache = self._span_cache = {}
        if f.i not in cache:
            from OCP.BRepAdaptor import BRepAdaptor_Curve
            from OCP.TopAbs import TopAbs_EDGE
            from OCP.TopExp import TopExp_Explorer
            from OCP.TopoDS import TopoDS
            pts = [p for p, _ in f.samples]
            ex = TopExp_Explorer(f.shape, TopAbs_EDGE)
            while ex.More():
                c = BRepAdaptor_Curve(TopoDS.Edge_s(ex.Current()))
                a, b = c.FirstParameter(), c.LastParameter()
                for k in range(9):
                    q = c.Value(a + (b - a) * k / 8)
                    pts.append((q.X(), q.Y(), q.Z()))
                ex.Next()
            cache[f.i] = [(min(_dot(p, d) for p in pts), max(_dot(p, d) for p in pts)) for d in self.square]
        return cache[f.i]

    def gaps(self):
        holes = {f.i for g in self.bores() if g["hole"] for f in g["faces"]}
        # The sides of a groove round a shaft: ordinary lathe work, so only odd ones are worth saying.
        ringed = {f.i: o.radius for e in self.p.edges for f in e.faces for o in e.faces
                  if f.kind == "PLANE" and o.full and not o.concave}
        # One row per pair of walls: a slot is one place, however many points were measured in it.
        narrow: Dict[frozenset, tuple] = {}
        deep: Dict[Any, tuple] = {}
        for f in self.p.faces:
            self.p.tick()
            if f.i in holes or f.i in self.undercuts or f.kind not in ("PLANE", "CYLINDER", "CONE"):
                continue
            if f.kind == "CYLINDER" and f.concave:
                continue                        # rounded corners are judged by their own radius below
            for pt, n in f.samples:
                g = self.p.cast(_add(pt, n, EPS), n)
                if g is None:
                    continue
                g += EPS
                if not self._faces_back(n):
                    continue                    # a floor under a slope, not two walls
                pair = frozenset((f.i, self.p._caster.last[0]))
                reach = self._reach(f, pt, n)
                if reach is None:
                    continue                    # a floor below a ceiling: nothing goes down between
                if f.i in ringed:
                    reach = max(reach / 2 - ringed[f.i], 0.0)       # in from the outside, not right across
                if f.i in ringed and g >= self.lim["micro_tool_mm"] and reach <= self.lim["reach_hard"] * g:
                    continue
                row = (reach / g, g, reach, pt, f, n)
                if pair not in deep or row[0] > deep[pair][0]:
                    deep[pair] = row
                if g < self.lim["min_tool_mm"] - 1e-6 and (pair not in narrow or g < narrow[pair][0]):
                    narrow[pair] = (g, pt, reach, f, n)
        for g, f in self._corner_faces():
            self.p.tick()
            if self._made_from_side(f):
                continue
            pt, n = f.samples[len(f.samples) // 2]
            deep[f.i] = (g["depth"] / (2 * g["r"]), 2 * g["r"], g["depth"], pt, f, n)

        for w, pt, reach, f, n in sorted(narrow.values(), key=lambda r: r[0]):
            level = "cannot" if w < self.lim["micro_tool_mm"] - 1e-6 else "hard"
            self.out.add("narrow_gap", level, pt, w, self.lim["min_tool_mm"], self._mouth(f, pt, n), depth=round(reach, 2))
        # Too small for any cutter is already said by the gap and radius rules.
        rows = [r for r in deep.values() if r[0] > self.lim["reach_hard"] + 1e-6 and r[1] >= self.lim["micro_tool_mm"] - 1e-6]
        for ratio, tool, depth, pt, f, n in sorted(rows, key=lambda r: -r[0]):
            level, lim = (("cannot", self.lim["reach_cannot"]) if ratio > self.lim["reach_cannot"]
                          else ("hard", self.lim["reach_hard"]))
            self.out.add("tool_reach", level, pt, ratio, lim, self._mouth(f, pt, n), tool=round(tool, 2), depth=round(depth, 2))

    def _faces_back(self, n: Vec) -> bool:
        """The surface just hit faces against n (within 45 degrees): the other wall of a gap."""
        fn = self._hit_normal()
        return fn is not None and _dot(fn, n) < -0.7

    def _hit_normal(self) -> Optional[Vec]:
        """Outward normal of the surface the last line hit. Called straight after a cast."""
        from OCP.BRepGProp import BRepGProp_Face
        hit = self.p._caster.last
        if hit is None:
            return None
        try:
            return _face_normal(BRepGProp_Face(self.p._caster.faces[hit[0]]), hit[1], hit[2])[1]
        except Exception:
            return None

    # ---- walls
    def walls(self):
        hard = self.lim["wall_plastic_hard" if self.plastic else "wall_metal_hard"]
        cannot = self.lim["wall_plastic_cannot" if self.plastic else "wall_metal_cannot"]
        thinnest = min(self.p.size)
        thin: Dict[frozenset, tuple] = {}
        tall: Dict[frozenset, tuple] = {}
        for f in self.p.faces:
            self.p.tick()
            ribs: Dict[int, List[tuple]] = {}
            for pt, n in f.samples:
                back = _neg(n)
                t = self.p.cast(_add(pt, back, 1e-4), back)
                if t is None:
                    continue
                t += 1e-4
                other = self._hit_normal()
                if other is None or _dot(other, n) > -0.9:
                    continue                    # a wedge or a corner, not a wall
                j = self.p._caster.last[0]
                pair = frozenset((f.i, j))
                if t < hard - 1e-6 and (pair not in thin or t < thin[pair][0]):
                    thin[pair] = (t, pt)
                if f.kind == "PLANE" and self.kinds.get(j) == "PLANE" and t < thinnest * 0.95:
                    ribs.setdefault(j, []).append((t, pt))
            for j, rows in ribs.items():
                # A rib is thin over most of the face, not only where something passes close behind it.
                if len(rows) < 0.5 * len(f.samples):
                    continue
                t, pt = min(rows)
                h = self._rib_height(f)
                pair = frozenset((f.i, j))
                if h is not None and h / t > self.lim["rib_ratio"] + 1e-6 and (
                        pair not in tall or h / t < tall[pair][0]):
                    tall[pair] = (h / t, t, h, pt)
        for t, pt, pair in self._beside_holes(hard):
            if pair not in thin or t < thin[pair][0]:
                thin[pair] = (t, pt)
        for t, pt in sorted(thin.values(), key=lambda r: r[0]):
            level, lim = ("cannot", cannot) if t < cannot - 1e-6 else ("hard", hard)
            self.out.add("thin_wall", level, pt, t, lim)
        for ratio, t, h, pt in sorted(tall.values(), key=lambda r: -r[0]):
            self.out.add("tall_wall", "hard", pt, ratio, self.lim["rib_ratio"], thickness=round(t, 2), height=round(h, 2))

    def _beside_holes(self, hard: float):
        """Metal left between a hole and a flat side or a neighbouring hole. It is thinnest along one line,
        which spread-out points can miss, so it is measured straight at each flat side and neighbour."""
        flats: List[Vec] = []
        for f in self.p.faces:
            if f.kind == "PLANE" and not any(_dot(f.samples[0][1], d) > 0.9999 for d in flats):
                flats.append(f.samples[0][1])
        holes = [g for g in self.bores() if g["hole"]]
        for g in holes:
            self.p.tick()
            ways = [d for d in flats if abs(_dot(d, g["axis"])) < 0.001]
            for o in holes:
                if o is g or abs(_dot(o["axis"], g["axis"])) < 0.9999:
                    continue
                rel = _add(o["origin"], g["origin"], -1.0)
                rel = _add(rel, g["axis"], -_dot(rel, g["axis"]))
                if g["r"] + o["r"] < _len(rel) < g["r"] + o["r"] + hard:
                    ways.append(_unit(rel))
            for d in ways:
                for h in (-0.4, 0.0, 0.4):
                    pt = _add(_add(g["centre"], g["axis"], h * g["depth"]), d, g["r"])
                    t = self.p.cast(_add(pt, d, 1e-4), d)
                    if t is None or t + 1e-4 >= hard - 1e-6:
                        continue
                    other = self._hit_normal()
                    if other is not None and _dot(other, d) > 0.9:
                        yield t + 1e-4, pt, frozenset((g["faces"][0].i, self.p._caster.last[0]))

    def _rib_height(self, f: Face) -> Optional[float]:
        """The lesser of a flat face's two sizes, along the part's own directions."""
        n = f.samples[0][1]
        sizes = []
        for k, d in enumerate(self.square[::2]):
            if abs(_dot(d, n)) < 0.05:
                lo, hi = self._spans(f)[k * 2]
                sizes.append(hi - lo)
        return min(sizes) if len(sizes) == 2 else None


# ---------------------------------------------------------------- words

def _mm(v):
    return f"{v:.2f}".rstrip("0").rstrip(".") + " mm"


def _x(v):
    return f"{v:.0f}" if v >= 10 else f"{v:.1f}".rstrip("0").rstrip(".")


def describe(rule: str, level: str, places: List[dict], chk: Check) -> Tuple[str, str]:
    """(what is wrong, what to do) for one finding, in plain words, about its worst place."""
    w = places[0]
    tool = _mm(chk.lim["min_tool_mm"])
    if rule == "closed_void":
        return "There's a closed hollow inside the part that no tool can get into.", \
               "Make it in two pieces, or open a way in."
    if rule == "sharp_corner":
        return "Inside corners are drawn square, and a round cutter always leaves a radius.", \
               f"Ask for a radius of {_mm(chk.lim['min_tool_mm'] / 2)} or more, or price wire-cut, EDM or slotting."
    if rule == "small_radius":
        what = f"The smallest inside radius is {_mm(w['value'])}. Your smallest cutter ({tool}) leaves {_mm(w['limit'])}."
        if level == "cannot":
            return what, "Ask for a bigger radius, or price wire-cut or EDM."
        return what, f"Ask for {_mm(w['limit'])} or more, or allow for a smaller, slower cutter."
    if rule == "narrow_gap":
        what = f"The narrowest gap is {_mm(w['value'])} wide and {_mm(w['depth'])} deep."
        if level == "cannot":
            return what, "Too narrow to mill. Ask for a wider gap, or price wire-cut or a slitting saw."
        return what, f"Your smallest cutter is {tool}, so allow for a smaller, slower one."
    if rule == "tool_reach":
        what = f"The cut is {_mm(w['depth'])} deep, and the widest cutter that fits is {_mm(w['tool'])}: {_x(w['value'])} times as deep as wide."
        if level == "cannot":
            return what, "No cutter reaches that far. Ask for a wider opening, or price wire-cut or EDM."
        return what, "Allow for a long tool and slow, light cuts, or ask for bigger corner radii."
    if rule == "deep_hole":
        what = f"The deepest is \u00d8{_mm(w['diameter'])} and {_mm(w['depth'])} deep, {_x(w['value'])} times its diameter."
        if level == "cannot":
            return what, "Past what a gun drill reaches. Drill from both sides, or ask for a bigger hole."
        return what, "Allow for peck drilling with a long drill, or gun drilling."
    if rule == "small_hole":
        return f"The smallest is \u00d8{_mm(w['value'])} and {_mm(w['depth'])} deep.", \
               "Micro drills break easily. Allow extra time, or ask for 1 mm or more."
    if rule == "thin_wall":
        kind = "plastic" if chk.plastic else "metal"
        what = f"The thinnest is {_mm(w['value'])}. The usual least for {kind} is {_mm(chk.lim['wall_plastic_hard' if chk.plastic else 'wall_metal_hard'])}."
        if level == "cannot":
            return what, "It will bend or break while being cut. Ask for a thicker wall."
        return what, "Allow for light finishing cuts, and expect some rejects."
    if rule == "tall_wall":
        return f"The worst stands {_mm(w['height'])} tall and is {_mm(w['thickness'])} thick.", \
               "It will shake while being cut. Allow for light cuts or support, or ask for a thicker rib."
    if rule == "undercut":
        if level == "cannot":
            if w.get("blind"):
                return "Some faces can't be reached by any tool from outside.", \
                       "Split the part, or change the shape so a tool can get in."
            return "Some faces sit too far behind an opening for a T-slot or groove cutter to reach.", \
                   "Ask for a wider opening, or price EDM or a two-piece part."
        return f"Some faces are hidden behind an edge, up to {_mm(w['value'])} back.", \
               "Allow for a T-slot, dovetail or groove cutter, or turn the groove on a lathe."
    if rule == "tilted_access":
        have = "a 4-axis machine" if chk.axes == 4 else "a 3-axis machine"
        return f"These lean up to {max(p['value'] for p in places):.0f}\u00b0, so {have} can't reach them square on.", \
               "Use a 5-axis machine, or allow for an angled fixture and an extra setup."
    return "", ""


def report(chk: Check) -> dict:
    order = list(RULES)
    findings = []
    for (rule, level), places in chk.out.rows.items():
        what, fix = describe(rule, level, places, chk)
        findings.append({"rule": rule, "title": RULES[rule], "level": level, "count": len(places),
                         "what": what, "fix": fix, "places": places[:MAX_PLACES]})
    findings.sort(key=lambda f: (f["level"] != "cannot", order.index(f["rule"])))
    for i, f in enumerate(findings, 1):
        f["n"] = i
    rules = [{"rule": r, "title": RULES[r], **chk.status[r]} for r in order]
    missed = [r for r in rules if r["status"] == "not_checked"]
    if any(f["level"] == "cannot" for f in findings):
        status = "cannot"
    elif findings:
        status = "hard"
    elif missed:
        status = "not_checked"
    else:
        status = "clear"
    notes = []
    big = max(chk.p.size)
    if big < 1 or big > 5000:
        notes.append(f"The part's longest side reads as {_mm(big)}. Check the units in the file.")
    return {
        "ok": True, "status": status, "findings": findings, "rules": rules,
        "complete": not missed, "notes": notes, "not_covered": NOT_COVERED,
        "judged_with": {"min_tool_mm": chk.lim["min_tool_mm"], "material": chk.material,
                        "wall_kind": "plastic" if chk.plastic else "metal", "axes": chk.axes},
        "size_mm": [round(s, 2) for s in chk.p.size], "face_count": len(chk.p.faces) + chk.p.unread_faces,
    }


def not_checked(reason: str) -> dict:
    return {"ok": True, "status": "not_checked", "reason": reason, "findings": [], "complete": False,
            "rules": [{"rule": r, "title": t, "status": "not_checked", "note": ""} for r, t in RULES.items()],
            "notes": [], "not_covered": NOT_COVERED}


def check_file(path: str, opts: Optional[dict] = None, seconds: float = 60.0):
    """(result, solid or None). Never raises for a bad part: that is a "not checked" result."""
    opts = opts or {}
    start = time.monotonic()
    try:
        solid = load_solid(path)
        part = Part(solid, start + seconds)
        part.flawed = not solid.isValid()
        try:
            part.read()
        except TimeoutError:
            raise NotChecked("The part is too complex to measure in time.")
        if not part.faces:
            raise NotChecked("No face of this part could be read.")
        chk = Check(part, opts)
        chk.run()
        res = report(chk)
        res["seconds"] = round(time.monotonic() - start, 1)
        return res, solid
    except NotChecked as e:
        return not_checked(str(e)), None


# ---------------------------------------------------------------- run apart from the web service
# OpenCASCADE can crash outright or run for minutes on an odd file. In a process of its own, that
# costs this one check and nothing else: the CAD service keeps answering.

_ONE_AT_A_TIME = threading.Lock()


def check_bytes(step: bytes, opts: Optional[dict] = None, seconds: float = 60.0, picture: bool = True) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        src, out, job = (os.path.join(tmp, n) for n in ("part.step", "out.json", "job.json"))
        with open(src, "wb") as fh:
            fh.write(step)
        with open(job, "w") as fh:
            json.dump({"opts": opts or {}, "seconds": seconds, "picture": picture}, fh)
        with _ONE_AT_A_TIME:
            try:
                p = subprocess.run([sys.executable, os.path.abspath(__file__), src, out, job],
                                   timeout=seconds + 45, stdout=subprocess.DEVNULL)
                code = p.returncode
            except subprocess.TimeoutExpired:
                code = None
        # The findings are written before the picture is drawn, so they survive a failed picture.
        try:
            with open(out) as fh:
                return json.load(fh)
        except Exception:
            return not_checked("The part took too long to measure." if code is None
                               else "The CAD software stopped while measuring this part.")


def _main(src, out, job):
    with open(job) as fh:
        j = json.load(fh)
    res, solid = check_file(src, j["opts"], j["seconds"])

    def save():
        with open(out + ".new", "w") as fh:
            json.dump(res, fh)
        os.replace(out + ".new", out)

    save()
    if solid is not None and res["findings"] and j.get("picture"):
        try:
            from machinability_picture import draw
            res["pictures"] = draw(solid, res["findings"])
            save()
        except Exception as e:
            print(f"machining check: no picture: {e!r}", file=sys.stderr)


if __name__ == "__main__":
    _main(*sys.argv[1:4])
