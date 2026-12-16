"""
Drawing-to-CAD part builder.

Turns a "part spec" (a plain JSON description of a machined part: one base body plus a list of
machining features) into a real CadQuery / OpenCASCADE solid, and exports it as STEP + STL.

The spec is written by the ERP's AI drawing reader and then reviewed and corrected by a person
before it is built, so this module is deliberately literal: every number it uses is a number on
the review screen, nothing is guessed here. Each feature is built on its own and reported back as
ok / skipped / failed, so one bad feature never throws away the rest of the part.

Coordinate system (the same one the AI prompt and the review screen describe):
  Prismatic and plate parts: origin at the bottom-left-front corner of the stock.
    X = length (left -> right in the front view), Y = width (front -> back, i.e. up in the top
    view), Z = height (bottom -> top in the front view). Stock spans 0..L, 0..W, 0..H.
  Turned parts: the axis is Z. z = 0 is the left end face in the drawing ("axial_start").
  All feature positions (x, y, z) are GLOBAL coordinates, in mm.

Faces and the direction a cutter goes in from them:
  top (z = H, goes -Z)    bottom (z = 0, goes +Z)
  front (y = 0, goes +Y)  back (y = W, goes -Y)
  left (x = 0, goes +X)   right (x = L, goes -X)
  axial_start (z = 0, goes +Z)   axial_end (z = total length, goes -Z)   (turned parts)
"""
import math
import os
import tempfile
import base64
from typing import Any, Dict, List, Optional, Tuple

import cadquery as cq

EPS = 0.02   # small overshoot so cutters fully clear the face they start from

# ISO metric coarse tap-drill sizes (mm). Used only when a tapped hole is given a thread but no
# drill diameter: a CAD model conventionally shows the tap-drill bore with a cosmetic thread.
TAP_DRILL = {
    "M2": 1.6, "M2.5": 2.05, "M3": 2.5, "M4": 3.3, "M5": 4.2, "M6": 5.0, "M8": 6.8, "M10": 8.5,
    "M12": 10.2, "M14": 12.0, "M16": 14.0, "M18": 15.5, "M20": 17.5, "M22": 19.5, "M24": 21.0,
    "M27": 24.0, "M30": 26.5, "M33": 29.5, "M36": 32.0,
}

# Rough densities (g/cm3) for a mass estimate, matched on the material text.
DENSITY = [
    (("alum", "al6061", "al 6061", "6061", "6082", "7075", "2024", "hindalium"), 2.70),
    (("brass",), 8.50), (("bronze", "pb", "phosphor"), 8.80), (("copper", "cu-etp"), 8.94),
    (("titan", "ti6al4v", "ti-6al"), 4.43), (("nylon", "pa6", "pa66"), 1.14), (("delrin", "pom", "acetal"), 1.41),
    (("peek",), 1.30), (("ptfe", "teflon"), 2.20), (("ss", "stainless", "sus", "304", "316"), 8.00),
    (("cast iron", "ci ", "fg260", "grey iron", "sg iron"), 7.20),
]


def _num(v, default=None):
    try:
        if v is None or v == "":
            return default
        f = float(v)
        if math.isnan(f):
            return default
        return f
    except Exception:
        return default


def density_for(material: str) -> float:
    m = (material or "").lower()
    for keys, rho in DENSITY:
        if any(k in m for k in keys):
            return rho
    return 7.85   # mild / alloy / tool steel default


# ----------------------------------------------------------------------------------------------
# Base body
# ----------------------------------------------------------------------------------------------

def _turned_sections(base: Dict[str, Any]) -> List[Tuple[float, float, float, float]]:
    """[(z0, z1, r_start, r_end), ...] from the base's sections list."""
    out = []
    z = 0.0
    for s in base.get("sections") or []:
        ln = _num(s.get("length"), 0) or 0
        ds = _num(s.get("diameter_start"))
        de = _num(s.get("diameter_end"), ds)
        if ln <= 0 or ds is None or ds < 0:
            continue
        if de is None or de < 0:
            de = ds
        if ds <= 0 and de <= 0:
            continue   # a section with no size at either end; a pointed or domed end (one end at 0) is kept
        out.append((z, z + ln, ds / 2.0, de / 2.0))
        z += ln
    return out


