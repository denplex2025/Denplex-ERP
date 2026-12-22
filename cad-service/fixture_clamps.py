"""
Manual clamps for fixture v2: the 3D shapes, built to the sizes the ERP worked out.

Made in-house (non-standard) parts are built as the real parts a toolroom would machine, in
orange, so they stand out from bought parts (red) in the 3D view:

  strap_clamp  strap with a stud slot, heel block, stud, spherical washer, flange nut, lift spring
  screw_clamp  L-bracket with a hand screw and swivel pad, pressing down or pushing sideways
  cam_clamp    strap with heel, pivot post and an eccentric cam with its handle
  wedge_clamp  back block, wedge and screw pushing sideways on a side face
  toggle_clamp bought; vertical, horizontal or push-pull, drawn as a simple envelope

made_part_solids() returns the made parts on their own, at the origin, so they can be saved as
separate STEP files for drawings.

Coordinates: everything arrives in the PART frame (as the ERP sends it) and is moved to the
fixture with (ox, oy); heights are measured from the plate's top face, with the part's underside
at z_part.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple

MADE_COLOR = (0.96, 0.55, 0.12)
BOUGHT_COLOR = (0.86, 0.15, 0.15)
HARDWARE_COLOR = (0.25, 0.27, 0.3)
MADE_TYPES = {"strap_clamp", "screw_clamp", "cam_clamp", "wedge_clamp"}


def _bar(length, width, thick, x0, y0, z0, ang_deg, start_back=0.0):
    """A bar lying along angle ang (degrees, in XY), starting start_back behind (x0, y0)."""
    import cadquery as cq
    b = cq.Workplane("XY").box(length, width, thick).translate((length / 2 - start_back, 0, thick / 2))
    return b.rotate((0, 0, 0), (0, 0, 1), ang_deg).translate((x0, y0, z0))


def _cyl(dia, h, cx, cy, z0):
    import cadquery as cq
    return cq.Workplane("XY").circle(max(dia, 0.5) / 2).extrude(max(h, 0.5)).translate((cx, cy, z0))


def _tube(od, idia, h, cx, cy, z0):
    import cadquery as cq
    return cq.Workplane("XY").circle(od / 2).circle(idia / 2).extrude(max(h, 0.5)).translate((cx, cy, z0))


def _hex(flats, h, cx, cy, z0):
    import cadquery as cq
    return cq.Workplane("XY").polygon(6, flats / math.cos(math.radians(30))).extrude(h).translate((cx, cy, z0))


def _box(w, d, h, cx, cy, z0, ang_deg=0.0):
    import cadquery as cq
    b = cq.Workplane("XY").box(max(w, 0.5), max(d, 0.5), max(h, 0.5)).translate((0, 0, max(h, 0.5) / 2))
    if ang_deg:
        b = b.rotate((0, 0, 0), (0, 0, 1), ang_deg)
    return b.translate((cx, cy, z0))


def _hcyl(dia, length, x0, y0, z, ang_deg):
    """Horizontal cylinder along angle ang from (x0, y0, z)."""
    import cadquery as cq
    c = cq.Workplane("YZ").circle(dia / 2).extrude(length)
    return c.rotate((0, 0, 0), (0, 0, 1), ang_deg).translate((x0, y0, z))


def _face_dir(face: str) -> Tuple[float, float]:
    return {"+x": (1.0, 0.0), "-x": (-1.0, 0.0), "+y": (0.0, 1.0), "-y": (0.0, -1.0)}.get(face, (1.0, 0.0))


# ---------------------------------------------------------------- top clamps

def _strap_clamp(e, cx, cy, zc, sx, sy, t) -> List[Tuple[str, Any, Tuple[float, float, float]]]:
    dims = e.get("dims") or {}
    d = float(e.get("stud_d") or 12)
    a = math.hypot(sx - cx, sy - cy) or 1.0
    ux, uy = (sx - cx) / a, (sy - cy) / a
    ang = math.degrees(math.atan2(uy, ux))
    b = float(dims.get("b_mm") or a)
    w = float(dims.get("strap_w") or 3 * d)
    ts = float(dims.get("strap_t") or 20)
    slot = float(dims.get("slot_w") or d + 2)
    L = a + b + 25.0
    strap = _bar(L, w, ts, cx, cy, zc, ang, start_back=10.0)
    try:
        strap = strap.cut(_box(2.2 * d, slot, ts + 2, sx, sy, zc - 1, ang))
    except Exception:
        pass
    hx, hy = sx + ux * b, sy + uy * b
    out = [("strap", strap, MADE_COLOR)]
    if zc - t > 3:
        out.append(("heel", _box(min(w, 40.0), w, zc - t, hx, hy, t, ang), MADE_COLOR))
        out.append(("spring", _tube(1.7 * d, 1.15 * d, max(zc - t - 2, 1), sx, sy, t), HARDWARE_COLOR))
    top = zc + ts
    out.append(("washer", _cyl(2.0 * d, 0.5 * d, sx, sy, top), HARDWARE_COLOR))
    out.append(("nut", _hex(1.5 * d, 0.9 * d, sx, sy, top + 0.5 * d), HARDWARE_COLOR))
    out.append(("stud", _cyl(d, top + 1.4 * d + 8 - t, sx, sy, t), HARDWARE_COLOR))
    return out


def _cam_clamp(e, cx, cy, zc, sx, sy, t):
    dims = e.get("dims") or {}
    D = float(e.get("cam_d") or dims.get("cam_d") or 40)
    a = math.hypot(sx - cx, sy - cy) or 1.0
    ux, uy = (sx - cx) / a, (sy - cy) / a
    ang = math.degrees(math.atan2(uy, ux))
    w = float(dims.get("strap_w") or max(25.0, 0.8 * D))
    ts = float(dims.get("strap_t") or 16)
    b = a
    strap = _bar(a + b + 25.0, w, ts, cx, cy, zc, ang, start_back=10.0)
    hx, hy = sx + ux * b, sy + uy * b
    out = [("strap", strap, MADE_COLOR)]
    if zc - t > 3:
        out.append(("heel", _box(min(w, 40.0), w, zc - t, hx, hy, t, ang), MADE_COLOR))
    top = zc + ts
    # Cam disc: axis across the strap, resting on its top face; pivot post up through the strap.
    import cadquery as cq
    width = 0.6 * D
    cam = cq.Workplane("XZ").circle(D / 2).extrude(width / 2, both=True)
    cam = cam.rotate((0, 0, 0), (0, 0, 1), ang).translate((sx, sy, top + D / 2))
    out.append(("cam", cam, MADE_COLOR))
    post_d = max(D / 3.0, 10.0)
    out.append(("pivot_post", _cyl(post_d, top + D / 2 - t, sx - ux * 0, sy, t), HARDWARE_COLOR))
    handle_len = float(dims.get("handle_mm") or 4 * D)
    handle = cq.Workplane("YZ").circle(6).extrude(handle_len)
    handle = handle.rotate((0, 0, 0), (0, 1, 0), -35).rotate((0, 0, 0), (0, 0, 1), ang)
    out.append(("handle", handle.translate((sx, sy, top + D / 2)), HARDWARE_COLOR))
    return out


def _screw_top(e, cx, cy, zc, sx, sy, t):
    dims = e.get("dims") or {}
    d = float(e.get("stud_d") or 12)
    w = float(dims.get("bracket_w") or 3 * d)
    bt = float(dims.get("bracket_t") or 20)
    a = math.hypot(cx - sx, cy - sy) or 1.0
    ang = math.degrees(math.atan2(cy - sy, cx - sx))
    arm_z = zc + 1.2 * d + 8                      # room for the swivel pad and screw travel
    upright = _box(bt, w, arm_z + bt - t, sx, sy, t, ang)
    arm = _bar(a + w / 2 + 15, w, bt, sx, sy, arm_z, ang, start_back=w / 2)
    import cadquery as cq
    try:
        arm = arm.cut(_cyl(d, bt + 2, cx, cy, arm_z - 1))
    except Exception:
        pass
    pad_h = 0.6 * d
    screw = _cyl(d, arm_z + bt + 25 - (zc + pad_h), cx, cy, zc + pad_h)
    pad = _cyl(1.8 * d, pad_h, cx, cy, zc)
    bar = cq.Workplane("YZ").circle(4).extrude(5 * d).translate((cx - 2.5 * d, cy, arm_z + bt + 18))
    bracket = upright.union(arm)
    return [("bracket", bracket, MADE_COLOR), ("screw", screw, HARDWARE_COLOR), ("pad", pad, HARDWARE_COLOR),
            ("tommy_bar", bar, HARDWARE_COLOR)]


# ---------------------------------------------------------------- side clamps

def _screw_side(e, cx, cy, zc, part_box, t):
    dims = e.get("dims") or {}
    d = float(e.get("stud_d") or 12)
    w = float(dims.get("bracket_w") or 3 * d)
    bt = float(dims.get("bracket_t") or 20)
    fx, fy = _face_dir((e.get("face") or "+x").lower())
    x0, y0, x1, y1 = part_box
    # Contact point on the face itself.
    px = x1 if fx > 0 else (x0 if fx < 0 else cx)
    py = y1 if fy > 0 else (y0 if fy < 0 else cy)
    gap = 1.0 * d + 15                            # pad + screw travel
    ux, uy = fx, fy
    bxc, byc = px + ux * (gap + bt / 2), py + uy * (gap + bt / 2)
    ang = math.degrees(math.atan2(uy, ux))
    upright = _box(bt, w, zc + 0.9 * d - t + w / 4, bxc, byc, t, ang)
    foot = _box(bt + 30, w, 15, bxc + ux * 15, byc + uy * 15, t, ang)
    zs = zc
    screw = _hcyl(d, gap + bt + 25 - 0.6 * d, px + ux * 0.6 * d, py + uy * 0.6 * d, zs, ang)
    pad = _hcyl(1.8 * d, 0.6 * d, px, py, zs, ang)
    return [("bracket", upright.union(foot), MADE_COLOR), ("screw", screw, HARDWARE_COLOR),
            ("pad", pad, HARDWARE_COLOR)]


def _wedge_side(e, cx, cy, zc, part_box, t, z_part):
    dims = e.get("dims") or {}
    d = float(e.get("stud_d") or 10)
    ww = float(dims.get("wedge_w") or 4 * d)
    wh = float(dims.get("wedge_h") or 25)
    fx, fy = _face_dir((e.get("face") or "+x").lower())
    x0, y0, x1, y1 = part_box
    px = x1 if fx > 0 else (x0 if fx < 0 else cx)
    py = y1 if fy > 0 else (y0 if fy < 0 else cy)
    ang = math.degrees(math.atan2(fy, fx))
    depth = 0.8 * ww
    # The wedge sits on the plate against the part face (or on a raiser up to the part's underside).
    zb = t
    h = max(wh, z_part - t + min(wh, 20))
    wedge = _box(depth, ww, h, px + fx * depth / 2, py + fy * depth / 2, zb, ang)
    try:
        import cadquery as cq
        # Inclined back face: trim a 10 degree slice off the far side.
        cut = cq.Workplane("XY").box(depth, ww * 2, h * 3).translate((depth / 2, 0, 0))
        cut = cut.rotate((0, 0, 0), (0, 1, 0), -10).translate((depth * 0.75, 0, h / 2))
        cut = cut.rotate((0, 0, 0), (0, 0, 1), ang).translate((px, py, zb))
        wedge = wedge.cut(cut)
    except Exception:
        pass
    back = _box(30, ww, h + 10, px + fx * (depth + 15), py + fy * (depth + 15), t, ang)
    screw = _cyl(d, h + 12, px + fx * depth / 2, py + fy * depth / 2, t)
    head = _cyl(1.6 * d, d, px + fx * depth / 2, py + fy * depth / 2, t + h)
    return [("wedge", wedge, MADE_COLOR), ("back_block", back, MADE_COLOR), ("screw", screw.union(head), HARDWARE_COLOR)]


# ---------------------------------------------------------------- bought toggle clamps

def _toggle(e, cx, cy, zc, sx, sy, part_box, t):
    style = e.get("toggle_style") or "vertical"
    if style == "push_pull":
        fx, fy = _face_dir((e.get("face") or "+x").lower())
        x0, y0, x1, y1 = part_box
        px = x1 if fx > 0 else (x0 if fx < 0 else cx)
        py = y1 if fy > 0 else (y0 if fy < 0 else cy)
        ang = math.degrees(math.atan2(fy, fx))
        body = _box(70, 30, 30, px + fx * (25 + 35), py + fy * (25 + 35), max(zc - 15, t), ang)
        stand = _box(70, 30, max(zc - 15 - t, 1), px + fx * 60, py + fy * 60, t, ang)
        plunger = _hcyl(12, 25, px, py, zc, ang)
        handle = _box(12, 12, 70, px + fx * 95, py + fy * 95, max(zc - 15, t) + 30, ang)
        return [("toggle", body.union(stand).union(plunger).union(handle), BOUGHT_COLOR)]
    a = math.hypot(cx - sx, cy - sy) or 1.0
    ang = math.degrees(math.atan2(cy - sy, cx - sx))
    if style == "horizontal":
        base_h = max(zc - t - 5, 8)
        base = _box(55, 35, base_h, sx, sy, t, ang)
        arm = _bar(a + 10, 16, 10, sx, sy, zc + 8, ang)
        spindle = _cyl(10, 8, cx, cy, zc)
        handle = _bar(90, 14, 14, sx, sy, zc + 4, ang + 180)
        return [("toggle", base.union(arm).union(spindle).union(handle), BOUGHT_COLOR)]
    base_h = max(zc - t - 5, 10)
    base = _box(40, 35, base_h, sx, sy, t, ang)
    arm = _bar(a + 10, 16, 10, sx, sy, zc + 25, ang)
    spindle = _cyl(10, 25, cx, cy, zc)
    handle = _box(14, 14, 80, sx, sy, zc + 25, ang)
    return [("toggle", base.union(arm).union(spindle).union(handle), BOUGHT_COLOR)]


def body_xy(px, py, bx, by, body_dia, side=None):
    clear = body_dia / 2 + 12.0
    d = {"-x": px, "+x": bx - px, "-y": py, "+y": by - py}
    s = side if side in d else min(d, key=d.get)
    if s == "-x":
        return -clear, py
    if s == "+x":
        return bx + clear, py
    if s == "-y":
        return px, -clear
    return px, by + clear


def body_size(e) -> float:
    t = (e.get("type") or "").lower()
    d = float(e.get("stud_d") or 12)
    if t == "strap_clamp":
        return 2.0 * d
    if t == "cam_clamp":
        return float(e.get("cam_d") or 40)
    if t == "screw_clamp":
        return float((e.get("dims") or {}).get("bracket_w") or 3 * d)
    return 40.0


def is_side(e) -> bool:
    t = (e.get("type") or "").lower()
    return t == "wedge_clamp" or (t == "screw_clamp" and bool(e.get("face"))) or \
        (t == "toggle_clamp" and (e.get("toggle_style") or "") == "push_pull")


def stud_point(e, bx, by) -> Tuple[float, float]:
    """Stud / body position in the part frame: the ERP's value if sent, else the same rule it uses."""
    if e.get("stud_xy"):
        return float(e["stud_xy"][0]), float(e["stud_xy"][1])
    return body_xy(float(e.get("x") or 0), float(e.get("y") or 0), bx, by, body_size(e),
                   (e.get("side") or "").lower() or None)


