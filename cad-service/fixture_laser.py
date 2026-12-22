"""
Laser-cut brazing fixture parts, the way Denplex builds them (Hitachi A12411060A FX1-FX4 and the
L-header fixture A16387NNC0): every part is cut from MS plate on the fiber laser.

- finger_plate: an upright plate standing on edge on the base, with an open U slot at the top that a
  tube lies in. For a tube that passes through the plate at an angle the slot is the tube's own
  section (an ellipse), so the tube sits at its true angle.
- finger_l: for a tube end that points almost straight up, an upright plate with a flat tab on top;
  the tab has the slot, open toward the main pipe so the tube slides in from the side.
- Each upright has tabs at its foot that drop into slots cut in the base plate (tab and slot, then
  tack welded), so the parts locate themselves and need no machining.

Each part is drawn once in its own flat frame (for the DXF the laser cuts from) and once where it
stands on the fixture, from the same 2D profile, so the two always agree.
"""
from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

MS_DENSITY = 7.85e-6          # kg per mm3
TAB_W = 15.0                  # tab at the foot of an upright, into the base plate slot
TAB_CLEAR = 0.2               # base slot is this much bigger than the tab on each side


def _unit(v):
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return tuple(c / n for c in v)


def _dot(a, b):
    return sum(a[i] * b[i] for i in range(3))


def _sub(a, b):
    return tuple(a[i] - b[i] for i in range(3))


def _hn(n):
    """The plate normal, kept horizontal."""
    return _unit((float(n[0]), float(n[1]), 0.0))


def _u_of(n):
    """Across the plate, horizontal: with this, the plate's local Y is straight up."""
    return (-n[1], n[0], 0.0)


def _foot_tabs(W: float) -> List[Tuple[float, float]]:
    """(centre s, width) of the tabs under an upright W wide."""
    if W >= 50:
        off = W / 2 - TAB_W / 2 - 6
        return [(-off, TAB_W), (off, TAB_W)]
    return [(0.0, min(TAB_W, max(6.0, W - 10)))]


def _slot_cut(wp_fn, s, h, r, dloc, T, up_to):
    """An open slot for a tube crossing the plate at local (s, h). dloc = the tube direction in the
    plate's (s, h, normal) frame. Returns the cutting solid."""
    ds, dh, dn = dloc
    cosn = max(abs(dn), 0.2)                       # how square the tube crosses the plate
    a, b = r / cosn, r                             # ellipse: long way along the tube's projection
    ang = math.degrees(math.atan2(dh, ds)) if (abs(ds) + abs(dh)) > 1e-6 else 0.0
    half_s = math.sqrt((a * math.cos(math.radians(ang))) ** 2 + (b * math.sin(math.radians(ang))) ** 2)
    cut = wp_fn().center(s, h).ellipse(a, b, ang).extrude(T, both=True)
    gap_h = max(up_to - h, 0) + 2
    cut = cut.union(wp_fn().center(s, h + gap_h / 2).rect(2 * half_s, gap_h).extrude(T, both=True))
    return cut


def _finger_solid(wp_fn, W, H, T, t_base, slots):
    """An upright finger: W wide, H tall above the base, T thick, tabs below into the base.
    slots: [(s, h, r, (ds, dh, dn))] in the plate's own frame."""
    body = wp_fn().center(0, H / 2).rect(W, H).extrude(T / 2, both=True)
    for sc, tw in _foot_tabs(W):
        body = body.union(wp_fn().center(sc, -t_base / 2).rect(tw, t_base).extrude(T / 2, both=True))
    for s, h, r, dl in slots:
        body = body.cut(_slot_cut(wp_fn, s, h, r, dl, T, H))
    return body


def _tab_solid(wp_fn, L, W, T, slots):
    """The flat tab of an L finger: L long (along the normal, from the upright's back face), W wide.
    slots: [(a, b, r, (da, db, dz))], a along the normal from the tab's middle; open toward +a."""
    body = wp_fn().rect(L, W).extrude(T / 2, both=True)
    for a, b, r, (da, db, dz) in slots:
        cosn = max(abs(dz), 0.2)
        ra, rb = r / cosn, r
        ang = math.degrees(math.atan2(db, da)) if (abs(da) + abs(db)) > 1e-6 else 0.0
        half_b = math.sqrt((ra * math.sin(math.radians(ang))) ** 2 + (rb * math.cos(math.radians(ang))) ** 2)
        cut = wp_fn().center(a, b).ellipse(ra, rb, ang).extrude(T, both=True)
        gap = L / 2 - a + 2
        cut = cut.union(wp_fn().center(a + gap / 2, b).rect(gap, 2 * half_b).extrude(T, both=True))
        body = body.cut(cut)
    return body


def _plane(origin, xdir, normal):
    import cadquery as cq
    return cq.Plane(origin=tuple(float(v) for v in origin), xDir=tuple(float(v) for v in xdir),
                    normal=tuple(float(v) for v in normal))


def _wp(plane):
    import cadquery as cq
    return lambda: cq.Workplane(plane)


