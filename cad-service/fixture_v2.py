"""
Fixture generator v2: the geometry half.

Two jobs, both pure CadQuery/OCP with no web code, so they can be tested on their own:

1. read_part(step_bytes, orient=None)
   Reads a STEP part and lists what a fixture designer needs to see: the main flat faces
   (where they are, which way they face, how big) and the holes and bores (diameter, axis,
   centre, through or blind). With `orient` = {"a": [nx,ny,nz], "b": [...]} it first turns the
   part so datum A faces down (-Z) and datum B faces the front (-Y), then moves it so its
   bounding box starts at (0,0,0). Every coordinate the AI later works in is in THAT frame,
   which is why the AI's numbers can be built exactly.

2. build_fixture(spec)
   Builds a real fixture assembly from a checked scheme: sub-plate, rest pads, round and
   diamond pins, side stops, V-blocks, work supports, swing / strap / toggle clamps, push
   cylinders, and the actual part placed where it sits. Returns STEP (for SolidWorks /
   SolidCAM), GLB (colours, for the ERP's 3D viewer) and the combined solid for renders.

Coordinate frame of a build: the fixture's own. X along the plate, Y across, Z up, origin at
the plate's bottom corner. The part frame (from read_part) is placed at `part_offset`, so a
point (x, y, z) on the part is at (x + ox, y + oy, z + oz) on the fixture.
"""
from __future__ import annotations

import math
import os
import tempfile
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fixture_clamps import build_manual_clamp, footprint_points, made_part_solids
import fixture_laser as fl

LASER_TYPES = ("finger_plate", "finger_l")


# ---------------------------------------------------------------- small vector helpers

def _unit(v: Sequence[float]) -> Tuple[float, float, float]:
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return (v[0] / n, v[1] / n, v[2] / n)


def _dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _r(v, nd=2):
    return round(float(v), nd)


def orientation_matrix(a: Sequence[float], b: Optional[Sequence[float]]) -> List[List[float]]:
    """Rows of the rotation that sends datum A's outward normal to -Z and datum B's to -Y.

    B is made perpendicular to A first (a datum B face is rarely exactly square in a model).
    With no B, any direction perpendicular to A is used for Y.
    """
    a = _unit(a)
    ez = (-a[0], -a[1], -a[2])                       # new +Z, in old coordinates
    if b is None or abs(_dot(_unit(b), a)) > 0.95:
        trial = (1.0, 0.0, 0.0) if abs(a[0]) < 0.9 else (0.0, 1.0, 0.0)
        b = trial
    b = _unit(b)
    bp = _unit(tuple(b[i] - _dot(b, a) * a[i] for i in range(3)))
    ey = (-bp[0], -bp[1], -bp[2])                    # new +Y
    ex = _cross(ey, ez)                              # new +X, right-handed
    return [list(ex), list(ey), list(ez)]


def _apply(m, v):
    return tuple(_dot(m[i], v) for i in range(3))


def _transform_shape(shape, m, t=(0.0, 0.0, 0.0)):
    """Rotate an OCP shape by rows m, then translate by t."""
    from OCP.gp import gp_Trsf
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    import cadquery as cq
    tr = gp_Trsf()
    tr.SetValues(m[0][0], m[0][1], m[0][2], t[0],
                 m[1][0], m[1][1], m[1][2], t[1],
                 m[2][0], m[2][1], m[2][2], t[2])
    out = BRepBuilderAPI_Transform(shape.wrapped, tr, True).Shape()
    return cq.Shape.cast(out)


# ---------------------------------------------------------------- part reading

def load_step(step_bytes: bytes):
    import cadquery as cq
    tmp = tempfile.mkdtemp()
    p = os.path.join(tmp, "part.step")
    with open(p, "wb") as fh:
        fh.write(step_bytes)
    wp = cq.importers.importStep(p)
    vals = wp.vals()
    if not vals:
        raise ValueError("The STEP file holds no solid.")
    if len(vals) == 1:
        return vals[0]
    return cq.Compound.makeCompound(vals)


def oriented_part(step_bytes: bytes, orient: Optional[Dict[str, Any]] = None):
    """The part as a shape in the fixture-design frame, plus the rotation used and the shift."""
    shape = load_step(step_bytes)
    m = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    if orient and orient.get("a"):
        m = orientation_matrix(orient["a"], orient.get("b"))
        shape = _transform_shape(shape, m)
    bb = shape.BoundingBox()
    shift = (-bb.xmin, -bb.ymin, -bb.zmin)
    shape = _transform_shape(shape, [[1, 0, 0], [0, 1, 0], [0, 0, 1]], shift)
    return shape, m, shift