def build_manual_clamp(e: Dict[str, Any], ox: float, oy: float, t: float, z_part: float,
                       part_bbox) -> List[Tuple[str, Any, Tuple[float, float, float]]]:
    bx, by, bz = (float(v) for v in part_bbox)
    k = (e.get("type") or "").lower()
    x, y = float(e.get("x") or 0), float(e.get("y") or 0)
    side = is_side(e)
    z_rel = e.get("z")
    if z_rel is None:
        z_rel = bz / 2 if side else bz
    zc = float(z_rel) + z_part
    cx, cy = x + ox, y + oy
    part_box = (ox, oy, ox + bx, oy + by)
    if k == "wedge_clamp":
        return _wedge_side(e, cx, cy, zc, part_box, t, z_part)
    if k == "screw_clamp" and side:
        return _screw_side(e, cx, cy, zc, part_box, t)
    sx, sy = stud_point(e, bx, by)
    sx, sy = sx + ox, sy + oy
    if k == "strap_clamp":
        return _strap_clamp(e, cx, cy, zc, sx, sy, t)
    if k == "cam_clamp":
        return _cam_clamp(e, cx, cy, zc, sx, sy, t)
    if k == "screw_clamp":
        return _screw_top(e, cx, cy, zc, sx, sy, t)
    return _toggle(e, cx, cy, zc, sx, sy, part_box, t)