def finger_geometry(e: Dict[str, Any], ox: float, oy: float, t_base: float, z_part: float) -> Dict[str, Any]:
    """Where the finger stands and its profile, worked out once for the 3D model and the DXF."""
    n = _hn(e.get("normal") or (1, 0, 0))
    u = _u_of(n)
    T = float(e.get("thick_mm") or 10)
    W = float(e.get("width_mm") or 30)
    O = (float(e.get("x") or 0) + ox, float(e.get("y") or 0) + oy, t_base)
    out: Dict[str, Any] = {"n": n, "u": u, "T": T, "W": W, "O": O, "kind": (e.get("type") or "").lower()}
    sl = []
    for sp in e.get("slot_pts") or []:
        P = (float(sp["x"]) + ox, float(sp["y"]) + oy, float(sp["z"]) + z_part)
        d = _unit(sp.get("dir") or (0, 0, 1))
        r = float(sp.get("dia") or 10) / 2
        sl.append((P, d, r))
    if out["kind"] == "finger_plate":
        H = float(e.get("top_z") or 0) + z_part - t_base
        slots = []
        for P, d, r in sl:
            rel = _sub(P, O)
            slots.append((_dot(rel, u), rel[2], r, (_dot(d, u), d[2], _dot(d, n))))
        out.update(H=H, slots=slots)
    else:
        tab_under = float(e.get("tab_z") or 0) + z_part
        H = tab_under - t_base
        L = float(e.get("tab_len") or 40)
        tc = (O[0] + n[0] * (L / 2 - T / 2), O[1] + n[1] * (L / 2 - T / 2), tab_under + T / 2)
        tslots = []
        for P, d, r in sl:
            rel = _sub(P, tc)
            tslots.append((_dot(rel, n), _dot(rel, u), r, (_dot(d, n), _dot(d, u), d[2])))
        out.update(H=H, L=L, tab_c=tc, tab_slots=tslots)
    return out


def finger_solids(g: Dict[str, Any], t_base: float):
    """The finger where it stands: [(name suffix, workplane)]."""
    n, u, O, T, W, H = g["n"], g["u"], g["O"], g["T"], g["W"], g["H"]
    up = _wp(_plane(O, u, n))
    if g["kind"] == "finger_plate":
        return [("", _finger_solid(up, W, H, T, t_base, g["slots"]))]
    upright = _finger_solid(up, W, H, T, t_base, [])
    tab = _tab_solid(_wp(_plane(g["tab_c"], n, (0, 0, 1))), g["L"], W, T, g["tab_slots"])
    return [("_upright", upright), ("_tab", tab)]


def finger_flat(g: Dict[str, Any], t_base: float):
    """The same finger lying flat on XY (thickness along Z), for the DXF: [(kind, workplane)]."""
    import cadquery as cq
    flat = lambda: cq.Workplane("XY")
    if g["kind"] == "finger_plate":
        return [("finger", _finger_solid(flat, g["W"], g["H"], g["T"], t_base, g["slots"]))]
    return [("upright", _finger_solid(flat, g["W"], g["H"], g["T"], t_base, [])),
            ("tab", _tab_solid(flat, g["L"], g["W"], g["T"], g["tab_slots"]))]


def footprint(g: Dict[str, Any]) -> List[Tuple[float, float]]:
    """Corners of what the finger covers on the base plate, fixture XY."""
    n, u, O, T, W = g["n"], g["u"], g["O"], g["T"], g["W"]
    a0, a1 = -T / 2, T / 2
    if g["kind"] == "finger_l":
        a1 = g["L"] - T / 2
    pts = []
    for a in (a0, a1):
        for s in (-W / 2, W / 2):
            pts.append((O[0] + n[0] * a + u[0] * s, O[1] + n[1] * a + u[1] * s))
    return pts


def base_slots(g: Dict[str, Any]) -> List[Tuple[Tuple[float, float], float, float, float]]:
    """Slots in the base plate for the finger's foot tabs: (centre xy, length, width, angle deg)."""
    n, u, O, T, W = g["n"], g["u"], g["O"], g["T"], g["W"]
    ang = math.degrees(math.atan2(u[1], u[0]))
    out = []
    for sc, tw in _foot_tabs(W):
        out.append(((O[0] + u[0] * sc, O[1] + u[1] * sc), tw + 2 * TAB_CLEAR, T + 2 * TAB_CLEAR, ang))
    return out


def keep_points(g: Dict[str, Any], r: float = 9.0) -> List[Tuple[float, float, float]]:
    """Points along the finger's foot that the base plate must stay solid around."""
    n, u, O, T, W = g["n"], g["u"], g["O"], g["T"], g["W"]
    pts = []
    k = max(2, int(math.ceil(W / 12.0)) + 1)
    for i in range(k):
        s = -W / 2 + W * i / (k - 1)
        pts.append((O[0] + u[0] * s, O[1] + u[1] * s, r))
    if g["kind"] == "finger_l":
        pass                                   # the tab is in the air; only the upright stands on the base
    return pts


def cut_length_m(flat_wp) -> float:
    """Laser cut length of a part: every edge of its profile, outside and inside."""
    try:
        face = flat_wp.section().faces().vals()
        if not face:
            return 0.0
        return round(sum(w.Length() for f in face for w in f.Wires()) / 1000.0, 3)
    except Exception:
        return 0.0


def export_dxf(flat_wp, path: str) -> bool:
    import cadquery as cq
    try:
        sec = flat_wp.section()
        cq.exporters.export(sec, path, exportType="DXF")
        return os.path.exists(path)
    except Exception:
        return False