def _turned_arcs(base: Dict[str, Any]) -> List[Any]:
    """Per kept section (same order as _turned_sections): (radius, bulge) or None."""
    out = []
    for s in base.get("sections") or []:
        ln = _num(s.get("length"), 0) or 0
        ds = _num(s.get("diameter_start"))
        de = _num(s.get("diameter_end"), ds)
        if ln <= 0 or ds is None or ds < 0:
            continue
        if de is None or de < 0:
            de = ds
        if ds <= 0 and de <= 0:
            continue
        r = _num(s.get("arc_radius"))
        out.append((r, (s.get("arc_bulge") or "out").lower()) if r and r > 0 else None)
    return out


def _arc_mid(a, b, arc, total):
    """Middle point of the arc of the given radius from a to b, (radius, z) coordinates. 'out' puts the
    centre on the inside of the part, so the arc bulges outward (a domed end, a convex radius)."""
    if not arc:
        return None
    r, bulge = arc
    dx, dy = b[0] - a[0], b[1] - a[1]
    c = math.hypot(dx, dy)
    if c <= 1e-9 or r < c / 2 - 1e-9:
        return None
    h = math.sqrt(max(r * r - (c / 2) ** 2, 0.0))
    mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    nx, ny = -dy / c, dx / c
    q = (0.0, total / 2.0)
    side_q = dx * (q[1] - a[1]) - dy * (q[0] - a[0])
    cands = [(mx + nx * h, my + ny * h), (mx - nx * h, my - ny * h)]
    want_same = bulge != "in"
    for cx, cy in cands:
        side_c = dx * (cy - a[1]) - dy * (cx - a[0])
        if (side_c * side_q >= 0) == want_same:
            ux, uy = mx - cx, my - cy
            u = math.hypot(ux, uy)
            if u <= 1e-12:           # half circle: go perpendicular to the chord, away from the centre side
                ux, uy = (-nx, -ny) if (nx * (q[0] - mx) + ny * (q[1] - my)) > 0 else (nx, ny)
                if not want_same:
                    ux, uy = -ux, -uy
                u = 1.0
            return (cx + r * ux / u, cy + r * uy / u)
    return None


def radius_at(sections, z: float) -> float:
    for z0, z1, r0, r1 in sections:
        if z0 - 1e-6 <= z <= z1 + 1e-6:
            t = 0 if z1 == z0 else (z - z0) / (z1 - z0)
            return r0 + (r1 - r0) * t
    return max((max(r0, r1) for _, _, r0, r1 in sections), default=0)