def footprint_points(e: Dict[str, Any], bx: float, by: float) -> List[Tuple[float, float]]:
    """XY points (part frame) the clamp needs on the plate, for sizing the plate."""
    k = (e.get("type") or "").lower()
    x, y = float(e.get("x") or 0), float(e.get("y") or 0)
    if is_side(e):
        fx, fy = _face_dir((e.get("face") or "+x").lower())
        reach = 140.0 if k == "toggle_clamp" else (90.0 if k == "wedge_clamp" else 80.0)
        px = bx if fx > 0 else (0.0 if fx < 0 else x)
        py = by if fy > 0 else (0.0 if fy < 0 else y)
        w = 45.0
        return [(px + fx * reach + fy * w, py + fy * reach + fx * w), (px + fx * reach - fy * w, py + fy * reach - fx * w)]
    sx, sy = stud_point(e, bx, by)
    a = math.hypot(sx - x, sy - y) or 1.0
    ux, uy = (sx - x) / a, (sy - y) / a
    if k in ("strap_clamp", "cam_clamp"):
        b = float((e.get("dims") or {}).get("b_mm") or a)
        far = (sx + ux * (b + 25), sy + uy * (b + 25))
    elif k == "toggle_clamp":
        far = (sx + ux * (100 if (e.get("toggle_style") == "horizontal") else 25),
               sy + uy * (100 if (e.get("toggle_style") == "horizontal") else 25))
    else:
        far = (sx + ux * 25, sy + uy * 25)
    w = 30.0
    return [(far[0] - uy * w, far[1] + ux * w), (far[0] + uy * w, far[1] - ux * w), (sx, sy)]