def _cyl_info(face):
    """(radius, axis_dir, axis_point, is_hole) for a cylindrical face, or None."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    try:
        ad = BRepAdaptor_Surface(face.wrapped)
        cyl = ad.Cylinder()
        ax = cyl.Axis()
        d = ax.Direction()
        loc = ax.Location()
        r = cyl.Radius()
        axis = (d.X(), d.Y(), d.Z())
        p0 = (loc.X(), loc.Y(), loc.Z())
        # Inside or outside: at the middle of the face's UV range, a hole's normal points TOWARD
        # the axis. (The face's centroid sits on the axis for a full cylinder, so it can't be used.)
        from OCP.BRepGProp import BRepGProp_Face
        from OCP.gp import gp_Pnt, gp_Vec
        u = (ad.FirstUParameter() + ad.LastUParameter()) / 2
        v = (ad.FirstVParameter() + ad.LastVParameter()) / 2
        pt, nvec = gp_Pnt(), gp_Vec()
        BRepGProp_Face(face.wrapped).Normal(u, v, pt, nvec)
        cv = (pt.X(), pt.Y(), pt.Z())
        rel = tuple(cv[i] - p0[i] for i in range(3))
        along = _dot(rel, axis)
        radial = tuple(rel[i] - along * axis[i] for i in range(3))
        nv = (nvec.X(), nvec.Y(), nvec.Z())
        is_hole = _dot(nv, radial) < 0
        return r, axis, p0, is_hole
    except Exception:
        return None


def _inside(shape, q) -> bool:
    import cadquery as cq
    try:
        return bool(shape.isInside(cq.Vector(*q), 0.01))
    except Exception:
        try:
            return any(sol.isInside(cq.Vector(*q), 0.01) for sol in shape.Solids())
        except Exception:
            return False


def read_features(shape) -> Dict[str, Any]:
    """Faces and holes of a shape, in that shape's own coordinates."""
    bb = shape.BoundingBox()
    size = (bb.xlen, bb.ylen, bb.zlen)
    faces_out: List[Dict[str, Any]] = []
    holes: List[Dict[str, Any]] = []
    try:
        faces = shape.Faces()
    except Exception:
        faces = []

    for f in faces:
        try:
            gt = f.geomType()
        except Exception:
            continue
        if gt == "PLANE":
            try:
                c = f.Center()
                n = f.normalAt(c)
                fb = f.BoundingBox()
                faces_out.append({
                    "normal": [_r(n.x, 3), _r(n.y, 3), _r(n.z, 3)],
                    "center": [_r(c.x), _r(c.y), _r(c.z)],
                    "area_mm2": _r(f.Area(), 1),
                    "extent": [_r(fb.xlen), _r(fb.ylen), _r(fb.zlen)],
                })
            except Exception:
                pass
        elif gt == "CYLINDER":
            info = _cyl_info(f)
            if not info:
                continue
            r, axis, p0, is_hole = info
            # Centre of the cylinder's span along its axis.
            fb = f.BoundingBox()
            corners = [(x, y, z) for x in (fb.xmin, fb.xmax) for y in (fb.ymin, fb.ymax) for z in (fb.zmin, fb.zmax)]
            ts = [_dot(tuple(c[i] - p0[i] for i in range(3)), axis) for c in corners]
            # Only the axis-aligned span matters; the bbox corners overstate it for tilted axes,
            # which is acceptable for a concept.
            tmin, tmax = min(ts), max(ts)
            mid = (tmin + tmax) / 2.0
            centre = tuple(p0[i] + axis[i] * mid for i in range(3))
            holes.append({"radius": r, "axis": axis, "centre": centre, "length": tmax - tmin,
                          "is_hole": is_hole, "area": f.Area(), "p0": p0, "tmin": tmin, "tmax": tmax})

    # Merge split cylinders (half-shells of one hole) and same-axis repeats.
    merged: List[Dict[str, Any]] = []
    for h in holes:
        hit = None
        for m in merged:
            if abs(m["radius"] - h["radius"]) > 0.05 or m["is_hole"] != h["is_hole"]:
                continue
            if abs(abs(_dot(m["axis"], h["axis"])) - 1.0) > 1e-3:
                continue
            d = tuple(h["centre"][i] - m["centre"][i] for i in range(3))
            along = _dot(d, m["axis"])
            off = math.sqrt(max(0.0, _dot(d, d) - along * along))
            if off < 0.05 and abs(along) < (m["length"] + h["length"]) / 2 + 0.05:
                hit = m
                break
        if hit:
            hit["area"] += h["area"]
            hit["length"] = max(hit["length"], h["length"])
        else:
            merged.append(dict(h))

    out_holes = []
    for h in merged:
        ax = h["axis"]
        # Through if both ends of the hole open into air (a probe just past each end is outside).
        k = max(range(3), key=lambda i: abs(ax[i]))
        through = False
        if h["is_hole"]:
            ends_open = []
            for tt in (h["tmin"] - 0.5, h["tmax"] + 0.5):
                q = tuple(h["p0"][i] + ax[i] * tt for i in range(3))
                ends_open.append(not _inside(shape, q))
            through = all(ends_open)
        if ax[k] < 0:
            ax = (-ax[0], -ax[1], -ax[2])
        out_holes.append({
            "kind": "hole" if h["is_hole"] else "boss",
            "diameter_mm": _r(h["radius"] * 2, 2),
            "axis": [_r(ax[0], 3), _r(ax[1], 3), _r(ax[2], 3)],
            "center": [_r(h["centre"][0]), _r(h["centre"][1]), _r(h["centre"][2])],
            "length_mm": _r(h["length"]),
            "through": bool(through),
        })

    # Biggest faces first; drop slivers that no designer would locate on.
    faces_out.sort(key=lambda f: -f["area_mm2"])
    total = sum(f["area_mm2"] for f in faces_out) or 1.0
    faces_out = [f for f in faces_out if f["area_mm2"] >= 0.004 * total][:16]
    out_holes.sort(key=lambda h: (h["kind"] != "hole", -h["diameter_mm"]))
    out_holes = out_holes[:24]
    for i, f in enumerate(faces_out):
        f["id"] = f"F{i + 1}"
        f["label"] = face_label(f["normal"])
    for i, h in enumerate(out_holes):
        h["id"] = f"H{i + 1}" if h["kind"] == "hole" else f"B{i + 1}"

    vol = None
    com = None
    try:
        vol = _r(shape.Volume() / 1000.0, 2)
    except Exception:
        pass
    try:
        import cadquery as cq
        c = cq.Shape.centerOfMass(shape)
        com = [_r(c.x), _r(c.y), _r(c.z)]
    except Exception:
        pass
    return {
        "bbox_mm": {"x": _r(size[0]), "y": _r(size[1]), "z": _r(size[2])},
        "bbox_min": [_r(bb.xmin), _r(bb.ymin), _r(bb.zmin)],
        "volume_cm3": vol,
        "center_of_mass": com,
        "faces": faces_out,
        "holes": out_holes,
    }


def face_label(n: Sequence[float]) -> str:
    names = [("+X", (1, 0, 0)), ("-X", (-1, 0, 0)), ("+Y", (0, 1, 0)), ("-Y", (0, -1, 0)),
             ("+Z", (0, 0, 1)), ("-Z", (0, 0, -1))]
    best = max(names, key=lambda t: _dot(n, t[1]))
    if _dot(n, best[1]) > 0.98:
        return {"+X": "faces +X", "-X": "faces -X", "+Y": "faces +Y", "-Y": "faces -Y",
                "+Z": "faces up", "-Z": "faces down"}[best[0]]
    return "angled"


def suggest_datums(feat: Dict[str, Any]) -> Dict[str, Optional[str]]:
    """A first guess: A = biggest flat face, B = biggest face square to A, C = biggest square to both."""
    faces = feat.get("faces") or []
    if not faces:
        return {"a": None, "b": None, "c": None}
    a = faces[0]
    bb = feat.get("bbox_mm") or {}
    x, y, z = (float(bb.get(k) or 0) for k in ("x", "y", "z"))
    biggest = max(x * y, x * z, y * z, 1.0)
    if float(a.get("area_mm2") or 0) < 0.1 * biggest:
        # Mostly round (tubes, pipes): no flat face worth sitting on, so leave the choice to the AI.
        return {"a": None, "b": None, "c": None}
    b = next((f for f in faces[1:] if abs(_dot(f["normal"], a["normal"])) < 0.1), None)
    c = None
    if b:
        c = next((f for f in faces[1:] if f is not b and abs(_dot(f["normal"], a["normal"])) < 0.1
                  and abs(_dot(f["normal"], b["normal"])) < 0.1), None)
    return {"a": a["id"], "b": b["id"] if b else None, "c": c["id"] if c else None}


def _cyl_span(face, axis, p0):
    """Exact (tmin, tmax) of a cylindrical face along its axis, from its vertices and edge ends."""
    ts = []
    try:
        for v in face.Vertices():
            q = v.toTuple()
            ts.append(_dot(tuple(q[i] - p0[i] for i in range(3)), axis))
    except Exception:
        pass
    if len(ts) < 2:
        fb = face.BoundingBox()
        corners = [(x, y, z) for x in (fb.xmin, fb.xmax) for y in (fb.ymin, fb.ymax) for z in (fb.zmin, fb.zmax)]
        ts = [_dot(tuple(c[i] - p0[i] for i in range(3)), axis) for c in corners]
    return min(ts), max(ts)