def build_base(spec: Dict[str, Any]):
    """Returns (workplane, frame) where frame holds L, W, H, kind and (turned) sections."""
    base = spec.get("base") or {}
    kind = (base.get("kind") or "prismatic").lower()

    if kind == "turned":
        secs = _turned_sections(base)
        if not secs:
            raise ValueError("Turned part needs at least one section with a length and a diameter.")
        total = secs[-1][1]
        arcs = _turned_arcs(base)
        # profile in (radius, z): each section is a line, or an arc when it carries arc_radius
        segs = []      # ("line", end) or ("arc", mid, end)
        cur = (0.0, 0.0)

        def go(p):
            nonlocal cur
            if abs(cur[0] - p[0]) > 1e-9 or abs(cur[1] - p[1]) > 1e-9:
                segs.append(("line", p))
                cur = p

        for i, (z0, z1, r0, r1) in enumerate(secs):
            go((r0, z0))
            mid = _arc_mid((r0, z0), (r1, z1), arcs[i], total) if i < len(arcs) else None
            if mid:
                segs.append(("arc", mid, (r1, z1)))
                cur = (r1, z1)
            else:
                go((r1, z1))
        go((0.0, total))
        # XZ workplane: local x = global X (radius), local y = global Z (axis)
        w = cq.Workplane("XZ").moveTo(0.0, 0.0)
        for sg in segs:
            w = w.lineTo(*sg[1]) if sg[0] == "line" else w.threePointArc(sg[1], sg[2])
        wp = w.close().revolve(360, (0, 0, 0), (0, 1, 0))
        rmax = max(max(r0, r1) for _, _, r0, r1 in secs)
        return wp, {"kind": "turned", "L": 2 * rmax, "W": 2 * rmax, "H": total, "total": total,
                    "sections": secs, "rmax": rmax}

    H = _num(base.get("height"))
    if not H or H <= 0:
        raise ValueError("Base height / thickness is missing.")

    if kind == "plate_profile":
        raw = base.get("profile_points") or []
        pts = []
        for p in raw:
            if isinstance(p, (list, tuple)) and len(p) >= 2:
                x, y = _num(p[0]), _num(p[1])
                if x is not None and y is not None:
                    pts.append((x, y))
        if len(pts) < 3:
            raise ValueError("Plate profile needs at least 3 outline points.")
        if pts[0] == pts[-1]:
            pts = pts[:-1]
        wp = cq.Workplane("XY").polyline(pts).close().extrude(H)
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return wp, {"kind": "plate_profile", "L": max(xs), "W": max(ys), "H": H,
                    "xmin": min(xs), "ymin": min(ys)}

    L = _num(base.get("length"))
    W = _num(base.get("width"))
    if not L or L <= 0 or not W or W <= 0:
        raise ValueError("Base length and width are needed for a prismatic part.")
    wp = cq.Workplane("XY").box(L, W, H, centered=False)
    return wp, {"kind": "prismatic", "L": L, "W": W, "H": H}


# ----------------------------------------------------------------------------------------------
# Face frames
# ----------------------------------------------------------------------------------------------

def face_frame(face: str, fr: Dict[str, Any], x: float, y: float, z: float):
    """(point_on_face, inward_dir, u_axis, v_axis) as Vectors, for a feature at global (x,y,z)."""
    L, W, H = fr["L"], fr["W"], fr["H"]
    V = cq.Vector
    f = (face or "top").lower()
    if f == "top":
        return V(x, y, H), V(0, 0, -1), V(1, 0, 0), V(0, 1, 0)
    if f == "bottom":
        return V(x, y, 0), V(0, 0, 1), V(1, 0, 0), V(0, 1, 0)
    if f == "front":
        return V(x, 0, z), V(0, 1, 0), V(1, 0, 0), V(0, 0, 1)
    if f == "back":
        return V(x, W, z), V(0, -1, 0), V(1, 0, 0), V(0, 0, 1)
    if f == "left":
        return V(0, y, z), V(1, 0, 0), V(0, 1, 0), V(0, 0, 1)
    if f == "right":
        return V(L, y, z), V(-1, 0, 0), V(0, 1, 0), V(0, 0, 1)
    if f == "axial_start":
        return V(x, y, 0), V(0, 0, 1), V(1, 0, 0), V(0, 1, 0)
    if f == "axial_end":
        return V(x, y, fr.get("total", H)), V(0, 0, -1), V(1, 0, 0), V(0, 1, 0)
    raise ValueError(f"Unknown face '{face}'.")


def _through_len(fr) -> float:
    return math.sqrt(fr["L"] ** 2 + fr["W"] ** 2 + fr["H"] ** 2) + 10


