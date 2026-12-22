"""
Manual clamping for the fixture generator: sizing, strength and the made-in-house parts.

Two families:

* Bought: toggle clamps (vertical hold-down, horizontal hold-down, push-pull). Catalogues give the
  HOLDING capacity, the load the locked clamp resists. The force a toggle clamp actually EXERTS on
  the part when closed by hand is far lower, about a third of it, and that exerted force is what
  holds against a cut by friction. Sizing here uses the exerted force; the holding capacity is
  shown beside it.

* Made in-house (non-standard parts Denplex machines itself):
  - strap_clamp: strap (heel clamp) on a stud with flange nut, spherical washers and a lift spring,
    with a heel block at the far end. Force at the part = stud tension x b / (a + b).
  - screw_clamp: bracket with a hand screw and swivel pad, pressing on top (no face) or pushing
    on a side face (face set).
  - cam_clamp: strap closed by an eccentric cam lever instead of a nut; quick, for light cuts.
  - wedge_clamp: low-profile edge clamp, a screw drives a wedge sideways onto a side face.

Every made part gets its size from the force it must carry and a bending check against the
material's allowable stress, so the drawing numbers are not guesses. All of it is plain
arithmetic, kept here so it can be tested without the AI or CAD.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

MADE_TYPES = {"strap_clamp", "screw_clamp", "cam_clamp", "wedge_clamp"}
TOGGLE_STYLES = ["vertical", "horizontal", "push_pull"]

K_NUT = 0.2                 # torque coefficient T = K F d for a plain steel thread, lightly oiled
EXERTED_RATIO = 0.3         # toggle clamp: exerted force / catalogue holding capacity, hand closed
STEEL_DENSITY = 7.85e-6     # kg per mm3

# Hand tightening torque an operator gives reliably, every part, with the tool named (N m).
STRAP_TORQUE = {10: 25.0, 12: 40.0, 16: 80.0, 20: 130.0, 24: 200.0}      # spanner on a flange nut
SCREW_TORQUE = {10: 15.0, 12: 25.0, 16: 40.0, 20: 60.0}                 # tommy bar / knob
WEDGE_TORQUE = {8: 8.0, 10: 15.0, 12: 25.0}                             # Allen key

# Toggle clamps: catalogue holding capacity (N) by style.
TOGGLE_HOLDING = {
    "vertical": [900, 2270, 3400, 5500],
    "horizontal": [900, 2270, 3400],
    "push_pull": [450, 1800, 3400, 8000],
}

# Materials for made parts: allowable bending stress (MPa) = yield / 2.
MATERIALS = {
    "EN8": {"allow_mpa": 140.0, "note": "EN8 (080M40), normalised; clamp tip induction hardened 45-50 HRC"},
    "EN19": {"allow_mpa": 300.0, "note": "EN19 (42CrMo4), hardened and tempered 28-32 HRC"},
    "MS": {"allow_mpa": 100.0, "note": "Mild steel IS 2062"},
}
FLAT_SIZES = [10, 12, 16, 20, 25, 32, 40, 50]

CAM_HAND_FORCE = 150.0      # N, comfortable one-hand pull on a cam lever
CAM_MU = 0.1
WEDGE_ANGLE = 10.0          # degrees, self-locking
WEDGE_MU = 0.15


def _thick_for(moment_nmm: float, width_mm: float, allow: float) -> Optional[int]:
    """Smallest standard flat thickness whose bending stress M / (w t^2 / 6) stays under allow."""
    for t in FLAT_SIZES:
        if 6.0 * moment_nmm / (max(width_mm, 1.0) * t * t) <= allow:
            return t
    return None


def stress_mpa(moment_nmm: float, width_mm: float, t_mm: float) -> float:
    return 6.0 * moment_nmm / (max(width_mm, 1.0) * t_mm * t_mm)


def body_xy(px: float, py: float, bx: float, by: float, body_dia: float,
            side: Optional[str] = None) -> Tuple[float, float, str]:
    """Where a clamp's stud / body stands: just outside the part, on the nearest side or the side asked.

    The CAD builder uses the same rule; the ERP passes this point to it so both agree.
    """
    clear = body_dia / 2 + 12.0
    d = {"-x": px, "+x": bx - px, "-y": py, "+y": by - py}
    s = side if side in d else min(d, key=d.get)
    if s == "-x":
        return -clear, py, s
    if s == "+x":
        return bx + clear, py, s
    if s == "-y":
        return px, -clear, s
    return px, by + clear, s


def is_side_acting(c: Dict[str, Any]) -> bool:
    t = c.get("type")
    if t == "wedge_clamp":
        return True
    if t == "toggle_clamp":
        return (c.get("toggle_style") or "") == "push_pull"
    if t == "screw_clamp":
        return bool(c.get("face"))
    return False


# ----------------------------------------------------------------------------- per clamp sizing

def _strap(c, need, part, mat) -> Dict[str, Any]:
    bx, by, _bz = part
    px, py = float(c.get("x") or 0), float(c.get("y") or 0)
    last = None
    for d, torque in STRAP_TORQUE.items():
        sx, sy, side = body_xy(px, py, bx, by, 2.0 * d, (c.get("side") or "").lower() or None)
        a = max(math.hypot(sx - px, sy - py), 1.6 * d)      # contact to stud
        b = a                                               # stud to heel: stud in the middle
        fs = torque / (K_NUT * d / 1000.0)                  # stud tension, N
        f = fs * b / (a + b)
        w = 3.0 * d
        slot = d + 2.0
        m = f * a                                           # bending moment at the stud, N mm
        t = _thick_for(m, w - slot, mat["allow_mpa"])
        last = (d, torque, sx, sy, side, a, b, fs, f, w, slot, m, t)
        if f >= need and t:
            break
    d, torque, sx, sy, side, a, b, fs, f, w, slot, m, t = last
    t = t or FLAT_SIZES[-1]
    L = a + b + 25.0                                         # 10 mm past the contact, 15 past the heel
    sig = stress_mpa(m, w - slot, t)
    mass = L * w * t * STEEL_DENSITY + 1.8 * w * w * (float(c.get("z") or 30)) * STEEL_DENSITY * 0.6
    return {
        "force_n": round(f, 0), "size": f"strap clamp M{d}, strap {L:.0f} x {w:.0f} x {t} mm",
        "made": True, "stud_d": d, "torque_nm": torque,
        "stud_xy": [round(sx, 1), round(sy, 1)], "side": side,
        "dims": {"strap_l": round(L, 0), "strap_w": round(w, 0), "strap_t": t, "a_mm": round(a, 1),
                 "b_mm": round(b, 1), "slot_w": slot},
        "calc": (f"stud M{d} at {torque:g} N m: Fs = T / (0.2 d) = {fs:,.0f} N; at the part "
                 f"F = Fs x b / (a + b) = {fs:,.0f} x {b:.0f} / {a + b:.0f} = {f:,.0f} N"),
        "strength": {"moment_nmm": round(m, 0), "stress_mpa": round(sig, 0), "allow_mpa": mat["allow_mpa"],
                     "ok": sig <= mat["allow_mpa"],
                     "text": f"strap bending M = F x a = {m:,.0f} N mm over ({w:.0f} - {slot:.0f}) x {t} mm: "
                             f"{sig:.0f} MPa against {mat['allow_mpa']:.0f} MPa allowed"},
        "made_parts": [
            {"name": f"Strap M{d}", "qty": 1, "size": f"{L:.0f} x {w:.0f} x {t} mm, slot {slot:.0f} wide",
             "mass_kg": round(L * w * t * STEEL_DENSITY, 2), "hours": 1.5},
            {"name": f"Heel block for strap M{d}", "qty": 1,
             "size": f"{w:.0f} x {w:.0f} mm, height to suit (adjusting screw on top)",
             "mass_kg": round(w * w * float(c.get("z") or 30) * STEEL_DENSITY, 2), "hours": 0.75},
        ],
        "hardware": f"Stud M{d} 8.8, flange nut, spherical washer pair, lift spring",
        "mass_kg": round(mass, 2),
    }


def _screw(c, need, part, mat) -> Dict[str, Any]:
    bx, by, bz = part
    side_acting = bool(c.get("face"))
    z = float(c.get("z") if c.get("z") is not None else (bz / 2 if side_acting else bz))
    last = None
    for d, torque in SCREW_TORQUE.items():
        f = torque / (K_NUT * d / 1000.0)
        w = 3.0 * d
        if side_acting:
            lever = z + 10.0                    # screw height above the plate bends the upright
        else:
            px, py = float(c.get("x") or 0), float(c.get("y") or 0)
            sx, sy, _s = body_xy(px, py, bx, by, w, (c.get("side") or "").lower() or None)
            lever = math.hypot(sx - px, sy - py)   # overhang of the arm from the upright
        m = f * lever
        t = _thick_for(m, w, mat["allow_mpa"])
        last = (d, torque, f, w, lever, m, t)
        if f >= need and t:
            break
    d, torque, f, w, lever, m, t = last
    t = t or FLAT_SIZES[-1]
    sig = stress_mpa(m, w, t)
    what = "upright" if side_acting else "arm"
    return {
        "force_n": round(f, 0), "made": True, "stud_d": d, "torque_nm": torque,
        "size": f"screw clamp M{d} ({'side' if side_acting else 'top'}), bracket {w:.0f} x {t} mm",
        "dims": {"bracket_w": round(w, 0), "bracket_t": t, "lever_mm": round(lever, 1), "z": round(z, 1)},
        "calc": f"screw M{d} at {torque:g} N m with swivel pad: F = T / (0.2 d) = {f:,.0f} N",
        "strength": {"moment_nmm": round(m, 0), "stress_mpa": round(sig, 0), "allow_mpa": mat["allow_mpa"],
                     "ok": sig <= mat["allow_mpa"],
                     "text": f"bracket {what} bending M = F x {lever:.0f} = {m:,.0f} N mm over {w:.0f} x {t} mm: "
                             f"{sig:.0f} MPa against {mat['allow_mpa']:.0f} MPa allowed"},
        "made_parts": [{"name": f"Screw clamp bracket M{d}", "qty": 1,
                        "size": f"L-bracket {w:.0f} wide x {t} thick, tapped M{d}",
                        "mass_kg": round(w * t * (lever + z + 60) * STEEL_DENSITY, 2), "hours": 2.0}],
        "hardware": f"Clamp screw M{d} with swivel pad and tommy bar",
        "mass_kg": round(w * t * (lever + z + 60) * STEEL_DENSITY, 2),
    }


def _cam(c, need, part, mat) -> Dict[str, Any]:
    bx, by, _bz = part
    px, py = float(c.get("x") or 0), float(c.get("y") or 0)
    pick = None
    for D in (32, 40, 50):
        e = D / 16.0                                       # D / e = 16: self-locking with mu 0.1
        handle = 4.0 * D
        r_pin = D / 6.0
        f_cam = CAM_HAND_FORCE * handle / (e + CAM_MU * (D / 2.0 + r_pin))
        sx, sy, side = body_xy(px, py, bx, by, D, (c.get("side") or "").lower() or None)
        a = max(math.hypot(sx - px, sy - py), D)
        f = f_cam * 0.5                                    # strap with the cam in the middle
        w = max(25.0, 0.8 * D)
        m = f * a
        t = _thick_for(m, w, mat["allow_mpa"]) or FLAT_SIZES[-1]
        pick = (D, e, handle, f_cam, sx, sy, side, a, f, w, m, t)
        if a <= 3.0 * D:          # bigger cam only when the reach needs it
            break
    D, e, handle, f_cam, sx, sy, side, a, f, w, m, t = pick
    L = 2 * a + 25.0
    sig = stress_mpa(m, w, t)
    return {
        "force_n": round(f, 0), "made": True, "cam_d": D, "stud_xy": [round(sx, 1), round(sy, 1)], "side": side,
        "size": f"cam clamp, cam Ø{D}, throw {2 * e:.1f} mm, strap {L:.0f} x {w:.0f} x {t} mm",
        "dims": {"cam_d": D, "throw_mm": round(2 * e, 1), "handle_mm": round(handle, 0), "strap_l": round(L, 0),
                 "strap_w": round(w, 0), "strap_t": t, "a_mm": round(a, 1)},
        "calc": (f"cam Ø{D}, e {e:.1f} mm, handle {handle:.0f} mm, hand force {CAM_HAND_FORCE:.0f} N: "
                 f"Fcam = Q L / (e + mu (R + r)) = {f_cam:,.0f} N; at the part x 0.5 = {f:,.0f} N"),
        "strength": {"moment_nmm": round(m, 0), "stress_mpa": round(sig, 0), "allow_mpa": mat["allow_mpa"],
                     "ok": sig <= mat["allow_mpa"],
                     "text": f"strap bending {m:,.0f} N mm over {w:.0f} x {t} mm: {sig:.0f} MPa against "
                             f"{mat['allow_mpa']:.0f} MPa allowed"},
        "made_parts": [
            {"name": f"Eccentric cam Ø{D} with handle", "qty": 1,
             "size": f"Ø{D} x {0.6 * D:.0f} wide, eccentricity {e:.1f} mm, EN31 hardened 55-58 HRC",
             "mass_kg": round(math.pi * D * D / 4 * 0.6 * D * STEEL_DENSITY, 2), "hours": 1.5},
            {"name": "Cam strap with heel", "qty": 1, "size": f"{L:.0f} x {w:.0f} x {t} mm",
             "mass_kg": round(L * w * t * STEEL_DENSITY, 2), "hours": 1.5},
        ],
        "hardware": "Cam pivot pin, circlips, pivot bracket screws",
        "mass_kg": round(L * w * t * STEEL_DENSITY + math.pi * D * D / 4 * 0.6 * D * STEEL_DENSITY, 2),
    }


def _wedge(c, need, part, mat) -> Dict[str, Any]:
    _bx, _by, bz = part
    a = math.radians(WEDGE_ANGLE)
    phi = math.atan(WEDGE_MU)
    gain = 1.0 / (math.tan(a + phi) + math.tan(phi))
    last = None
    for d, torque in WEDGE_TORQUE.items():
        fs = torque / (K_NUT * d / 1000.0)
        f = fs * gain
        last = (d, torque, fs, f)
        if f >= need:
            break
    d, torque, fs, f = last
    h = min(float(c.get("z") if c.get("z") is not None else bz / 2) + 8.0, 40.0)
    w = 4.0 * d
    return {
        "force_n": round(f, 0), "made": True, "stud_d": d, "torque_nm": torque,
        "size": f"wedge (edge) clamp M{d}, wedge {w:.0f} wide x {h:.0f} high, {WEDGE_ANGLE:g} deg",
        "dims": {"wedge_w": round(w, 0), "wedge_h": round(h, 0), "angle_deg": WEDGE_ANGLE},
        "calc": (f"screw M{d} at {torque:g} N m: Fs = {fs:,.0f} N; wedge {WEDGE_ANGLE:g} deg, mu {WEDGE_MU}: "
                 f"F = Fs / (tan(a + phi) + tan phi) = {fs:,.0f} x {gain:.2f} = {f:,.0f} N sideways"),
        "strength": {"ok": True, "text": "wedge works in compression; no bending check needed"},
        "made_parts": [
            {"name": f"Wedge M{d}", "qty": 1, "size": f"{w:.0f} x {h:.0f} x {1.2 * w:.0f} mm, {WEDGE_ANGLE:g} deg, EN8 hardened",
             "mass_kg": round(w * h * 1.2 * w * STEEL_DENSITY * 0.5, 2), "hours": 1.0},
            {"name": f"Wedge back block M{d}", "qty": 1, "size": f"{w:.0f} x {h + 10:.0f} x 30 mm",
             "mass_kg": round(w * (h + 10) * 30 * STEEL_DENSITY, 2), "hours": 0.75},
        ],
        "hardware": f"SHCS M{d} 12.9 with spring",
        "mass_kg": round(w * h * 1.2 * w * STEEL_DENSITY * 0.5 + w * (h + 10) * 30 * STEEL_DENSITY, 2),
    }


def _toggle(c, need) -> Dict[str, Any]:
    style = c.get("toggle_style") or "vertical"
    if style not in TOGGLE_STYLES:
        style = "vertical"
    caps = TOGGLE_HOLDING[style]
    cap = next((h for h in caps if h * EXERTED_RATIO >= need), caps[-1])
    f = cap * EXERTED_RATIO
    label = {"vertical": "vertical hold-down", "horizontal": "horizontal hold-down", "push_pull": "push-pull"}[style]
    return {
        "force_n": round(f, 0), "made": False, "toggle_style": style, "holding_n": cap,
        "size": f"{label} toggle clamp, holding {cap:,} N",
        "calc": (f"catalogue holding capacity {cap:,} N; force it exerts when closed by hand is about "
                 f"{EXERTED_RATIO:.0%} of that = {f:,.0f} N"),
        "strength": {"ok": True, "text": "bought part; holding capacity from the catalogue"},
        "made_parts": [], "hardware": "", "mass_kg": 0.0,
    }


def size_manual(c: Dict[str, Any], need_each: float, part: Tuple[float, float, float],
                material: str = "EN8") -> Dict[str, Any]:
    """Size one manual clamp for the force it must give. Writes the result onto the clamp too."""
    mat = MATERIALS.get(material) or MATERIALS["EN8"]
    t = c.get("type")
    if t == "strap_clamp":
        r = _strap(c, need_each, part, mat)
    elif t == "screw_clamp":
        r = _screw(c, need_each, part, mat)
    elif t == "cam_clamp":
        r = _cam(c, need_each, part, mat)
    elif t == "wedge_clamp":
        r = _wedge(c, need_each, part, mat)
    else:
        r = _toggle(c, need_each)
    r["material"] = mat["note"] if r.get("made") else None
    for k in ("force_n", "size", "made", "stud_d", "cam_d", "dims", "stud_xy", "toggle_style", "holding_n",
              "calc", "strength", "made_parts", "hardware", "material", "torque_nm"):
        if k in r:
            c[k] = r[k]
    if r.get("side"):
        c["side"] = r["side"]
    return r


def made_parts_list(scheme: Dict[str, Any], stations: int) -> List[Dict[str, Any]]:
    """Every in-house part across the clamps, grouped by name and size, with quantity for all stations."""
    groups: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for c in scheme.get("clamps") or []:
        for p in c.get("made_parts") or []:
            key = (p["name"], p["size"])
            g = groups.setdefault(key, {**p, "qty": 0, "material": c.get("material"), "for": []})
            g["qty"] += int(p.get("qty") or 1) * stations
            g["for"].append(str(c.get("id")))
    return list(groups.values())