def tube_layout(shape) -> Optional[Dict[str, Any]]:
    """A brazed or welded tube assembly: one main pipe (straight or a U) with child tubes joined to it.

    Returns the main pipe's straight legs and each child tube's free end, plus the turn that lays the
    part the way Denplex fixtures hold it: main pipe along X, its legs side by side at one height, and
    the child tubes rising (+Z) to a slotted bar above. None when the part is not a tube assembly.
    """
    try:
        solids = list(shape.Solids()) or [shape]
    except Exception:
        solids = [shape]
    cyl: List[Dict[str, Any]] = []
    for si, sol in enumerate(solids):
        try:
            faces = sol.Faces()
        except Exception:
            continue
        for f in faces:
            try:
                if f.geomType() != "CYLINDER":
                    continue
            except Exception:
                continue
            info = _cyl_info(f)
            if not info or info[3]:          # holes (the bore of a tube) are not wanted here
                continue
            r, axis, p0, _h = info
            if r < 0.8:
                continue
            t0, t1 = _cyl_span(f, axis, p0)
            cyl.append({"r": r, "axis": _unit(axis), "p0": p0, "t0": t0, "t1": t1, "len": t1 - t0, "solid": si})
    if not cyl:
        return None
    main = max(cyl, key=lambda c: c["len"])
    R, m = main["r"], main["axis"]
    if main["len"] < 6 * R:
        return None

    def perp(q):
        rel = tuple(q[i] - main["p0"][i] for i in range(3))
        a = _dot(rel, m)
        return tuple(rel[i] - a * m[i] for i in range(3)), a

    # Straight legs of the main pipe: same direction, about the same size, grouped by their axis line.
    legs: List[Dict[str, Any]] = []
    for c in cyl:
        if abs(_dot(c["axis"], m)) < 0.995 or not (0.8 * R <= c["r"] <= 1.35 * R) or c["len"] < 2 * R:
            continue
        off, _ = perp(c["p0"])
        e0 = tuple(c["p0"][i] + c["axis"][i] * c["t0"] for i in range(3))
        e1 = tuple(c["p0"][i] + c["axis"][i] * c["t1"] for i in range(3))
        a0, a1 = sorted((perp(e0)[1], perp(e1)[1]))
        hit = next((L for L in legs if math.dist(L["off"], off) < 1.0), None)
        if hit:
            hit["a0"], hit["a1"] = min(hit["a0"], a0), max(hit["a1"], a1)
            if c["r"] > hit["r"] + 0.05:
                hit["seat"] = (a0, a1)
            hit["r"] = max(hit["r"], c["r"])
            hit["r_pipe"] = min(hit["r_pipe"], c["r"])
        else:
            legs.append({"off": off, "a0": a0, "a1": a1, "r": c["r"], "r_pipe": c["r"], "seat": (a0, a1)})
    legs.sort(key=lambda L: -(L["a1"] - L["a0"]))
    legs = [L for L in legs if L["a1"] - L["a0"] >= 3 * R][:2]

    # Child tubes: smaller tubes; their free end is the end farthest from the main pipe's axis.
    small = [c for c in cyl if c["r"] < 0.8 * R]
    groups: Dict[Any, List[Dict[str, Any]]] = {}
    if len(solids) > 1:
        for c in small:
            if c["solid"] != main["solid"]:
                groups.setdefault(c["solid"], []).append(c)
    children = []
    for _k, fs in groups.items():
        best = None
        for c in fs:
            for t, sgn in ((c["t0"], -1.0), (c["t1"], 1.0)):
                q = tuple(c["p0"][i] + c["axis"][i] * t for i in range(3))
                d = math.sqrt(sum(v * v for v in perp(q)[0]))
                if best is None or d > best[0]:
                    best = (d, q, tuple(sgn * c["axis"][i] for i in range(3)), c["r"])
        if best and best[0] > 2 * R:
            children.append({"end": best[1], "dir": best[2], "od": 2 * best[3]})
    if not children:
        return None

    mean = [sum(perp(ch["end"])[0][i] for ch in children) / len(children) for i in range(3)]
    if len(legs) >= 2:
        n = _unit(_cross(m, legs[1]["off"] if math.sqrt(sum(v * v for v in legs[1]["off"])) > 1e-6
                         else tuple(legs[1]["off"][i] - legs[0]["off"][i] for i in range(3))))
        if _dot(n, mean) < 0:
            n = (-n[0], -n[1], -n[2])
    else:
        n = _unit(mean)
    b = _cross(m, n)
    orient = {"a": [_r(-v, 6) for v in n], "b": [_r(v, 6) for v in b]}
    # Laid out: main pipe along X. The part may be turned about it (child tubes leaning back), so
    # "up" only has to be square to the pipe.
    oriented = abs(m[0]) > 0.999 and abs(n[0]) < 0.02

    out_legs = []
    for L in legs:
        pt = tuple(main["p0"][i] + L["off"][i] for i in range(3))
        out_legs.append({"od": _r(2 * L["r_pipe"]), "max_od": _r(2 * L["r"]),
                         "y": _r(pt[1]), "z": _r(pt[2]),
                         "x0": _r(main["p0"][0] + m[0] * L["a0"]) if oriented else None,
                         "x1": _r(main["p0"][0] + m[0] * L["a1"]) if oriented else None,
                         "length": _r(L["a1"] - L["a0"]),
                         "seat_x": _r(main["p0"][0] + m[0] * (L["seat"][0] + L["seat"][1]) / 2) if oriented else None})
    if oriented:
        for L in out_legs:
            if L["x0"] > L["x1"]:
                L["x0"], L["x1"] = L["x1"], L["x0"]
    out_children = [{"od": _r(ch["od"]), "end": [_r(v) for v in ch["end"]], "dir": [_r(v, 3) for v in ch["dir"]]}
                    for ch in children]
    out_children.sort(key=lambda c: c["end"][0])
    return {"main_od": _r(2 * R), "axis": [_r(v, 4) for v in m], "up": [_r(v, 4) for v in n],
            "orient": orient, "oriented": oriented, "legs": out_legs, "children": out_children}