def pattern_points(feat: Dict[str, Any], p0, u, v) -> List:
    """Instance origins for a feature: single, linear/grid (count_u x count_v at pitch_u/pitch_v
    along the face's u/v axes) or circular (count_u holes on a PCD centred on p0)."""
    pcd = _num(feat.get("pcd"))
    cu = int(_num(feat.get("count_u"), 1) or 1)
    cv = int(_num(feat.get("count_v"), 1) or 1)
    cu = max(1, min(cu, 200))
    cv = max(1, min(cv, 200))
    if pcd and pcd > 0 and cu > 1:
        a0 = math.radians(_num(feat.get("start_angle_deg"), 0) or 0)
        r = pcd / 2.0
        return [p0 + u * (r * math.cos(a0 + 2 * math.pi * i / cu)) + v * (r * math.sin(a0 + 2 * math.pi * i / cu))
                for i in range(cu)]
    pu = _num(feat.get("pitch_u"), 0) or 0
    pv = _num(feat.get("pitch_v"), 0) or 0
    return [p0 + u * (i * pu) + v * (j * pv) for i in range(cu) for j in range(cv)]


# ----------------------------------------------------------------------------------------------
# Feature cutters
# ----------------------------------------------------------------------------------------------

def _cyl(pt, d, radius, length):
    """Solid cylinder starting EPS outside pt, running `length` along unit dir d."""
    start = pt - d * EPS
    return cq.Solid.makeCylinder(radius, length + EPS, start, d)


def hole_cutter(feat, fr, pt, d):
    thread = (feat.get("thread") or "").strip().upper().replace(" ", "")
    dia = _num(feat.get("diameter"))
    note = ""
    if (not dia or dia <= 0) and thread:
        key = thread.split("X")[0]
        dia = TAP_DRILL.get(key)
        if dia:
            note = f"tap drill {dia} mm used for {thread}"
    if not dia or dia <= 0:
        raise ValueError("hole has no diameter")
    through = bool(feat.get("through"))
    depth = _num(feat.get("depth"))
    if through or not depth or depth <= 0:
        if not through and (not depth or depth <= 0):
            note = (note + "; " if note else "") + "no depth given, made through"
        depth = _through_len(fr)
    cutter = _cyl(pt, d, dia / 2.0, depth)
    # blind drilled hole: 118 deg drill point at the bottom (only when not through)
    if not through and depth < _through_len(fr) - 5 and not feat.get("flat_bottom"):
        tip_h = (dia / 2.0) / math.tan(math.radians(59))
        tip = cq.Solid.makeCone(dia / 2.0, 0.0, tip_h, pt + d * depth, d)
        cutter = cutter.fuse(tip)
    cbd, cbh = _num(feat.get("cbore_diameter")), _num(feat.get("cbore_depth"))
    if cbd and cbh and cbd > dia:
        cutter = cutter.fuse(_cyl(pt, d, cbd / 2.0, cbh))
    csd = _num(feat.get("csk_diameter"))
    if csd and csd > dia:
        ang = _num(feat.get("csk_angle_deg"), 90) or 90
        h = (csd / 2.0) / math.tan(math.radians(ang / 2.0))
        cone = cq.Solid.makeCone(csd / 2.0, 0.0, h, pt - d * EPS, d)
        cutter = cutter.fuse(cone)
    return cutter, note


def _face_workplane(pt, d, u):
    """Workplane on the face at pt, normal pointing OUT of the part, x axis along u."""
    plane = cq.Plane(origin=pt - d * EPS, xDir=u, normal=-d)
    return cq.Workplane(plane)


def pocket_cutter(feat, fr, pt, d, u):
    ln, wd, dp = _num(feat.get("length")), _num(feat.get("width")), _num(feat.get("depth"))
    if feat.get("through"):
        dp = _through_len(fr)
    if not ln or not wd or not dp:
        raise ValueError("pocket needs length, width and depth")
    r = _num(feat.get("radius"), 0) or 0
    wp = _face_workplane(pt, d, u)
    if r > 0 and r < min(ln, wd) / 2.0:
        sk = cq.Sketch().rect(ln, wd).vertices().fillet(r)
        return wp.placeSketch(sk).extrude(-(dp + EPS)).val(), ""
    return wp.rect(ln, wd).extrude(-(dp + EPS)).val(), ""