# ---------------------------------------------------------------- made parts on their own

def made_part_solids(elements: List[Dict[str, Any]]) -> Dict[str, Any]:
    """{file name: workplane} for each distinct made part, at the origin, for drawings."""
    import cadquery as cq
    out: Dict[str, Any] = {}
    for e in elements:
        k = (e.get("type") or "").lower()
        if k not in MADE_TYPES:
            continue
        dims = e.get("dims") or {}
        d = int(float(e.get("stud_d") or 12))
        try:
            if k == "strap_clamp":
                L, w, ts = float(dims.get("strap_l") or 100), float(dims.get("strap_w") or 3 * d), float(dims.get("strap_t") or 20)
                a, slot = float(dims.get("a_mm") or L / 3), float(dims.get("slot_w") or d + 2)
                strap = cq.Workplane("XY").box(L, w, ts).translate((L / 2, 0, ts / 2))
                strap = strap.cut(cq.Workplane("XY").slot2D(2.2 * d, slot).extrude(ts + 2).translate((10 + a, 0, -1)))
                out[f"strap_M{d}_{L:.0f}x{w:.0f}x{ts:.0f}"] = strap
                h = max(float(e.get("z") or 30), 10)
                heel = cq.Workplane("XY").box(min(w, 40.0), w, h).translate((0, 0, h / 2))
                heel = heel.faces(">Z").workplane().hole(d * 0.8, h * 0.6)
                out[f"heel_block_M{d}_h{h:.0f}"] = heel
            elif k == "screw_clamp":
                w, bt = float(dims.get("bracket_w") or 3 * d), float(dims.get("bracket_t") or 20)
                lever = float(dims.get("lever_mm") or 50)
                hgt = float(dims.get("z") or 40) + 1.2 * d + 8 + bt
                prof = (cq.Workplane("XZ").polyline([(0, 0), (bt, 0), (bt, hgt - bt), (bt + lever + w / 2, hgt - bt),
                                                     (bt + lever + w / 2, hgt), (0, hgt)]).close().extrude(w / 2, both=True))
                out[f"screw_clamp_bracket_M{d}"] = prof
            elif k == "cam_clamp":
                D = float(e.get("cam_d") or dims.get("cam_d") or 40)
                e_off = D / 16.0
                cam = cq.Workplane("XY").circle(D / 2).extrude(0.6 * D)
                cam = cam.faces(">Z").workplane().center(e_off, 0).hole(D / 3.0)
                out[f"cam_D{D:.0f}"] = cam
                L, w, ts = float(dims.get("strap_l") or 100), float(dims.get("strap_w") or 30), float(dims.get("strap_t") or 16)
                out[f"cam_strap_{L:.0f}x{w:.0f}x{ts:.0f}"] = cq.Workplane("XY").box(L, w, ts).translate((L / 2, 0, ts / 2))
            elif k == "wedge_clamp":
                ww, wh = float(dims.get("wedge_w") or 4 * d), float(dims.get("wedge_h") or 25)
                depth = 0.8 * ww
                top = depth - wh * math.tan(math.radians(float(dims.get("angle_deg") or 10)))
                wedge = cq.Workplane("XZ").polyline([(0, 0), (depth, 0), (max(top, 2), wh), (0, wh)]).close() \
                    .extrude(ww / 2, both=True)
                wedge = wedge.faces(">Z").workplane().center(-depth / 2 + depth / 2, 0).hole(d + 1)
                out[f"wedge_M{d}_{ww:.0f}x{wh:.0f}"] = wedge
                out[f"wedge_back_block_M{d}"] = cq.Workplane("XY").box(30, ww, wh + 10).translate((0, 0, (wh + 10) / 2))
        except Exception:
            continue
    return out