def read_part(step_bytes: bytes, orient: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    shape, m, shift = oriented_part(step_bytes, orient)
    feat = read_features(shape)
    feat["oriented"] = bool(orient and orient.get("a"))
    feat["rotation"] = m
    feat["shift"] = [_r(v, 4) for v in shift]
    feat["suggested_datums"] = suggest_datums(feat)
    try:
        feat["tubes"] = tube_layout(shape)
    except Exception:
        feat["tubes"] = None
    return feat, shape


# ---------------------------------------------------------------- fixture building

PLATE_COLOR = (0.62, 0.66, 0.72)
LOCATOR_COLOR = (0.15, 0.17, 0.2)
SUPPORT_COLOR = (0.35, 0.38, 0.45)
CLAMP_COLOR = (0.86, 0.15, 0.15)
PART_COLOR = (0.55, 0.75, 0.95)
MANUAL_CLAMPS = ("strap_clamp", "toggle_clamp", "screw_clamp", "cam_clamp", "wedge_clamp")


def _box(w, d, h, cx, cy, z0):
    import cadquery as cq
    return cq.Workplane("XY").box(max(w, 0.5), max(d, 0.5), max(h, 0.5)).translate((cx, cy, z0 + max(h, 0.5) / 2))


def _cyl(dia, h, cx, cy, z0):
    import cadquery as cq
    return cq.Workplane("XY").circle(max(dia, 0.5) / 2).extrude(max(h, 0.5)).translate((cx, cy, z0))


def _diamond_pin(dia, h, cx, cy, z0, relief_deg):
    """A relieved (diamond) pin: a cylinder with two flats, the flats running along relief_deg.

    The flats are cut parallel to the relief axis, so the pin's full diameter bears across it.
    Land width ~ 1/3 of the diameter, the usual proportion for a relieved pin.
    """
    import cadquery as cq
    r = max(dia, 2) / 2
    land = max(dia / 3.0, 1.0)
    body = cq.Workplane("XY").circle(r).extrude(max(h, 1))
    keep = cq.Workplane("XY").box(dia * 2, land, h * 3).translate((0, 0, h / 2))
    keep = keep.rotate((0, 0, 0), (0, 0, 1), relief_deg + 90.0)
    pin = body.intersect(keep)
    return pin.translate((cx, cy, z0))


def _arm(x0, y0, x1, y1, z, width=18.0, thick=12.0):
    import cadquery as cq
    L = math.hypot(x1 - x0, y1 - y0) or 1.0
    ang = math.degrees(math.atan2(y1 - y0, x1 - x0))
    arm = cq.Workplane("XY").box(L + width / 2, width, thick).translate(((L + width / 2) / 2 - width / 4, 0, 0))
    return arm.rotate((0, 0, 0), (0, 0, 1), ang).translate((x0, y0, z))


def _vblock(w, d, h, cx, cy, z0, axis="x"):
    import cadquery as cq
    blk = cq.Workplane("XY").box(w, d, h).translate((0, 0, h / 2))
    depth = min(w, d) * 0.35
    span = (d if axis == "x" else w)
    pts = [(-span, h), (0, h - depth), (span, h)]
    try:
        if axis == "x":
            tool = cq.Workplane("YZ").polyline(pts).close().extrude(w * 2).translate((-w, 0, 0))
        else:
            tool = cq.Workplane("XZ").polyline(pts).close().extrude(d * 2).translate((0, -d, 0))
        blk = blk.cut(tool)
    except Exception:
        pass
    return blk.translate((cx, cy, z0))


def _cradle_post(dia, axis_z, cx, cy, z0, axis="x"):
    """A machined post with a U slot on top that a tube rests in. axis_z = tube centre height (absolute)."""
    import cadquery as cq
    dia = max(float(dia), 4.0)
    thick = 16.0                              # along the tube
    width = max(16.0, round(dia + 4.5))       # across the tube: about 2-3 mm of wall each side of the slot, as Denplex makes them
    top = axis_z + dia * 0.15                 # the U walls rise just above the tube centre
    h = max(top - z0, dia * 0.6 + 8)
    post = cq.Workplane("XY").box(thick, width, h).translate((0, 0, h / 2))
    zc = axis_z - z0                          # tube centre in the post's frame
    slot = (cq.Workplane("YZ").circle(dia / 2 + 0.5).extrude(thick * 2).translate((-thick, 0, zc))
            .union(cq.Workplane("XY").box(thick * 2, dia + 1.0, h).translate((0, 0, zc + h / 2))))
    post = post.cut(slot)
    if axis == "y":
        post = post.rotate((0, 0, 0), (0, 0, 1), 90)
    return post.translate((cx, cy, z0))


def _comb_bar(length, dia, underside_z, cx, cy, z0, axis="x", slots=None, width=None, thick=None,
              end_plates=False, slot_pts=None):
    """A bar across the top on a pillar at each end; open slots from below keep the tubes in line.
    With end_plates the bar spans the whole plate and rests on a 12 mm end plate at each end, and
    slot_pts (absolute points with a direction) are drilled along each tube end's own axis.
    Returns (bar, [pillar, pillar])."""
    import cadquery as cq
    dia = max(float(dia), 4.0)
    L = max(float(length), dia * 3)
    bw, bh = float(width or max(25.0, dia + 12.0)), float(thick or 20.0)
    if end_plates:
        ph = max(underside_z - z0, 10.0)
        bar = cq.Workplane("XY").box(L, bw, bh).translate((cx, cy, z0 + ph + bh / 2))
        plates = [cq.Workplane("XY").box(12, bw, ph).translate((cx + sx * (L / 2 - 6), cy, z0 + ph / 2)) for sx in (-1, 1)]
        for sp in slot_pts or []:
            try:
                d = _unit(sp.get("dir") or (0, 0, 1))
                r = float(sp.get("dia") or dia) / 2
                pt = (float(sp["x"]), float(sp["y"]), float(sp["z"]))
                ln = bh * 6
                start = tuple(pt[i] - d[i] * ln / 2 for i in range(3))
                hole = cq.Workplane(cq.Plane(origin=start, xDir=_perp_dir(d), normal=d)).circle(r).extrude(ln)
                bar = bar.cut(hole)
                if sp.get("open"):
                    # An open slot to the bar's edge, so the tube slides in from the side.
                    o = tuple(sp["open"])
                    o = _unit(tuple(o[i] - _dot(o, d) * d[i] for i in range(3)))
                    gap = (cq.Workplane(cq.Plane(origin=start, xDir=o, normal=d))
                           .center(bw, 0).rect(2 * bw, 2 * r).extrude(ln))
                    bar = bar.cut(gap)
            except Exception:
                continue
        return bar, plates
    bar = cq.Workplane("XY").box(L, bw, bh).translate((0, 0, bh / 2))
    for off in (slots or []):
        try:
            o = float(off)
        except (TypeError, ValueError):
            continue
        if abs(o) > L / 2 - dia / 2:
            continue
        bar = bar.cut(cq.Workplane("XY").box(dia + 1.0, bw * 2, dia * 0.7).translate((o, 0, dia * 0.35 - 0.01)))
    ph = max(underside_z - z0, 10.0)
    pillars = [cq.Workplane("XY").box(30, 30, ph).translate((sx * (L / 2 + 15), 0, ph / 2)) for sx in (-1, 1)]
    bar = bar.translate((0, 0, ph))
    if axis == "y":
        bar = bar.rotate((0, 0, 0), (0, 0, 1), 90)
        pillars = [p.rotate((0, 0, 0), (0, 0, 1), 90) for p in pillars]
    return bar.translate((cx, cy, z0)), [p.translate((cx, cy, z0)) for p in pillars]


def _perp_dir(d):
    t = (1.0, 0.0, 0.0) if abs(d[0]) < 0.9 else (0.0, 1.0, 0.0)
    return _unit(_cross(d, t))


def _clamp_body_xy(px, py, part_bx, part_by, body_dia, side=None):
    """Where a clamp body stands: just outside the part, on the nearest side (or the side asked)."""
    clear = body_dia / 2 + 12.0
    d = {"-x": px, "+x": part_bx - px, "-y": py, "+y": part_by - py}
    s = side if side in d else min(d, key=d.get)
    if s == "-x":
        return -clear, py, s
    if s == "+x":
        return part_bx + clear, py, s
    if s == "-y":
        return px, -clear, s
    return px, part_by + clear, s


def build_station(spec: Dict[str, Any], part_shape, ox: float, oy: float):
    """One station's elements as (name, workplane, colour) in fixture coordinates.

    spec["elements"] coordinates are in the PART frame. ox, oy shift them onto the plate; Z is
    measured from the plate's top face, with the part's underside at pad_height_mm.
    """
    import cadquery as cq
    t = float(spec.get("plate", {}).get("thickness_mm") or 25.0)
    pad_h = float(spec.get("pad_height_mm") or 15.0)
    pb = spec.get("part_bbox") or [100, 100, 50]
    bx, by, bz = float(pb[0]), float(pb[1]), float(pb[2])
    z_part = t + pad_h
    out: List[Tuple[str, Any, Tuple[float, float, float]]] = []

    for e in spec.get("elements") or []:
        k = (e.get("type") or "").lower()
        eid = str(e.get("id") or k)
        x = float(e.get("x") or 0) + ox
        y = float(e.get("y") or 0) + oy
        try:
            if k == "rest_pad":
                d = float(e.get("dia_mm") or 20)
                out.append((eid, _cyl(d, pad_h, x, y, t), LOCATOR_COLOR))
            elif k == "work_support":
                d = float(e.get("dia_mm") or 25)
                out.append((eid, _cyl(d, pad_h, x, y, t), SUPPORT_COLOR))
            elif k in ("round_pin", "diamond_pin"):
                d = float(e.get("dia_mm") or 12)
                engage = float(e.get("engage_mm") or min(10.0, max(4.0, d * 0.6)))
                h = pad_h + engage
                base = _cyl(d + 10, pad_h * 0.6, x, y, t)          # pin bush / shoulder below the part
                if k == "round_pin":
                    pin = _cyl(d, h, x, y, t)
                else:
                    pin = _diamond_pin(d, h, x, y, t, float(e.get("relief_deg") or 0))
                out.append((eid, pin.union(base), LOCATOR_COLOR))
            elif k == "side_stop":
                # Contact face on the part at (x, y). 'face' says which part face it bears on.
                face = (e.get("face") or "-y").lower()
                w = float(e.get("length_mm") or 30)
                thk = 16.0
                h = pad_h + min(25.0, bz * 0.6)
                # (x, y) is the contact point on the part's face, so the stop sits just outside it.
                if face == "-y":
                    blk = _box(w, thk, h, x, y - thk / 2, t)
                elif face == "+y":
                    blk = _box(w, thk, h, x, y + thk / 2, t)
                elif face == "-x":
                    blk = _box(thk, w, h, x - thk / 2, y, t)
                else:
                    blk = _box(thk, w, h, x + thk / 2, y, t)
                out.append((eid, blk, LOCATOR_COLOR))
            elif k == "v_block":
                w = float(e.get("length_mm") or 30)
                d = float(e.get("width_mm") or 40)
                h = float(e.get("height_mm") or pad_h + bz / 2)
                out.append((eid, _vblock(w, d, h, x, y, t, (e.get("axis") or "x").lower()), LOCATOR_COLOR))
            elif k == "cradle_post":
                d = float(e.get("dia_mm") or 16)
                zc = z_part + float(e.get("z") if e.get("z") is not None else d / 2)
                out.append((eid, _cradle_post(d, zc, x, y, t, (e.get("axis") or "x").lower()), LOCATOR_COLOR))
            elif k == "comb_bar":
                d = float(e.get("dia_mm") or 16)
                zu = z_part + float(e.get("z") if e.get("z") is not None else bz)
                sp_abs = [dict(sp, x=float(sp["x"]) + ox, y=float(sp["y"]) + oy, z=float(sp["z"]) + z_part)
                          for sp in (e.get("slot_pts") or [])]
                bar, pillars = _comb_bar(float(e.get("length_mm") or bx), d, zu, x, y, t,
                                         (e.get("axis") or "x").lower(), e.get("slots") or [],
                                         e.get("width_mm"), e.get("thick_mm"), bool(e.get("end_plates")), sp_abs)
                out.append((eid, bar, LOCATOR_COLOR))
                for i, pl in enumerate(pillars):
                    out.append((f"{eid}_pillar{i + 1}", pl, PLATE_COLOR))
            elif k in LASER_TYPES:
                g = fl.finger_geometry(e, ox, oy, t, z_part)
                for sub, wp in fl.finger_solids(g, t):
                    out.append((f"{eid}{sub}", wp, LOCATOR_COLOR))
            elif k in MANUAL_CLAMPS:
                for sub, wp, col in build_manual_clamp(e, ox, oy, t, z_part, (bx, by, bz)):
                    out.append((f"{eid}_{sub}", wp, col))
            elif k == "swing_clamp":
                bore = float(e.get("bore_mm") or 32)
                body_d = bore + 22 if k == "swing_clamp" else 26.0
                zc = float(e.get("z") if e.get("z") is not None else bz) + z_part
                px, py = float(e.get("x") or 0), float(e.get("y") or 0)
                bx0, by0, _s = _clamp_body_xy(px, py, bx, by, body_d, (e.get("side") or "").lower() or None)
                bxf, byf = bx0 + ox, by0 + oy
                if k == "toggle_clamp":
                    base = _box(40, 30, max(zc - t - 10, 10), bxf, byf, t)
                else:
                    base = _cyl(body_d, max(zc - t + 6, 10), bxf, byf, t)
                arm = _arm(bxf, byf, x, y, zc + 12)
                tip = _cyl(14, 8, x, y, zc + 2)
                out.append((eid, base.union(arm).union(tip), CLAMP_COLOR))
            elif k == "push_cylinder":
                bore = float(e.get("bore_mm") or 25)
                face = (e.get("face") or "+x").lower()
                zc = float(e.get("z") if e.get("z") is not None else bz / 2) + z_part
                L = 60.0 + bore
                dia = bore + 16
                if face in ("+x", "-x"):
                    sgn = 1 if face == "+x" else -1
                    x0 = (ox + bx + 8) if sgn > 0 else (ox - 8 - L)
                    body = cq.Workplane("YZ").circle(dia / 2).extrude(L).translate((x0, y, zc))
                    stand = _box(L, dia, zc - t, x0 + L / 2, y, t)
                else:
                    sgn = 1 if face == "+y" else -1
                    y0 = (oy + by + 8) if sgn > 0 else (oy - 8 - L)
                    body = cq.Workplane("XZ").circle(dia / 2).extrude(-L).translate((x, y0, zc))
                    stand = _box(dia, L, zc - t, x, y0 + L / 2, t)
                out.append((eid, body.union(stand), CLAMP_COLOR))
        except Exception:
            continue

    if part_shape is not None:
        try:
            moved = part_shape.translate(cq.Vector(ox, oy, z_part))
            out.append(("part", cq.Workplane("XY").add(moved), PART_COLOR))
        except Exception:
            pass
    else:
        out.append(("part", _box(bx, by, bz, ox + bx / 2, oy + by / 2, z_part), PART_COLOR))
    return out


def element_footprint(spec: Dict[str, Any]) -> Tuple[float, float, float, float]:
    """XY extent (part frame) the elements and clamp bodies need, so the plate can be sized."""
    pb = spec.get("part_bbox") or [100, 100, 50]
    bx, by = float(pb[0]), float(pb[1])
    xs = [0.0, bx]
    ys = [0.0, by]
    for e in spec.get("elements") or []:
        k = (e.get("type") or "").lower()
        x, y = float(e.get("x") or 0), float(e.get("y") or 0)
        xs.append(x); ys.append(y)
        if k in MANUAL_CLAMPS:
            for px_, py_ in footprint_points(e, bx, by):
                xs.append(px_); ys.append(py_)
        elif k == "swing_clamp":
            bore = float(e.get("bore_mm") or 32)
            body_d = bore + 22 if k == "swing_clamp" else 40.0
            cx, cy, _ = _clamp_body_xy(x, y, bx, by, body_d, (e.get("side") or "").lower() or None)
            xs += [cx - body_d / 2, cx + body_d / 2]; ys += [cy - body_d / 2, cy + body_d / 2]
        elif k == "push_cylinder":
            bore = float(e.get("bore_mm") or 25)
            L = 60.0 + bore + 8
            face = (e.get("face") or "+x").lower()
            if face == "+x": xs.append(bx + L)
            elif face == "-x": xs.append(-L)
            elif face == "+y": ys.append(by + L)
            else: ys.append(-L)
        elif k == "cradle_post":
            half = max(16.0, round(float(e.get("dia_mm") or 16) + 4.5)) / 2
            if (e.get("axis") or "x").lower() == "x":
                ys += [y - half, y + half]; xs += [x - 10, x + 10]
            else:
                xs += [x - half, x + half]; ys += [y - 10, y + 10]
        elif k == "comb_bar":
            half = float(e.get("length_mm") or bx) / 2 + (0 if e.get("end_plates") else 30)
            hw = float(e.get("width_mm") or 30) / 2
            if (e.get("axis") or "x").lower() == "x":
                xs += [x - half, x + half]; ys += [y - hw, y + hw]
            else:
                ys += [y - half, y + half]; xs += [x - 15, x + 15]
        elif k in LASER_TYPES:
            try:
                g = fl.finger_geometry(e, 0.0, 0.0, 0.0, 0.0)
                for px_, py_ in fl.footprint(g):
                    xs.append(px_); ys.append(py_)
            except Exception:
                pass
        elif k == "side_stop":
            face = (e.get("face") or "-y").lower()
            if face == "-y": ys.append(-16)
            elif face == "+y": ys.append(by + 16)
            elif face == "-x": xs.append(-16)
            else: xs.append(bx + 16)
    return min(xs), min(ys), max(xs), max(ys)


def _free_rects(L, W, keep_pts, edge, web, step=5.0, min_w=30.0, min_h=24.0, max_n=6):
    """Largest empty rectangles on the plate, clear of every kept point by web, one after another."""
    nx, ny = int(L // step), int(W // step)
    free = [[True] * nx for _ in range(ny)]
    for j in range(ny):
        for i in range(nx):
            cx, cy = (i + 0.5) * step, (j + 0.5) * step
            if cx < edge or cx > L - edge or cy < edge or cy > W - edge:
                free[j][i] = False
                continue
            for px, py, r in keep_pts:
                if math.hypot(cx - px, cy - py) < r + web / 2:
                    free[j][i] = False
                    break
    out = []
    for _ in range(max_n):
        best = None
        h = [0] * nx
        for j in range(ny):
            for i in range(nx):
                h[i] = h[i] + 1 if free[j][i] else 0
            stack = []
            for i in range(nx + 1):
                cur = h[i] if i < nx else 0
                start = i
                while stack and stack[-1][1] >= cur:
                    s0, hh = stack.pop()
                    w_mm, h_mm = (i - s0) * step, hh * step
                    if w_mm >= min_w and h_mm >= min_h and (best is None or w_mm * h_mm > best[0]):
                        best = (w_mm * h_mm, s0, j - hh + 1, i - s0, hh)
                    start = s0
                stack.append((start, cur))
        if not best:
            break
        _a, i0, j0, wi, hj = best
        out.append((i0 * step, j0 * step, wi * step, hj * step))
        pad = int(math.ceil(web / step))
        for j in range(max(0, j0 - pad), min(ny, j0 + hj + pad)):
            for i in range(max(0, i0 - pad), min(nx, i0 + wi + pad)):
                free[j][i] = False
    return out


def _lightening_cutouts(plate, plate_l, plate_w, t, keep_pts, web=16.0, edge=15.0, max_n=6,
                        min_w=30.0, min_h=24.0, fillet=10.0):
    """Through-pockets in the base plate where nothing stands on it: lighter, and heat escapes in brazing."""
    import cadquery as cq
    edge = max(edge, min(30.0 if fillet >= 10 else edge, 0.15 * min(plate_l, plate_w)))
    for x0, y0, w, h in _free_rects(plate_l, plate_w, keep_pts, edge, web, max_n=max_n, min_w=min_w, min_h=min_h):
        try:
            cut = (cq.Workplane("XY").rect(w, h).extrude(t + 2).edges("|Z").fillet(min(fillet, w / 4, h / 4))
                   .translate((x0 + w / 2, y0 + h / 2, -1)))
            plate = plate.cut(cut)
        except Exception:
            continue
    return plate


def _web_lines(vals: List[float], tol: float = 22.0) -> List[float]:
    vals = sorted(vals)
    out: List[List[float]] = []
    for v in vals:
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(g) / len(g) for g in out]


def _web_cutouts(plate, plate_l, plate_w, t, keep_pts, web=12.0, edge=12.0, ring=3.0, min_cell=14.0):
    """A laser-cut web frame: a rib runs the full length and width of the plate through everything that
    stands on it, so every finger and hole is tied to the frame, and each window between ribs is cut
    out except a ring round each foot. Laser cutting makes any window shape cost the same."""
    import cadquery as cq
    xs = _web_lines([p[0] for p in keep_pts])
    ys = _web_lines([p[1] for p in keep_pts])
    bx = [edge] + [x for x in xs if edge + min_cell < x < plate_l - edge - min_cell] + [plate_l - edge]
    by = [edge] + [y for y in ys if edge + min_cell < y < plate_w - edge - min_cell] + [plate_w - edge]
    for i in range(len(bx) - 1):
        for j in range(len(by) - 1):
            x0 = bx[i] + (web / 2 if i > 0 else 0)
            x1 = bx[i + 1] - (web / 2 if i + 1 < len(bx) - 1 else 0)
            y0 = by[j] + (web / 2 if j > 0 else 0)
            y1 = by[j + 1] - (web / 2 if j + 1 < len(by) - 1 else 0)
            if x1 - x0 < min_cell or y1 - y0 < min_cell:
                continue
            try:
                win = cq.Workplane("XY").rect(x1 - x0, y1 - y0).extrude(t + 2).translate(((x0 + x1) / 2, (y0 + y1) / 2, -1))
                try:
                    win = win.edges("|Z").fillet(min(4.0, (x1 - x0) / 4, (y1 - y0) / 4))
                except Exception:
                    pass
                for px, py, r in keep_pts:
                    rr = r + ring
                    if x0 - rr < px < x1 + rr and y0 - rr < py < y1 + rr:
                        win = win.cut(cq.Workplane("XY").circle(rr).extrude(t + 4).translate((px, py, -2)))
                if not win.vals() or win.val().Volume() < min_cell * min_cell * t * 0.5:
                    continue
                plate = plate.cut(win)
            except Exception:
                continue
    return plate


def build_fixture(spec: Dict[str, Any], part_shape=None) -> Dict[str, Any]:
    """Build the whole fixture. Returns plate size, part offset per station, files and the solid."""
    import cadquery as cq
    margin = float(spec.get("plate", {}).get("margin_mm") or 20.0)
    t = float(spec.get("plate", {}).get("thickness_mm") or 25.0)
    stations = max(1, min(int(spec.get("stations") or 1), 4))
    x0, y0, x1, y1 = element_footprint(spec)
    ext = (spec.get("plate") or {}).get("extent")
    if ext and len(ext) == 4 and stations == 1:
        # The plate's edges were set by the design (a tube fixture sized to the part).
        x0, y0, x1, y1 = (float(v) for v in ext)
        margin = 0.0
    w_one = (x1 - x0)
    gap = 30.0
    plate_l = margin * 2 + w_one * stations + gap * (stations - 1)
    plate_w = margin * 2 + (y1 - y0)
    if not (ext and stations == 1):
        plate_l = math.ceil(plate_l / 10.0) * 10.0
        plate_w = math.ceil(plate_w / 10.0) * 10.0

    asm = cq.Assembly(name="fixture")
    plate = cq.Workplane("XY").box(plate_l, plate_w, t).translate((plate_l / 2, plate_w / 2, t / 2))
    offsets = []
    station_parts = []
    keep_pts: List[Tuple[float, float, float]] = []      # (x, y, radius) the plate must stay solid around
    laser_geoms: List[Dict[str, Any]] = []
    pad_h0 = float(spec.get("pad_height_mm") or 15.0)
    for s in range(stations):
        ox = margin - x0 + s * (w_one + gap)
        oy = margin - y0
        offsets.append([_r(ox), _r(oy), _r(t + float(spec.get("pad_height_mm") or 15.0))])
        station_parts.append(build_station(spec, part_shape, ox, oy))
        for e in spec.get("elements") or []:
            k = (e.get("type") or "").lower()
            ex, ey = float(e.get("x") or 0) + ox, float(e.get("y") or 0) + oy
            if k in LASER_TYPES:
                try:
                    g = fl.finger_geometry(e, ox, oy, t, t + pad_h0)
                    keep_pts += fl.keep_points(g)
                    laser_geoms.append(g)
                except Exception:
                    pass
                continue
            r = 30.0
            if k == "cradle_post":
                r = max(16.0, float(e.get("dia_mm") or 16) + 4.5) / 2 + 6
            if not (k == "comb_bar" and e.get("end_plates")):     # a bar on end plates stands clear of the plate
                keep_pts.append((ex, ey, r))
            if k == "comb_bar":
                half = float(e.get("length_mm") or 0) / 2 + (-6 if e.get("end_plates") else 15)
                if (e.get("axis") or "x").lower() == "x":
                    keep_pts += [(ex - half, ey, 35.0), (ex + half, ey, 35.0)]
                else:
                    keep_pts += [(ex, ey - half, 35.0), (ex, ey + half, 35.0)]
    pl = spec.get("plate") or {}
    tag_xy = (margin + 60, min(margin, 25.0) / 2 + 15)
    if pl.get("tag_plate"):
        keep_pts += [(tag_xy[0] + dx, tag_xy[1], 22.0) for dx in (-45.0, 0.0, 45.0)]
    checks = []
    for h in pl.get("check_holes") or []:
        for s_ in range(stations):
            hx = float(h["x"]) + offsets[s_][0]
            hy = float(h["y"]) + offsets[s_][1]
            checks.append((hx, hy, float(h.get("dia") or 6)))
            keep_pts.append((hx, hy, float(h.get("dia") or 6) / 2 + 9))
    if pl.get("lightening_cutouts"):
        if pl.get("laser"):
            # Laser-cut: a web frame, like Denplex's Hitachi base plates, most of the plate cut away.
            plate = _web_cutouts(plate, plate_l, plate_w, t, keep_pts)
        else:
            plate = _lightening_cutouts(plate, plate_l, plate_w, t, keep_pts)
    for g in laser_geoms:
        for (sx, sy), sl, sw, ang in fl.base_slots(g):
            try:
                plate = plate.cut(cq.Workplane("XY").rect(sl, sw).extrude(t + 2)
                                  .rotate((0, 0, 0), (0, 0, 1), ang).translate((sx, sy, -1)))
            except Exception:
                continue
    for hx, hy, hd in checks:
        try:
            plate = plate.cut(cq.Workplane("XY").circle(hd / 2).extrude(t + 2).translate((hx, hy, -1)))
        except Exception:
            continue
    asm.add(plate, name="sub_plate", color=cq.Color(*PLATE_COLOR))
    solids = [plate]
    if pl.get("tag_plate"):
        tag = cq.Workplane("XY").box(120, 30, 3).translate((tag_xy[0], tag_xy[1], t + 1.5))
        asm.add(tag, name="tag_plate", color=cq.Color(0.85, 0.85, 0.82))
        solids.append(tag)
    for s, parts in enumerate(station_parts):
        for name, wp, col in parts:
            nm = f"s{s + 1}_{name}"
            asm.add(wp, name=nm, color=cq.Color(*col))
            solids.append(wp)

    combined = cq.Workplane("XY")
    for wp in solids:
        for v in wp.vals():
            combined = combined.add(v)
    compound = cq.Compound.makeCompound([v for v in combined.vals() if hasattr(v, "wrapped")])

    tmp = tempfile.mkdtemp()
    step_p = os.path.join(tmp, "fixture.step")
    glb_p = os.path.join(tmp, "fixture.glb")
    files: Dict[str, bytes] = {}
    try:
        asm.save(step_p, "STEP")
        files["step"] = open(step_p, "rb").read()
    except Exception:
        try:
            cq.exporters.export(cq.Workplane("XY").add(compound), step_p)
            files["step"] = open(step_p, "rb").read()
        except Exception:
            pass
    try:
        asm.save(glb_p, "GLTF")
        files["glb"] = open(glb_p, "rb").read()
    except Exception:
        pass

    # Made-in-house parts on their own, one STEP each, zipped for the toolroom's drawings.
    made_names: List[str] = []
    try:
        solids_made = made_part_solids(spec.get("elements") or [])
        pad_h = float(spec.get("pad_height_mm") or 15.0)
        bz = float((spec.get("part_bbox") or [0, 0, 50])[2])
        for e in spec.get("elements") or []:
            k = (e.get("type") or "").lower()
            d = float(e.get("dia_mm") or 16)
            try:
                if k == "cradle_post":
                    zc = pad_h + float(e.get("z") if e.get("z") is not None else d / 2)
                    solids_made.setdefault(f"cradle_post_D{d:.0f}_h{zc:.0f}", _cradle_post(d, zc, 0, 0, 0))
                elif k == "comb_bar":
                    zu = pad_h + float(e.get("z") if e.get("z") is not None else bz)
                    L = float(e.get("length_mm") or 100)
                    ex, ey = float(e.get("x") or 0), float(e.get("y") or 0)
                    sp_rel = [dict(sp, x=float(sp["x"]) - ex, y=float(sp["y"]) - ey, z=float(sp["z"]) + pad_h)
                              for sp in (e.get("slot_pts") or [])]
                    bar, pillars = _comb_bar(L, d, zu, 0, 0, 0, "x", e.get("slots") or [], e.get("width_mm"),
                                             e.get("thick_mm"), bool(e.get("end_plates")), sp_rel)
                    solids_made.setdefault(f"comb_bar_{L:.0f}_{len(e.get('slots') or [])}slots",
                                           bar.translate((0, 0, -zu)))
                    if e.get("end_plates"):
                        solids_made.setdefault(f"end_plate_12x{float(e.get('width_mm') or 30):.0f}_h{zu:.0f}",
                                               pillars[0].translate((L / 2 - 6, 0, 0)))
                    else:
                        solids_made.setdefault(f"pillar_30x30_h{zu:.0f}", pillars[0].translate((L / 2 + 15, 0, 0)))
            except Exception:
                continue
        if solids_made:
            import io
            import zipfile
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for nm, wp in solids_made.items():
                    pth = os.path.join(tmp, nm + ".step")
                    cq.exporters.export(wp, pth)
                    z.write(pth, nm + ".step")
                    made_names.append(nm)
            files["made_zip"] = buf.getvalue()
    except Exception:
        pass

    laser_parts: List[Dict[str, Any]] = []
    if pl.get("laser"):
        try:
            laser_parts = _laser_dxfs(plate, plate_l, plate_w, t, laser_geoms, stations, tmp, files)
        except Exception:
            laser_parts = []

    bb = compound.BoundingBox()
    mass_kg = None
    try:
        # Plate dominates the mass; steel 7.85 g/cc unless the plate is aluminium.
        dens = 2.7 if "al" in str(spec.get("plate", {}).get("material") or "").lower()[:3] else 7.85
        vol = plate.val().Volume() if pl.get("lightening_cutouts") else plate_l * plate_w * t
        mass_kg = round(vol / 1000.0 * dens / 1000.0 * 1.15, 1)
        if laser_parts:
            mass_kg = round(sum(p["mass_kg"] * p["qty"] for p in laser_parts) + (0.08 if pl.get("tag_plate") else 0), 1)
    except Exception:
        pass
    return {
        "plate": {"length_mm": plate_l, "width_mm": plate_w, "thickness_mm": t},
        "part_offsets": offsets,
        "overall_mm": {"x": _r(bb.xlen), "y": _r(bb.ylen), "z": _r(bb.zlen)},
        "fixture_mass_kg": mass_kg,
        "made_parts": made_names,
        "laser_parts": laser_parts,
        "files": files,
        "compound": cq.Workplane("XY").add(compound),
    }


def _laser_dxfs(plate, plate_l, plate_w, t, geoms, stations, tmp, files) -> List[Dict[str, Any]]:
    """One DXF per different laser-cut part (base plate and each finger), zipped, with the cut length
    and weight of each so the ERP can cost it by laser time and steel."""
    import io
    import zipfile
    parts: Dict[str, Dict[str, Any]] = {}

    def add(name, flat, size, qty):
        if name in parts:
            parts[name]["qty"] += qty
            return
        try:
            vol = sum(v.Volume() for v in flat.vals())
        except Exception:
            vol = 0.0
        parts[name] = {"name": name, "file": name + ".dxf", "qty": qty, "thickness_mm": t if name == "base_plate" else None,
                       "size": size, "mass_kg": round(vol * fl.MS_DENSITY, 2), "cut_m": fl.cut_length_m(flat),
                       "_flat": flat}

    add("base_plate", plate.translate((0, 0, -t / 2)), f"{plate_l:.0f} x {plate_w:.0f}", 1)
    seen: Dict[Tuple, str] = {}
    for g in geoms:
        for kind, flat in fl.finger_flat(g, t):
            if kind == "tab":
                key = ("tab", round(g["L"]), round(g["W"]), tuple((round(a), round(b), round(r, 1)) for a, b, r, _d in g["tab_slots"]))
                size = f"{g['L']:.0f} x {g['W']:.0f}"
            else:
                sl = g.get("slots") if kind == "finger" else []
                key = (kind, round(g["W"]), round(g["H"]), tuple((round(a), round(b), round(r, 1)) for a, b, r, _d in sl))
                size = f"{g['W']:.0f} x {g['H'] + t:.0f}"
            if key not in seen:
                seen[key] = f"{kind}_{len(seen) + 1:02d}_{size.replace(' ', '')}"
            add(seen[key], flat, size, 1)
            parts[seen[key]]["thickness_mm"] = g["T"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in parts.values():
            pth = os.path.join(tmp, p["file"])
            if fl.export_dxf(p["_flat"], pth):
                z.write(pth, p["file"])
    files["dxf_zip"] = buf.getvalue()
    out = []
    for p in parts.values():
        p.pop("_flat", None)
        out.append(p)
    return out