def slot_cutter(feat, fr, pt, d, u):
    ln, wd, dp = _num(feat.get("length")), _num(feat.get("width")), _num(feat.get("depth"))
    if feat.get("through"):
        dp = _through_len(fr)
    if not ln or not wd or not dp:
        raise ValueError("slot needs length (overall), width and depth")
    ang = _num(feat.get("angle_deg"), 0) or 0
    wp = _face_workplane(pt, d, u)
    return wp.slot2D(max(ln, wd + 0.01), wd, ang).extrude(-(dp + EPS)).val(), ""


def block_cutter(feat):
    x, y, z = (_num(feat.get(k), 0) or 0 for k in ("x", "y", "z"))
    ln, wd, ht = _num(feat.get("length")), _num(feat.get("width")), _num(feat.get("height"))
    if not ln or not wd or not ht:
        raise ValueError("cut_block needs length, width and height")
    return cq.Solid.makeBox(ln, wd, ht, cq.Vector(x, y, z)), ""


# --- turned features ---

def groove_cutter(feat, fr):
    z = _num(feat.get("z"))
    w = _num(feat.get("width"))
    root = _num(feat.get("diameter"))
    if z is None or not w or not root:
        raise ValueError("groove needs z (start), width and root diameter")
    big = fr["rmax"] + 5
    outer = cq.Solid.makeCylinder(big, w, cq.Vector(0, 0, z), cq.Vector(0, 0, 1))
    inner = cq.Solid.makeCylinder(root / 2.0, w, cq.Vector(0, 0, z), cq.Vector(0, 0, 1))
    return outer.cut(inner), ""


def cross_hole_cutter(feat, fr):
    z = _num(feat.get("z"))
    dia = _num(feat.get("diameter"))
    if z is None or not dia:
        raise ValueError("cross_hole needs z and diameter")
    ang = math.radians(_num(feat.get("angle_deg"), 0) or 0)
    dvec = cq.Vector(-math.cos(ang), -math.sin(ang), 0)     # drilling inward from the +X side at angle 0
    r = radius_at(fr["sections"], z)
    surf = cq.Vector(math.cos(ang) * r, math.sin(ang) * r, z)
    if feat.get("through") or not _num(feat.get("depth")):
        start = surf - dvec * 5
        return cq.Solid.makeCylinder(dia / 2.0, 2 * r + 10, start, dvec), ""
    return _cyl(surf, dvec, dia / 2.0, _num(feat.get("depth"))), ""


def flat_cutter(feat, fr):
    z = _num(feat.get("z"))
    ln = _num(feat.get("length"))
    dp = _num(feat.get("depth"))
    if z is None or not ln or not dp:
        raise ValueError("flat needs z (start), length and depth from the outside diameter")
    r = fr["rmax"]
    ang0 = _num(feat.get("angle_deg"), 0) or 0
    n = int(_num(feat.get("count_u"), 1) or 1)
    n = max(1, min(n, 8))
    rz = radius_at(fr["sections"], z + ln / 2.0)
    out = None
    for i in range(n):
        a = ang0 + 360.0 * i / n
        # box whose inner face sits at (rz - dp) from the axis, on the +X side before rotation
        b = cq.Solid.makeBox(r + 10, 2 * r + 20, ln, cq.Vector(rz - dp, -r - 10, z))
        b = b.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), a)
        out = b if out is None else out.fuse(b)
    return out, ""


