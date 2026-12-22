"""Computable checks for a fixture scheme — the executable twin of fixture_rules.py.

WHY THIS EXISTS
---------------
fixture_rules.py holds Denplex's fixture engineering knowledge as prose, and that prose is
concatenated into the prompt of the AI concept generator. That makes every rule ADVISORY:
the generator can write "3-2-1 locating, pads widely spread" and nothing anywhere asks how
wide, how many, or whether two round pins were specified into two holes. A concept that
violates a rule reads exactly like one that obeys it.

This module closes that loop. The generator now has to emit a STRUCTURED scheme -- real
coordinates, real pin types, real forces -- and every rule that can be decided arithmetically
is decided here, against those numbers, before a concept is shown to anyone.

Each check names the rule it enforces so the prose and the code cannot drift apart. Where a
checklist item cannot be decided from the data given, it is reported NOT_CHECKED rather than
passed: a fixture review that silently skips an item is worse than no review, because it
looks like a clean bill of health.

SEVERITY
  ERROR       violates a [STD] rule. The concept must not go to a customer like this.
  WARN        judgement, shop-dependent, or a [SHOP]/[WEAK] rule. Report, do not block.
  NOT_CHECKED the inputs do not contain what the check needs. Never counts as a pass.

Coordinates are millimetres in the fixture's own frame, Z up, matching the CAD convention
used everywhere else in this repo.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

ERROR = "ERROR"
WARN = "WARN"
NOT_CHECKED = "NOT_CHECKED"
OK = "OK"


@dataclass
class Finding:
    severity: str
    rule: str           # which rule in fixture_rules.py this enforces
    message: str
    value: Optional[float] = None
    limit: Optional[float] = None
    refs: List[str] = field(default_factory=list)

    def as_dict(self) -> Dict[str, Any]:
        d = {"severity": self.severity, "rule": self.rule, "message": self.message}
        if self.value is not None:
            d["value"] = round(self.value, 3)
        if self.limit is not None:
            d["limit"] = round(self.limit, 3)
        if self.refs:
            d["refs"] = self.refs
        return d


# ------------------------------------------------------------------ geometry helpers

def _tri_area(p: Sequence[float], q: Sequence[float], r: Sequence[float]) -> float:
    return abs((q[0] - p[0]) * (r[1] - p[1]) - (r[0] - p[0]) * (q[1] - p[1])) / 2.0


def _point_in_hull_xy(pt: Sequence[float], poly: Sequence[Sequence[float]]) -> bool:
    """Ray cast in XY. `poly` must be ordered; for 3 points any order is convex."""
    if len(poly) < 3:
        return False
    x, y = pt[0], pt[1]
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i][0], poly[i][1]
        x2, y2 = poly[(i + 1) % n][0], poly[(i + 1) % n][1]
        if (y1 > y) != (y2 > y):
            xin = (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-12) + x1
            if x < xin:
                inside = not inside
    return inside


def _convex_hull_xy(pts: Sequence[Sequence[float]]) -> List[Tuple[float, float]]:
    p = sorted({(round(a[0], 6), round(a[1], 6)) for a in pts})
    if len(p) < 3:
        return [tuple(a) for a in p]

    def half(points):
        out: List[Tuple[float, float]] = []
        for pt in points:
            while len(out) >= 2:
                (x1, y1), (x2, y2) = out[-2], out[-1]
                if (x2 - x1) * (pt[1] - y1) - (y2 - y1) * (pt[0] - x1) <= 0:
                    out.pop()
                else:
                    break
            out.append(pt)
        return out

    return half(p)[:-1] + half(p[::-1])[:-1]


def _dist(a: Sequence[float], b: Sequence[float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


# ------------------------------------------------------------------ the checks

def check_locator_count(scheme: Dict[str, Any]) -> List[Finding]:
    """LOCATING: 3-2-1 -- six points, six DOF. A seventh fights the others.

    The rule has a real exception, and getting it wrong in either direction is a fault:
    extra points are only legitimate on a flexible part AND only if they are adjustable or
    spring-loaded. A fixed seventh point on a rigid part is an error; a fixed seventh on a
    flexible part is still an error, because it bends the part to the fixture.
    """
    out: List[Finding] = []
    locs = scheme.get("locators")
    if not locs:
        return [Finding(NOT_CHECKED, "LOCATING/3-2-1",
                        "no locators given, cannot check the 3-2-1 scheme")]

    fixed = [l for l in locs if not l.get("adjustable")]
    adjustable = [l for l in locs if l.get("adjustable")]
    by_datum = {}
    for l in fixed:
        by_datum.setdefault((l.get("datum") or "?").upper(), []).append(l)

    # A locator can stand for more than one contact point: a round pin in a hole stops two
    # translations, so the generator sends it with points=2. Without the field it counts as one,
    # as before.
    def _pts(ls):
        return sum(int(l.get("points") or 1) for l in ls)

    n_fixed = _pts(fixed)
    if n_fixed > 6:
        out.append(Finding(
            ERROR, "LOCATING/3-2-1",
            f"{n_fixed} fixed locators on a {'flexible' if scheme.get('part_flexible') else 'rigid'} "
            f"part. Six fixed points remove six degrees of freedom; a seventh fights the "
            f"others and which one wins depends on where the operator pushed. Extra support "
            f"must be ADJUSTABLE or spring-loaded, set after the part is seated.",
            value=n_fixed, limit=6,
            refs=[l.get("id", "?") for l in fixed]))
    elif n_fixed < 6:
        out.append(Finding(
            WARN, "LOCATING/3-2-1",
            f"only {n_fixed} fixed locators; 3-2-1 needs six to fully constrain the part. "
            f"Say which degrees of freedom are intentionally left to the clamps.",
            value=n_fixed, limit=6))

    for datum, want in (("A", 3), ("B", 2), ("C", 1)):
        got = _pts(by_datum.get(datum, []))
        if got and got != want:
            out.append(Finding(
                ERROR if got > want else WARN, "LOCATING/3-2-1",
                f"datum {datum} has {got} fixed locators, 3-2-1 expects {want}.",
                value=got, limit=want,
                refs=[l.get("id", "?") for l in by_datum.get(datum, [])]))

    if adjustable and not scheme.get("part_flexible"):
        out.append(Finding(
            WARN, "LOCATING/3-2-1",
            f"{len(adjustable)} adjustable support(s) on a part not marked flexible. "
            f"Adjustable supports are for unsupported spans on thin or large parts; on a "
            f"rigid part they add setup time without adding location.",
            value=len(adjustable)))
    return out


def check_primary_spread(scheme: Dict[str, Any]) -> List[Finding]:
    """LOCATING: spread the 3 primary points as WIDE as the part allows.

    'Wide' is made measurable two ways, because each catches a different fault:
      - triangle area as a fraction of the part footprint (catches a cramped cluster)
      - whether the part's centre of mass falls INSIDE the triangle (catches a part that
        will rock even though the triangle is large)
    """
    out: List[Finding] = []
    prim = [l for l in scheme.get("locators", [])
            if (l.get("datum") or "").upper() == "A" and not l.get("adjustable")]
    if len(prim) != 3:
        return [Finding(NOT_CHECKED, "LOCATING/spread",
                        f"primary datum has {len(prim)} locators, need exactly 3 to measure spread")]

    pts = [l["pos"] for l in prim]
    area = _tri_area(*pts)
    bbox = scheme.get("part_bbox")
    if not bbox:
        out.append(Finding(NOT_CHECKED, "LOCATING/spread",
                           "no part_bbox, cannot compare the support triangle to the part"))
    else:
        foot = float(bbox[0]) * float(bbox[1])
        frac = area / foot if foot else 0.0
        # A triangle inscribed in a rectangle reaches 50% at best, so half of that -- 25% of
        # the footprint -- is a reasonable "properly spread" threshold, and 12% is cramped.
        if frac < 0.12:
            out.append(Finding(
                ERROR, "LOCATING/spread",
                f"primary support triangle is {area:,.0f} mm2, only {frac*100:.1f}% of the "
                f"{foot:,.0f} mm2 part footprint. A narrow triangle lets the part rock and "
                f"amplifies locating error by the ratio of part span to point spacing.",
                value=frac * 100, limit=12.0,
                refs=[l.get("id", "?") for l in prim]))
        elif frac < 0.25:
            out.append(Finding(
                WARN, "LOCATING/spread",
                f"primary support triangle covers {frac*100:.1f}% of the part footprint; "
                f"25% or more is a comfortable spread. Widen if the part allows.",
                value=frac * 100, limit=25.0,
                refs=[l.get("id", "?") for l in prim]))

    com = scheme.get("part_com")
    if com is None and bbox:
        com = (0.0, 0.0)          # bbox-centred part, the usual assumption
    if com is not None:
        if not _point_in_hull_xy(com, pts):
            out.append(Finding(
                ERROR, "LOCATING/spread",
                f"the part's centre of mass at ({com[0]:.1f}, {com[1]:.1f}) falls OUTSIDE the "
                f"primary support triangle. The part will rock on two points and tip toward "
                f"the unsupported side as soon as a cutter touches it.",
                refs=[l.get("id", "?") for l in prim]))
    return out


def check_pin_scheme(scheme: Dict[str, Any]) -> List[Finding]:
    """LOCATING: two round pins in two holes WILL bind. One round + one diamond."""
    pins = [l for l in scheme.get("locators", []) if l.get("type") in ("round_pin", "diamond_pin")]
    if not pins:
        return []
    rounds = [p for p in pins if p["type"] == "round_pin"]
    diamonds = [p for p in pins if p["type"] == "diamond_pin"]
    out: List[Finding] = []

    if len(rounds) >= 2:
        out.append(Finding(
            ERROR, "LOCATING/diamond-pin",
            f"{len(rounds)} round pins locating into part holes. Pin pitch and hole pitch can "
            f"never both be exact, so two round pins bind and the part will not load. Use ONE "
            f"round pin for position plus ONE DIAMOND pin for rotation.",
            value=len(rounds), limit=1,
            refs=[p.get("id", "?") for p in rounds]))

    if len(rounds) == 1 and len(diamonds) == 1:
        a, b = rounds[0], diamonds[0]
        relief = b.get("relief_axis")
        if relief is None:
            out.append(Finding(
                WARN, "LOCATING/diamond-pin",
                "diamond pin has no relief_axis given. The relief must lie ACROSS the line "
                "joining the two holes so the pin's full width bears perpendicular to it.",
                refs=[b.get("id", "?")]))
        else:
            # The relief should be parallel to the pin-to-pin line (material removed along
            # it), so the bearing width sits perpendicular. Compare directions.
            dx, dy = b["pos"][0] - a["pos"][0], b["pos"][1] - a["pos"][1]
            line = math.degrees(math.atan2(dy, dx)) % 180.0
            rel = float(relief) % 180.0
            err = min(abs(line - rel), 180 - abs(line - rel))
            if err > 15.0:
                out.append(Finding(
                    ERROR, "LOCATING/diamond-pin",
                    f"diamond pin relief is at {rel:.0f}deg but the line between the two holes "
                    f"runs at {line:.0f}deg ({err:.0f}deg out). Relieved on the wrong axis, the "
                    f"pin either binds like a round pin or gives up the rotation it exists to fix.",
                    value=err, limit=15.0,
                    refs=[a.get("id", "?"), b.get("id", "?")]))
    if len(diamonds) >= 2:
        out.append(Finding(
            WARN, "LOCATING/diamond-pin",
            f"{len(diamonds)} diamond pins. Two reliefs leave the part free to shift along "
            f"both relief directions; one round pin must fix position.",
            value=len(diamonds), limit=1,
            refs=[p.get("id", "?") for p in diamonds]))
    return out


def check_clamping_force(scheme: Dict[str, Any]) -> List[Finding]:
    """CLAMPING: F_clamp >= Sf * (F_cutting / mu) + F_vibration, with the numbers stated."""
    c = scheme.get("clamping") or {}
    need = ("f_cutting_n", "mu", "sf", "f_clamp_n")
    missing = [k for k in need if c.get(k) in (None, "")]
    if missing:
        return [Finding(NOT_CHECKED, "CLAMPING/force",
                        f"cannot verify clamping force: missing {', '.join(missing)}. "
                        f"A clamping recommendation without its arithmetic cannot be checked.")]

    sf, mu = float(c["sf"]), float(c["mu"])
    fc, fcl = float(c["f_cutting_n"]), float(c["f_clamp_n"])
    fvib = float(c.get("f_vibration_n") or 0.0)
    out: List[Finding] = []

    if mu <= 0:
        return [Finding(ERROR, "CLAMPING/force", "mu must be greater than zero", value=mu)]
    required = sf * (fc / mu) + fvib
    if fcl < required:
        out.append(Finding(
            ERROR, "CLAMPING/force",
            f"clamping force {fcl:,.0f} N is below the {required:,.0f} N required by "
            f"Sf x (F_cut / mu) + F_vib = {sf} x ({fc:,.0f} / {mu}) + {fvib:,.0f}. The part "
            f"will move under cut.",
            value=fcl, limit=required))
    if not (2.0 <= sf <= 3.5):
        out.append(Finding(
            WARN, "CLAMPING/force",
            f"safety factor {sf} is outside the usual 2.0-3.5 band. Use the high end for "
            f"interrupted cuts, roughing, or a part held by friction alone.",
            value=sf))
    if mu > 0.15 and c.get("coolant"):
        out.append(Finding(
            WARN, "CLAMPING/force",
            f"mu = {mu} assumed with coolant present. Dry clean steel on steel is about 0.15; "
            f"assume LESS where coolant or oil reaches the contact.",
            value=mu, limit=0.15))
    return out


def check_clamp_placement(scheme: Dict[str, Any]) -> List[Finding]:
    """CLAMPING: clamp against a locator, over solid support, not onto thin walls."""
    out: List[Finding] = []
    clamps = scheme.get("clamps") or []
    if not clamps:
        return [Finding(NOT_CHECKED, "CLAMPING/placement", "no clamps given")]

    # Anything solid under the part counts as support: locators, and work supports (adjustable
    # supports set after clamping), which the generator sends separately.
    supports = [l["pos"] for l in scheme.get("locators", []) if l.get("pos")]
    supports += [s["pos"] for s in (scheme.get("supports") or []) if s.get("pos")]
    reach = float(scheme.get("support_reach_mm") or 25.0)

    for cl in clamps:
        cid = cl.get("id", "?")
        pos = cl.get("pos")
        if not pos:
            out.append(Finding(NOT_CHECKED, "CLAMPING/placement",
                               f"clamp {cid} has no position", refs=[cid]))
            continue

        if supports:
            d = min(_dist(pos, s) for s in supports)
            if d > reach:
                out.append(Finding(
                    ERROR, "CLAMPING/placement",
                    f"clamp {cid} is {d:.0f} mm from the nearest support (limit {reach:.0f} mm). "
                    f"Clamping over an unsupported span bends the part; it machines straight "
                    f"and springs back bent when released. Put a rest pad or adjustable "
                    f"support directly beneath it.",
                    value=d, limit=reach, refs=[cid]))

        if cl.get("onto") in ("thin_wall", "finished_face", "weld_joint", "braze_joint"):
            out.append(Finding(
                ERROR, "CLAMPING/placement",
                f"clamp {cid} bears on a {cl['onto'].replace('_', ' ')}. Direct clamping force "
                f"into a rib, boss or flange instead; never onto a thin wall, a functional "
                f"surface, or an area to be joined.",
                refs=[cid]))

        if cl.get("direction_into_locator") is False:
            out.append(Finding(
                ERROR, "CLAMPING/placement",
                f"clamp {cid} does not push the part onto a locator. A clamp acting into free "
                f"space unseats the part it was meant to hold.",
                refs=[cid]))
        elif cl.get("direction_into_locator") is None:
            out.append(Finding(
                NOT_CHECKED, "CLAMPING/placement",
                f"clamp {cid}: not stated whether it pushes the part onto a locator.",
                refs=[cid]))
    return out


def check_poka_yoke(scheme: Dict[str, Any]) -> List[Finding]:
    """CHECKLIST 7: a symmetrical fixture WILL eventually be loaded backwards.

    Computable: if rotating the locator set 180 degrees about the part centre maps it onto
    itself, the part fits both ways round and nothing physical prevents the wrong one.
    """
    if scheme.get("poka_yoke"):
        return []
    locs = [l["pos"] for l in scheme.get("locators", []) if l.get("pos")]
    if len(locs) < 3:
        return [Finding(NOT_CHECKED, "CHECKLIST/7-poka-yoke",
                        "too few locators to test for symmetry")]

    cx = sum(p[0] for p in locs) / len(locs)
    cy = sum(p[1] for p in locs) / len(locs)
    tol = float(scheme.get("symmetry_tol_mm") or 1.0)
    rotated = [(2 * cx - p[0], 2 * cy - p[1]) for p in locs]
    matched = 0
    for r in rotated:
        if any(_dist(r, p) <= tol for p in locs):
            matched += 1
    if matched == len(locs):
        return [Finding(
            ERROR, "CHECKLIST/7-poka-yoke",
            "the locator set is symmetric under a 180deg rotation and no poka-yoke feature is "
            "declared, so the part can be loaded backwards and will still seat. Add a blocking "
            "pin or an asymmetric rest that fouls on the wrong orientation -- make the mistake "
            "impossible, not merely detectable.",
            value=matched, limit=len(locs) - 1)]
    return []


def check_wear_surfaces(scheme: Dict[str, Any]) -> List[Finding]:
    """MATERIALS: ALWAYS harden a surface the part rubs on every cycle."""
    out: List[Finding] = []
    for l in scheme.get("locators", []):
        lid = l.get("id", "?")
        hrc = l.get("hardness_hrc")
        if hrc is None:
            out.append(Finding(
                NOT_CHECKED, "MATERIALS/hardening",
                f"locator {lid} has no hardness stated. Every surface the part rubs on each "
                f"cycle must be hardened, or the wear shows up as drift in a dimension nobody "
                f"changed.", refs=[lid]))
        elif float(hrc) < 55:
            out.append(Finding(
                ERROR, "MATERIALS/hardening",
                f"locator {lid} at {hrc} HRC is too soft for a rubbing contact; rest pads and "
                f"pins run 55-62 HRC. Use a hardened replaceable insert if the plate itself "
                f"cannot be hardened.",
                value=float(hrc), limit=55.0, refs=[lid]))
        if l.get("replaceable") is False:
            out.append(Finding(
                WARN, "MATERIALS/replaceable",
                f"locator {lid} is integral to the plate. Design it as an insert -- a "
                f"replaceable wear part is cheaper than a fixture rebuild.", refs=[lid]))
    return out


def check_tolerances(scheme: Dict[str, Any]) -> List[Finding]:
    """TOLERANCES: fixture tolerance about 20-30% of the part tolerance (the 1:5 rule)."""
    pt = scheme.get("part_tol_mm")
    ft = scheme.get("fixture_tol_mm")
    if pt in (None, "") or ft in (None, ""):
        return [Finding(NOT_CHECKED, "TOLERANCES/1-to-5",
                        "part_tol_mm or fixture_tol_mm not given, cannot apply the 1:5 rule")]
    pt, ft = float(pt), float(ft)
    if pt <= 0:
        return [Finding(NOT_CHECKED, "TOLERANCES/1-to-5", "part tolerance must be positive")]
    ratio = ft / pt
    if ratio > 0.30:
        return [Finding(
            ERROR, "TOLERANCES/1-to-5",
            f"fixture tolerance {ft} mm is {ratio*100:.0f}% of the part tolerance {pt} mm. "
            f"The fixture must be tighter than the part it makes -- target 20-30%.",
            value=ratio * 100, limit=30.0)]
    if ratio < 0.10:
        return [Finding(
            WARN, "TOLERANCES/1-to-5",
            f"fixture tolerance {ft} mm is only {ratio*100:.0f}% of the part tolerance. "
            f"Tighter than about 20% adds cost and lead time without improving the part.",
            value=ratio * 100, limit=20.0)]
    return []


def check_stability_and_handling(scheme: Dict[str, Any]) -> List[Finding]:
    """CHECKLIST 13/14: centre of mass inside the footprint; mass a person can handle."""
    out: List[Finding] = []
    mass = scheme.get("fixture_mass_kg")
    if mass is None:
        out.append(Finding(NOT_CHECKED, "CHECKLIST/13-handling",
                           "fixture mass not given, cannot judge handling"))
    else:
        mass = float(mass)
        if mass > 25.0 and not scheme.get("lifting_point"):
            out.append(Finding(
                ERROR, "CHECKLIST/13-handling",
                f"fixture is {mass:.1f} kg with no lifting point declared. Above about 25 kg "
                f"it is a two-person or crane lift; add eye bolts or a designed lifting point.",
                value=mass, limit=25.0))
        elif mass > 25.0:
            out.append(Finding(
                WARN, "CHECKLIST/13-handling",
                f"fixture is {mass:.1f} kg -- confirm the operator and the machine table can "
                f"handle it, and that the lifting point is reachable when loaded.",
                value=mass, limit=25.0))

    com = scheme.get("fixture_com")
    foot = scheme.get("footprint")
    if com and foot:
        hull = _convex_hull_xy(foot)
        if not _point_in_hull_xy(com, hull):
            out.append(Finding(
                ERROR, "CHECKLIST/14-stability",
                f"fixture centre of mass ({com[0]:.0f}, {com[1]:.0f}) lies outside its "
                f"footprint -- it will not sit stable without being clamped down."))
    return out


def check_heat_constraint(scheme: Dict[str, Any]) -> List[Finding]:
    """CHECKLIST 8: over-constraint under heat. Locate one end, let the rest float."""
    if (scheme.get("process") or "").lower() not in ("brazing", "welding", "soldering"):
        return []
    fixed = [l for l in scheme.get("locators", []) if not l.get("floating")]
    if len(fixed) > 3:
        return [Finding(
            ERROR, "CHECKLIST/8-heat",
            f"{len(fixed)} fully constrained locators on a {scheme['process']} fixture. The "
            f"part grows as it heats; constrain one end and let the rest float, or the part "
            f"or the fixture will buckle.",
            value=len(fixed), limit=3,
            refs=[l.get("id", "?") for l in fixed])]
    return []


# ------------------------------------------------------------------ runner

ALL_CHECKS = (
    check_locator_count,
    check_primary_spread,
    check_pin_scheme,
    check_clamping_force,
    check_clamp_placement,
    check_poka_yoke,
    check_wear_surfaces,
    check_tolerances,
    check_stability_and_handling,
    check_heat_constraint,
)


def review(scheme: Dict[str, Any]) -> Dict[str, Any]:
    """Run every check. Returns findings plus an overall verdict.

    The verdict deliberately distinguishes "nothing wrong was found" from "everything was
    checked". A scheme with no errors but three NOT_CHECKED items has not been reviewed, and
    saying OK there would be the single most misleading thing this module could do.
    """
    findings: List[Finding] = []
    for fn in ALL_CHECKS:
        try:
            findings.extend(fn(scheme) or [])
        except Exception as e:  # a broken check must not look like a pass
            findings.append(Finding(
                NOT_CHECKED, getattr(fn, "__name__", "check"),
                f"check did not run: {type(e).__name__}: {e}"))

    errors = [f for f in findings if f.severity == ERROR]
    warns = [f for f in findings if f.severity == WARN]
    unchecked = [f for f in findings if f.severity == NOT_CHECKED]

    if errors:
        verdict = "FAILED"
    elif unchecked:
        verdict = "NOT FULLY CHECKED"
    else:
        verdict = "OK"

    return {
        "verdict": verdict,
        "counts": {"error": len(errors), "warn": len(warns), "not_checked": len(unchecked)},
        "findings": [f.as_dict() for f in findings],
        "checks_run": len(ALL_CHECKS),
    }