def keyway_cutter(feat, fr):
    z = _num(feat.get("z"))
    ln, w, dp = _num(feat.get("length")), _num(feat.get("width")), _num(feat.get("depth"))
    if z is None or not ln or not w or not dp:
        raise ValueError("keyway needs z (start), length, width and depth")
    rz = radius_at(fr["sections"], z + ln / 2.0)
    ang = _num(feat.get("angle_deg"), 0) or 0
    b = cq.Solid.makeBox(dp + 10, w, ln, cq.Vector(rz - dp, -w / 2.0, z))
    b = b.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), ang)
    return b, "square-ended keyway (end-mill radius not modelled)"


# ----------------------------------------------------------------------------------------------
# Edge treatments (applied to the base body before any feature is cut)
# ----------------------------------------------------------------------------------------------

EDGE_SELECTORS = {
    "vertical_outer": "|Z",
    "top_outer": ">Z",
    "bottom_outer": "<Z",
}


def apply_edge_feature(wp, feat, fr):
    t = feat["type"]
    size = _num(feat.get("radius")) if t == "fillet" else (_num(feat.get("length")) or _num(feat.get("radius")))
    if not size or size <= 0:
        raise ValueError(f"{t} needs a size")
    edges = (feat.get("edges") or "all_outer").lower()
    if fr["kind"] == "turned":
        if edges in ("ends", "all_outer", "start_end", "both_ends"):
            sel = [">Z", "<Z"]
        elif edges in ("start", "axial_start", "bottom_outer"):
            sel = ["<Z"]
        elif edges in ("end", "axial_end", "top_outer"):
            sel = [">Z"]
        else:
            raise ValueError(f"edge set '{edges}' is not supported on turned parts")
        for s in sel:
            e = wp.faces(s).edges()
            wp = e.fillet(size) if t == "fillet" else e.chamfer(size)
        return wp
    if edges == "all_outer":
        e = wp.edges()
    elif edges in EDGE_SELECTORS:
        sel = EDGE_SELECTORS[edges]
        e = wp.edges(sel) if sel.startswith("|") else wp.faces(sel).edges()
    else:
        raise ValueError(f"unknown edge set '{edges}'")
    return e.fillet(size) if t == "fillet" else e.chamfer(size)


# ----------------------------------------------------------------------------------------------
# Main entry
# ----------------------------------------------------------------------------------------------

ADDITIVE = {"boss"}
EDGE_TYPES = {"chamfer", "fillet"}
NOTE_TYPES = {"thread", "note", "surface_finish"}


def build_part(spec: Dict[str, Any]):
    """Returns (solid_workplane, report, frame). report = [{id, type, status, message}]"""
    wp, fr = build_base(spec)
    report = []
    feats = [f for f in (spec.get("features") or []) if isinstance(f, dict) and f.get("type")]

    # 1) edge treatments on the plain stock first (selectors stay simple and reliable)
    for f in feats:
        if f["type"] not in EDGE_TYPES:
            continue
        fid = f.get("id") or ""
        try:
            wp = apply_edge_feature(wp, f, fr)
            report.append({"id": fid, "type": f["type"], "status": "ok", "message": ""})
        except Exception as e:
            report.append({"id": fid, "type": f["type"], "status": "failed", "message": str(e)[:200]})

    solid = wp.val()

    # 2) bosses (material added) then cuts
    ordered = [f for f in feats if f["type"] in ADDITIVE] + \
              [f for f in feats if f["type"] not in ADDITIVE and f["type"] not in EDGE_TYPES]
    for f in ordered:
        t = f["type"]
        fid = f.get("id") or ""
        if t in NOTE_TYPES:
            report.append({"id": fid, "type": t, "status": "noted",
                           "message": "kept as a drawing note (not modelled)"})
            continue
        try:
            note = ""
            if t == "cut_block":
                cutters = [block_cutter(f)]
            elif t == "groove":
                cutters = [groove_cutter(f, fr)]
            elif t == "cross_hole":
                cutters = [cross_hole_cutter(f, fr)]
            elif t == "flat":
                cutters = [flat_cutter(f, fr)]
            elif t == "keyway":
                cutters = [keyway_cutter(f, fr)]
            elif t in ("hole", "bore", "pocket", "slot", "boss"):
                face = f.get("face") or ("axial_start" if fr["kind"] == "turned" else "top")
                x = _num(f.get("x"), 0) or 0
                y = _num(f.get("y"), 0) or 0
                z = _num(f.get("z"), 0) or 0
                p0, d, u, v = face_frame(face, fr, x, y, z)
                cutters = []
                for pt in pattern_points(f, p0, u, v):
                    if t in ("hole", "bore"):
                        cutters.append(hole_cutter(f, fr, pt, d))
                    elif t == "pocket":
                        cutters.append(pocket_cutter(f, fr, pt, d, u))
                    elif t == "slot":
                        cutters.append(slot_cutter(f, fr, pt, d, u))
                    elif t == "boss":
                        dia = _num(f.get("diameter"))
                        h = _num(f.get("height"))
                        if not dia or not h:
                            raise ValueError("boss needs diameter and height")
                        cutters.append((cq.Solid.makeCylinder(dia / 2.0, h + EPS, pt + d * EPS, -d), ""))
            else:
                report.append({"id": fid, "type": t, "status": "skipped",
                               "message": f"feature type '{t}' is not supported yet"})
                continue

            before = solid.Volume()
            for c, n in cutters:
                note = note or n
                solid = solid.fuse(c).clean() if t in ADDITIVE else solid.cut(c).clean()
            after = solid.Volume()
            if abs(after - before) < 1e-6:
                report.append({"id": fid, "type": t, "status": "failed",
                               "message": "built, but it does not touch the part - check its position and face"})
            else:
                msg = note
                if len(cutters) > 1:
                    msg = (f"{len(cutters)} places" + (f"; {note}" if note else ""))
                report.append({"id": fid, "type": t, "status": "ok", "message": msg})
        except Exception as e:
            report.append({"id": fid, "type": t, "status": "failed", "message": str(e)[:200]})

    # report in the same order as the features were given, so the review table lines up
    pos = {}
    for i, f in enumerate(feats):
        pos.setdefault(f.get("id") or "", i)
    report.sort(key=lambda r: pos.get(r["id"], len(feats)))
    return cq.Workplane("XY").newObject([solid]), report, fr


def geometry_summary(wp, spec, fr) -> Dict[str, Any]:
    s = wp.val()
    bb = s.BoundingBox()
    vol_mm3 = s.Volume()
    rho = density_for(spec.get("material") or "")
    out = {
        "bbox_mm": {"x": round(bb.xlen, 3), "y": round(bb.ylen, 3), "z": round(bb.zlen, 3)},
        "volume_cm3": round(vol_mm3 / 1000.0, 3),
        "density_g_cm3": rho,
        "mass_kg": round(vol_mm3 / 1000.0 * rho / 1000.0, 3),
        "faces": len(s.Faces()),
        "valid": bool(s.isValid()),
        "solids": len(s.Solids()),
    }
    if fr["kind"] == "turned":
        out["overall"] = {"max_diameter": round(2 * fr["rmax"], 3), "length": round(fr["total"], 3)}
    else:
        out["overall"] = {"length": fr["L"], "width": fr["W"], "height": fr["H"]}
    return out


def export_files(wp, name: str = "part") -> Dict[str, str]:
    tmp = tempfile.mkdtemp()
    stepp = os.path.join(tmp, f"{name}.step")
    stlp = os.path.join(tmp, f"{name}.stl")
    cq.exporters.export(wp, stepp, exportType="STEP")
    cq.exporters.export(wp, stlp, exportType="STL", tolerance=0.05, angularTolerance=0.15)
    with open(stepp, "rb") as fh:
        step_b64 = base64.b64encode(fh.read()).decode()
    with open(stlp, "rb") as fh:
        stl_b64 = base64.b64encode(fh.read()).decode()
    return {"step_base64": step_b64, "stl_base64": stl_b64, "tmp": tmp}
