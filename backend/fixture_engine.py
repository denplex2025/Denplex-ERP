"""
AI fixture generator v2: the engineering half.

WHY THIS WAS REBUILT
--------------------
The first generator produced poor concepts for three reasons, all fixed here:
  1. Its prompt opened with Denplex's tube-BRAZING house style (base plate + V-cradle posts) and
     applied it to every part. Here each operation gets its own knowledge pack; brazing keeps the
     house style, a milled casting gets machining rules.
  2. It only knew the part's outside size, so it guessed datums. Here the CAD service reads the
     STEP part's real faces and holes, the engineer confirms datums A/B/C, and the part is turned
     onto those datums before the AI sees a single coordinate.
  3. Nothing checked its answer. Here the answer must be a STRUCTURED scheme (coordinates, types,
     which hole each pin goes in), the arithmetic (cutting force, clamp force, cylinder bore) is
     done in code, fixture_checks.py reviews it, and any hard error goes back to the AI once to
     fix BEFORE a person sees the result.

Neel's requirement (Dec 2026): right the first time, two or three tries at most, because each AI
run costs money. So:
  - readiness() blocks the AI call until every input that decides the design is given.
  - generate() makes ONE design call, plus at most ONE fix call if the checks find hard errors.
  - Edits typed into the scheme table rebuild the model with NO AI call.
  - A revision in words sends only the current scheme and the request (no pictures), so it is
    a fraction of the first call's cost.

Nothing here touches the database or the web; server.py does that.
Coordinates: the PART frame from the CAD service, after orientation. Datum A (primary) is the
part's underside at z = 0, datum B the front face at y = 0, X along the part, Z up, millimetres.
"""
from __future__ import annotations

import json
import logging
import math
import os
from typing import Any, Dict, List, Optional, Tuple

import fixture_manual as fm
from fixture_checks import ERROR, NOT_CHECKED, OK, WARN, Finding, review

try:
    from fixture_rules import FIXTURE_DESIGN_RULES
except Exception:  # pragma: no cover
    FIXTURE_DESIGN_RULES = ""

# ----------------------------------------------------------------------------- model settings

FIXTURE_MODEL = os.environ.get("FIXTURE_MODEL", "claude-opus-5-5")
FIXTURE_EFFORT = os.environ.get("FIXTURE_EFFORT", "high")
# Streaming, so a high ceiling is safe; thinking counts toward it, and a big part (many tubes or holes)
# can need far more than a small one. Cut off answers are billed and useless, so leave room.
MAX_TOKENS = int(os.environ.get("FIXTURE_MAX_TOKENS", "64000"))
FALLBACK_BETA = "server-side-fallback-2026-07-01"
_FALLBACK_MODELS = ("claude-opus-5-6", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-6",
                    "claude-sonnet-5-5", "claude-fable-5-1", "claude-fable-5-2")
PRICE_PER_MTOK = {
    "claude-opus-5-6": (4.0, 20.0), "claude-opus-5-5": (4.0, 20.0), "claude-opus-5": (5.0, 25.0),
    "claude-sonnet-5-6": (2.0, 10.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-sonnet-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50), "claude-fable-5-2": (8.0, 40.0), "claude-opus-4-8": (5.0, 25.0),
    "claude-sonnet-4-5": (3.0, 15.0),
}

OPERATIONS = ["milling", "drilling", "turning", "grinding", "welding", "brazing", "assembly",
              "inspection", "leak_test"]
MACHINING_OPS = {"milling", "drilling", "turning", "grinding"}
HEAT_OPS = {"brazing", "welding"}
CLAMPING_TYPES = ["manual", "hydraulic", "pneumatic"]
LOCATOR_TYPES = ["rest_pad", "round_pin", "diamond_pin", "side_stop", "v_block", "cradle_post", "comb_bar",
                 "finger_plate", "finger_l"]
LASER_TYPES = ("finger_plate", "finger_l")
SUPPORT_TYPES = ["work_support", "adjustable_screw", "spring_support"]
CLAMP_TYPES = ["swing_clamp", "strap_clamp", "toggle_clamp", "screw_clamp", "cam_clamp", "wedge_clamp",
               "push_cylinder"]
MAKE_OR_BUY = ["made", "bought", "either"]
FACES = ["-x", "+x", "-y", "+y"]
BEARS_ON = ["flange", "rib", "boss", "solid_wall", "thin_wall", "finished_face", "weld_joint",
            "braze_joint", "machined_datum"]

# ----------------------------------------------------------------------------- operation packs

PACK_MACHINING = """OPERATION PACK: MACHINING FIXTURE (VMC milling / drilling / boring)
- The cutting force must go INTO a locator, never into a clamp. Arrange side stops so the main
  cutting direction pushes the part onto them.
- Rest pads (datum A) sit under solid, flat, preferably pre-machined areas; never under a face
  that is machined in this setup.
- Locating pins go only into real holes that are already finished (reamed or bored) before this
  setup. Use ONE round pin plus ONE diamond pin; never a pin in a hole that is machined in this setup.
- Clamps press down over a rest pad or a work support (within about 20 mm), onto a flange, rib or
  boss. Keep every clamp, arm and cylinder clear of the machined faces and holes plus the tool radius,
  so the tool path is free. Swing clamps rotate clear for loading.
- Add a hydraulic or spring work support under any overhang or under the face being machined if it
  would deflect or chatter; it is set AFTER clamping, so it is not a locator.
- Chips and coolant must drain: leave gaps under the part, no pockets in the plate that trap swarf.
- Two or more stations per plate when the batch is large and the machine table allows it.
- Hydraulic: swing clamps / work supports at shop pressure (typically 50-70 bar from a power pack).
  Pneumatic: 6 bar shop air, larger bores, weaker clamps; use only for light cuts or drilling.
- Manual: in-house strap clamps on studs are the workhorse for heavy cuts at low batch; screw and
  wedge clamps push sideways onto side stops; toggle clamps are quick but exert little force, so
  keep them for drilling, light cuts and holding parts down for loading."""

PACK_TURNING = """OPERATION PACK: TURNING FIXTURE
- The fixture spins: it must be balanced (add a counterweight opposite heavy offsets) and every
  element kept inside the chuck/faceplate swing diameter.
- Locate from a bore or a finished diameter where possible; clamp axially toward the faceplate.
- No loose parts that can fly off; clamps must be positively retained."""

PACK_WELDING = """OPERATION PACK: WELDING FIXTURE
- Every joint must stay reachable by the torch and gun from the welder's side; no clamp on or
  within 15 mm of a weld seam.
- Heat makes the part grow: locate from one datum end and let the rest float (slotted or spring
  locators); do not over-constrain.
- Use copper or stainless contact near joints so spatter does not weld the part to the fixture;
  allow for spatter cleaning.
- Quick-acting toggle clamps are normal; the clamp holds parts for tacking, it does not resist a
  cutting force."""

PACK_BRAZING = """OPERATION PACK: BRAZING FIXTURE (Denplex house style, from real Denplex fixtures such as the
D-header assembly fixture A16387NVUK)
- CONSTRUCTION, the usual Denplex layout: a flat MS base plate (about 12-20 mm) with rectangular
  lightening cutouts and a part-number tag plate; cradle_post elements (VMC-machined blocks with a
  U or V slot on top) under the tubes at straights and nodes; for parts with several parallel tubes
  or passes, two pillars at the ends carrying a comb_bar across the top whose slots hold each tube
  in its place. Most Denplex brazing fixtures are this same concept: only the tube sizes, positions
  and the shape change, so reuse it and change only what the part needs.
- No clamps are normally needed: the part sits in the cradles by its own weight and the comb bar
  keeps the tubes apart. Add a clamp only if the part would lift or roll.
- Keep every BRAZE JOINT in free air so the torch reaches all sides; never put a post, slot or
  clamp on or within 15 mm of a joint.
- Allow thermal expansion: the slots are open (U shaped), so the tubes can slide along their axis.
  Mark cradle_post and comb_bar elements floating=true except the one that fixes the datum end.
- Keep it light and low-cost: few machined parts, standard fasteners, dowelled posts.
- Denplex's usual way now is laser-cut: a 10 mm MS base with most of it cut away and a separate
  slotted finger plate (finger_plate) for each place a tube is held, tabbed into the base. For a main
  pipe with child tubes the ERP lays this out itself; keep finger_plate and finger_l elements as given."""

PACK_ASSEMBLY = """OPERATION PACK: ASSEMBLY FIXTURE
- Locate every component from the same datums the drawing uses for the assembled dimension.
- Give the operator a clear, one-direction loading sequence; parts drop in, then clamp.
- Poka-yoke: a wrong part or wrong orientation must not seat at all.
- Leave access for the tool that joins the parts (press, screwdriver, rivet gun) and for removing
  the finished assembly without lifting over clamps."""

PACK_INSPECTION = """OPERATION PACK: INSPECTION / CHECKING / LEAK-TEST FIXTURE
- Locate EXACTLY as the drawing's datum reference frame A|B|C says; the fixture IS the datum system.
- Light, repeatable clamping that does not distort the part; never clamp near a gauged feature.
- Gauge points (go/no-go pins, dial indicator seats, CMM access) placed on the features to check.
- Leak test: seal faces with O-rings or pads sized to the port, clamp force from seal compression
  plus test pressure x sealed area; keep every sealed port reachable."""

PACKS = {"milling": PACK_MACHINING, "drilling": PACK_MACHINING, "grinding": PACK_MACHINING,
         "turning": PACK_TURNING, "welding": PACK_WELDING, "brazing": PACK_BRAZING,
         "assembly": PACK_ASSEMBLY, "inspection": PACK_INSPECTION, "leak_test": PACK_INSPECTION}

# ----------------------------------------------------------------------------- the answer's shape

# No union types ("type": [x, "null"]) anywhere: the API compiles the schema into a grammar and
# union types make that grammar grow fast, so a schema full of them is refused as too complex.
# "Not used" is "" for text and 0 for numbers instead, turned back into None by clean_blanks().
NUM = {"type": "number"}
STR = {"type": "string"}


def _obj(props: Dict[str, Any]) -> Dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(props.keys()),
            "additionalProperties": False}


def _enum(values: List[str], nullable: bool = False) -> Dict[str, Any]:
    if nullable:
        return {"type": "string", "enum": values + [""]}
    return {"type": "string", "enum": values}


SCHEME_SCHEMA = _obj({
    "fixture_type": {"type": "string"},
    "summary": {"type": "string"},
    "stations": {"type": "integer"},
    "plate": _obj({"material": {"type": "string"}, "thickness_mm": {"type": "number"},
                   "lightening_cutouts": {"type": "boolean"}, "tag_plate": {"type": "boolean"}}),
    "pad_height_mm": {"type": "number"},
    "locators": {"type": "array", "items": _obj({
        "id": {"type": "string"},
        "datum": _enum(["A", "B", "C"]),
        "type": _enum(LOCATOR_TYPES),
        "x": {"type": "number"}, "y": {"type": "number"},
        "dia_mm": NUM,
        "hole_id": STR,
        "face": _enum(FACES, nullable=True),
        "length_mm": NUM,
        "z": NUM,
        "axis": _enum(["x", "y"], nullable=True),
        "slots": {"type": "array", "items": {"type": "number"}},
        "floating": {"type": "boolean"},
        "reason": {"type": "string"},
    })},
    "supports": {"type": "array", "items": _obj({
        "id": {"type": "string"},
        "type": _enum(SUPPORT_TYPES),
        "x": {"type": "number"}, "y": {"type": "number"},
        "dia_mm": NUM,
        "reason": {"type": "string"},
    })},
    "clamps": {"type": "array", "items": _obj({
        "id": {"type": "string"},
        "type": _enum(CLAMP_TYPES),
        "toggle_style": _enum(["vertical", "horizontal", "push_pull"], nullable=True),
        "x": {"type": "number"}, "y": {"type": "number"},
        "z": {"type": "number"},
        "face": _enum(FACES, nullable=True),
        "side": _enum(FACES, nullable=True),
        "pushes_onto": {"type": "string"},
        "bears_on": _enum(BEARS_ON),
        "reason": {"type": "string"},
    })},
    "poka_yoke": {"type": "string"},
    "cutting": _obj({
        "kind": _enum(["face_mill", "end_mill", "drill", "bore", "tap", "turn", "none"]),
        "tool_dia_mm": NUM, "ap_mm": NUM, "ae_mm": NUM, "fz_mm": NUM, "teeth": {"type": "integer"},
        "main_force_direction": _enum(["-x", "+x", "-y", "+y", "-z"], nullable=True),
    }),
    "access_notes": {"type": "array", "items": {"type": "string"}},
    "risks": {"type": "array", "items": {"type": "string"}},
    "inspection_points": {"type": "array", "items": {"type": "string"}},
    "operator_steps": {"type": "array", "items": {"type": "string"}},
    "assumptions": {"type": "array", "items": {"type": "string"}},
    "open_questions": {"type": "array", "items": {"type": "string"}},
})

SYSTEM = (
    "You are a senior jig and fixture design engineer at Denplex Engineering Company, a precision "
    "machining and jigs & fixtures maker in Gujarat, India. You design PRACTICAL production fixtures "
    "an Indian SME toolroom can build: standard bought-out elements (rest pads, round and diamond "
    "pins, swing clamps, toggle clamps, work supports, hydraulic and pneumatic cylinders) and "
    "non-standard parts Denplex machines itself (strap clamps with heel blocks, screw clamp brackets, "
    "cam clamps, wedge clamps, side stops, V-blocks) on a machined sub-plate.\n\n"
    "You get the part's real geometry: its flat faces and holes, measured from the customer's 3D "
    "model, already turned so datum A faces down (-Z, the face it sits on), datum B faces the front "
    "(-Y), and the part fills the box from (0,0,0) to its size. Every coordinate you give is "
    "in THAT part frame, in millimetres, and will be built exactly as you give it, so place every "
    "element on a real face or in a real hole from the lists. Never invent a hole.\n\n"
    "Your scheme is checked by code after you answer: 3-2-1 point count (a round pin in a hole counts "
    "as two points), spread of the three A pads (they must enclose the part's centre and cover at "
    "least a quarter of the footprint), one round plus one diamond pin, each clamp within 20 mm of a "
    "pad or support beneath it, clamps clear of machined areas plus the tool radius, poka-yoke, and the "
    "clamping force. The ERP sizes the cylinders and works out the force itself from your clamp count "
    "and the cutting data, so choose enough clamps and say which locator each one pushes onto.\n\n"
    "Rules for the elements:\n"
    "- rest_pad: datum A, under the part at (x, y). Must be inside the datum A face.\n"
    "- round_pin / diamond_pin: in a hole that is NOT machined in this setup; give hole_id; x, y = that "
    "hole's centre. The round pin is datum B, the diamond pin datum C.\n"
    "- side_stop: bears on a side face; 'face' says which way that face looks (-y for datum B, -x or +x "
    "for C); x, y = the contact point on that face, taken from the faces list; use when no hole pair exists.\n"
    "- v_block: cradles round or tubular parts; x, y = its centre under the part.\n"
    "- work_support: under the part, set after clamping, against deflection or chatter.\n"
    "- cradle_post: a block with a U slot on top that a tube or round part rests in (brazing, welding). "
    "x, y = a point on the tube's axis; z = the height of that axis above the part's underside; dia_mm = "
    "the tube's outside diameter (from the bosses list); axis = the direction the tube runs (x or y).\n"
    "- comb_bar: a bar held by a pillar at each end, running across above the part, with slots that keep "
    "several parallel tubes in place. x, y = the bar's middle; axis = the direction the bar runs; "
    "length_mm = its length; z = the height of its underside above the part's underside (the top of the "
    "tubes); dia_mm = the tube diameter; slots = each slot's position along the bar from its middle, "
    "in mm (one per tube it holds). Every other element gives slots as [].\n"
    "- Clamps: x, y = the contact point on the part; z = the height of the face clamped on (from the "
    "faces list, for example a flange top); pushes_onto = the id of the locator it pushes the part onto. "
    "push_cylinder: face = the side face it pushes on; it pushes the part onto the opposite side stop.\n"
    "- side on top clamps: which side of the part the clamp body stands (leave "" to let the ERP pick).\n"
    "Clamp types (the ERP sizes each one, its stud, bracket or cam, and checks its strength):\n"
    "- swing_clamp: hydraulic or pneumatic only, presses down.\n"
    "- strap_clamp: MADE in-house. Strap on a stud with flange nut, heel block behind; presses down on a "
    "flange or top face. Gives 6-16 kN by hand; the choice for heavy milling with manual clamping.\n"
    "- screw_clamp: MADE in-house. Bracket with hand screw and swivel pad. face "" = presses down from "
    "an arm over the part; face set = pushes sideways on that face onto the opposite side stop.\n"
    "- cam_clamp: MADE in-house. Strap closed by an eccentric cam lever; quick, about 2 kN; light cuts, "
    "drilling, assembly.\n"
    "- wedge_clamp: MADE in-house. Low-profile edge clamp pushing sideways on 'face' onto the opposite side "
    "stop; high force, nothing above the part, good when the top is machined all over.\n"
    "- toggle_clamp: BOUGHT. toggle_style vertical or horizontal presses down; push_pull pushes on 'face'. "
    "A toggle clamp exerts only about a third of its catalogue holding capacity, under 1.7 kN; use it for "
    "welding, assembly, inspection and drilling, not for heavy milling.\n"
    "- push_cylinder: hydraulic or pneumatic side pusher on 'face'.\n"
    "With MANUAL clamping use only strap, screw, cam, wedge and toggle clamps. Follow the engineer's "
    "make-or-buy choice in THE JOB.\n"
    "For any value that does not apply, give \"\" for text and 0 for numbers.\n"
    "SIMPLE FIRST: an experienced toolroom foreman's simple, practical answer is often the best one. "
    "Prefer plain made parts (blocks, posts, slotted bars, a strap and stud) and gravity over elaborate "
    "mechanisms; use bought or hydraulic elements only where the force, the batch or accuracy needs them. "
    "When the engineer gives reference photos of Denplex fixtures, follow that concept and change only "
    "what this part needs.\n"
    "Keep the design as simple as the job allows: fewest elements that locate and hold correctly. "
    "Give a reason for each element in a few words. In open_questions list anything the engineer "
    "should confirm; never hide an assumption.\n\n"
) + FIXTURE_DESIGN_RULES


# ----------------------------------------------------------------------------- inputs

def _f(v, default=None):
    try:
        if v in (None, ""):
            return default
        return float(v)
    except Exception:
        return default


def readiness(inp: Dict[str, Any], features: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """What is still missing before the AI may design. Blocking items keep the button off.

    Asking up front is cheaper than a revision: every item here, if guessed wrong, would cost a
    second AI run.
    """
    missing: List[str] = []
    warnings: List[str] = []
    op = (inp.get("operation") or "").lower()
    has_step = bool(features and features.get("faces"))
    if not has_step:
        if not inp.get("has_drawing"):
            missing.append("Upload the part's 3D model (STEP), or a drawing with the part's size typed in.")
        else:
            dims = inp.get("part_size_mm") or {}
            if not all(_f(dims.get(k)) for k in ("x", "y", "z")):
                missing.append("Type the part's length, width and height: there is no 3D model to measure.")
            warnings.append("With no 3D model the fixture is built around a box of the part's size, and pins "
                            "go where the drawing shows holes. A STEP file gives a far better first concept.")
    if op not in OPERATIONS:
        missing.append("Choose the operation the fixture is for.")
    if not (inp.get("material") or "").strip():
        missing.append("Enter the part material (for example EN8, SS304, FG260, Al 6061).")
    if (inp.get("clamping") or "") not in CLAMPING_TYPES:
        missing.append("Choose manual, hydraulic or pneumatic clamping.")
    if op in MACHINING_OPS and not inp.get("machine_id"):
        warnings.append("No machine chosen, so the plate is kept to a typical VMC table and the machine fit "
                        "is not checked.")
    if has_step:
        d = inp.get("datums") or {}
        sd = (features or {}).get("suggested_datums") or {}
        tubes = (features or {}).get("tubes") if op in HEAT_OPS else None
        if tubes and not d.get("a"):
            pass                      # a pipe with child tubes is laid out from the part itself
        elif not d.get("a") and not sd.get("a"):
            warnings.append("The part has no big flat face to sit on, so the AI decides how it sits. Check it "
                            "on the 3D model and correct it if needed.")
        if op in MACHINING_OPS:
            mf = inp.get("machined_faces") or []
            mh = inp.get("machined_holes") or []
            if not mf and not mh and not (inp.get("machined_text") or "").strip():
                missing.append("Say in a few words what gets machined in this setup, so nothing is put in the "
                               "tool's way.")
    elif op in MACHINING_OPS and not (inp.get("machined_text") or "").strip():
        missing.append("Say what gets machined in this setup.")
    if not _f(inp.get("batch_qty")):
        missing.append("Enter the batch size (parts per month or per order).")
    if (inp.get("clamping") == "hydraulic" and not _f(inp.get("pressure_bar"))) or \
            (inp.get("clamping") == "pneumatic" and not _f(inp.get("pressure_bar"))):
        missing.append("Enter the shop pressure for the clamps (bar).")
    if not _f(inp.get("part_tol_mm")):
        warnings.append("The tightest part tolerance is not given, so fixture accuracy can't be checked.")
    t = (features or {}).get("tubes") if op in HEAT_OPS else None
    plan = "tube_template" if (t and not (inp.get("datums") or {}).get("a") and not inp.get("use_ai")) else "ai"
    return {"ready": not missing, "missing": missing, "warnings": warnings, "plan": plan,
            "tubes": ({"main_od": t.get("main_od"), "children": len(t.get("children") or []),
                       "legs": len(t.get("legs") or []),
                       "angle": tube_angle_choice(t, inp, (features or {}).get("bbox_mm"))} if t else None)}


def features_text(feat: Dict[str, Any], inp: Dict[str, Any]) -> str:
    """The part as the AI sees it: size, faces and holes in the oriented part frame."""
    if not feat or not feat.get("faces"):
        d = inp.get("part_size_mm") or {}
        return (f"No 3D model. Part size from the drawing: {d.get('x')} x {d.get('y')} x {d.get('z')} mm "
                f"(X x Y x Z). Read hole positions from the drawing; give them in this frame.")
    bb = feat["bbox_mm"]
    mf = set(inp.get("machined_faces") or [])
    mh = set(inp.get("machined_holes") or [])
    lines = [f"Part size after orientation: {bb['x']} x {bb['y']} x {bb['z']} mm (X x Y x Z)."]
    if feat.get("volume_cm3"):
        lines.append(f"Volume {feat['volume_cm3']} cm3.")
    lines.append("FLAT FACES (id | faces | centre x,y,z | extent x,y,z | area mm2 | machined in this setup):")
    for f in feat.get("faces") or []:
        lines.append(f"  {f['id']} | {f.get('label')} | {f['center']} | {f['extent']} | {f['area_mm2']} | "
                     f"{'YES' if f['id'] in mf else 'no'}")
    lines.append("HOLES AND BOSSES (id | kind | dia mm | axis | centre x,y,z | length | through | machined in this setup):")
    for h in feat.get("holes") or []:
        lines.append(f"  {h['id']} | {h['kind']} | {h['diameter_mm']} | {h['axis']} | {h['center']} | "
                     f"{h['length_mm']} | {'through' if h['through'] else 'blind'} | {'YES' if h['id'] in mh else 'no'}")
    d = inp.get("datums") or {}
    lines.append(f"Datums confirmed by the engineer: A = {d.get('a')} (faces down, -Z), B = {d.get('b')} "
                 f"(faces the front, -Y), C = {d.get('c') or 'not set: choose a face or the second pin hole'}. "
                 f"Their positions are in the faces list.")
    return "\n".join(lines)


def job_text(inp: Dict[str, Any], machine: Optional[Dict[str, Any]]) -> str:
    m = machine or {}
    mline = ("not chosen: the fixture may be used on Denplex's machines or by an outside shop, so keep it "
             "suitable for a typical VMC table (about 1000 x 500 mm) or the workbench")
    if m:
        mline = (f"{m.get('name')} ({m.get('machine_type') or ''}), travel X {m.get('travel_x_mm') or '?'} "
                 f"Y {m.get('travel_y_mm') or '?'} Z {m.get('travel_z_mm') or '?'} mm, axes {m.get('axes') or '?'}"
                 + (f", rotary/trunnion {m.get('rotary_table_model') or ''} dia {m.get('rotary_table_dia_mm')} mm"
                    if _f(m.get("rotary_table_dia_mm")) else ""))
    return "\n".join([
        f"Part: {inp.get('part_name') or 'unnamed'}; customer: {inp.get('customer') or 'not given'}.",
        f"Material: {inp.get('material')}.",
        f"Operation: {inp.get('operation')}. What is machined/done in this setup: {inp.get('machined_text') or 'see the ticked faces and holes'}.",
        f"Machine: {mline}.",
        f"Clamping: {inp.get('clamping')}" + (f" at {inp.get('pressure_bar')} bar" if inp.get("pressure_bar") else "") + "."
        + ({"made": " Clamps: make them in-house (strap, screw, cam or wedge clamps); no bought toggle clamps.",
            "bought": " Clamps: use bought toggle clamps where their force is enough; make in-house only where it is not.",
            "either": " Clamps: choose made-in-house or bought toggle clamps, whichever suits the force and loading."}
           .get(inp.get("make_or_buy") or "either", "") if (inp.get("clamping") or "manual") == "manual" else ""),
        f"Batch: {inp.get('batch_qty')} ; parts per load wanted: {inp.get('stations') or 'decide (1 if unsure)'}.",
        f"Thin or flexible part: {'yes' if inp.get('part_flexible') else 'no'}.",
        f"Reference photos of similar Denplex fixtures attached: {inp.get('reference_count') or 0}.",
        f"Tightest part tolerance: {inp.get('part_tol_mm') or 'not given'} mm.",
        f"Cutting data from the engineer: tool dia {inp.get('tool_dia_mm') or 'choose'} mm, depth of cut "
        f"{inp.get('ap_mm') or 'choose'} mm.",
        f"Notes: {inp.get('notes') or 'none'}.",
    ])


# ----------------------------------------------------------------------------- arithmetic

MATERIALS = [  # (keywords, kc1.1 N/mm2, mc) -- specific cutting force, typical values
    (("uhmw", "nylon", "delrin", "pom", "ptfe", "plastic", "pe ", "pvc", "acetal"), 200.0, 0.20),
    (("al", "alum", "6061", "6082", "7075"), 700.0, 0.25),
    (("brass", "bronze"), 780.0, 0.18),
    (("copper", "cu"), 1000.0, 0.20),
    (("fg", "grey", "gray", "ci", "cast iron"), 1100.0, 0.28),
    (("sg", "ductile"), 1400.0, 0.25),
    (("ss", "stainless", "304", "316", "410"), 2100.0, 0.21),
    (("d2", "h13", "tool steel", "hss", "hardened"), 2300.0, 0.25),
    (("en24", "en19", "en36", "4140", "4340", "alloy"), 2000.0, 0.25),
    (("ms", "mild", "en8", "en9", "c45", "steel", "en1a", "is2062", "sae"), 1700.0, 0.25),
]


def material_kc(material: str) -> Tuple[float, float, str]:
    m = f" {(material or '').lower()} "
    for keys, kc, mc in MATERIALS:
        for k in keys:
            if (f" {k}" in m) or (k in m and len(k) > 3):
                return kc, mc, k.strip()
    return 1700.0, 0.25, "steel (assumed)"


def cutting_force(inp: Dict[str, Any], scheme: Dict[str, Any], part_size: Tuple[float, float, float]) -> Dict[str, Any]:
    """Estimated cutting force in N, with every number used, so an engineer can check it."""
    op = (inp.get("operation") or "").lower()
    cut = scheme.get("cutting") or {}
    kc11, mc, mat = material_kc(inp.get("material") or "")
    if op not in MACHINING_OPS:
        return {"force_n": 0.0, "method": f"no cutting load ({op}); clamps hold the part for handling only",
                "kc11": kc11, "mc": mc, "material_class": mat}
    kind = cut.get("kind") or ("drill" if op == "drilling" else "face_mill")
    D = _f(inp.get("tool_dia_mm")) or _f(cut.get("tool_dia_mm")) or min(80.0, max(10.0, 0.6 * min(part_size[0], part_size[1])))
    if kind in ("drill", "tap"):
        f = _f(cut.get("fz_mm")) or 0.15                           # feed per rev
        kr = math.radians(59.0)
        h = f / 2 * math.sin(kr)
        kc = kc11 * h ** (-mc)
        F = 0.5 * kc * (D / 2) * f * math.sin(kr) * 2              # thrust, both lips
        return {"force_n": round(F, 0), "method": "drilling thrust",
                "detail": f"D {D:.0f} mm, feed {f} mm/rev, kc {kc:.0f} N/mm2",
                "kc11": kc11, "mc": mc, "material_class": mat}
    ap = _f(inp.get("ap_mm")) or _f(cut.get("ap_mm")) or 2.0
    ae = _f(cut.get("ae_mm")) or 0.7 * D
    ae = min(ae, D)
    fz = _f(cut.get("fz_mm")) or 0.12
    z = int(cut.get("teeth") or (5 if D >= 50 else 4))
    phi = 2 * math.asin(min(1.0, ae / D))                          # engagement angle, centred cut
    hm = fz * (2 * (ae / D)) / phi if phi > 0 else fz              # mean chip thickness
    hm = max(hm, 0.02)
    kc = kc11 * hm ** (-mc)
    zc = max(1.0, z * phi / (2 * math.pi))                         # teeth in cut
    Fc = kc * ap * hm * zc
    F = 1.3 * Fc                                                   # tangential + feed force resultant
    return {"force_n": round(F, 0), "method": "milling, Kienzle",
            "detail": f"D {D:.0f} mm, ap {ap} mm, ae {ae:.0f} mm, fz {fz} mm, {z} teeth, kc {kc:.0f} N/mm2",
            "kc11": kc11, "mc": mc, "material_class": mat}


HYD_BORES = [16, 20, 25, 32, 40, 50, 63]
PNEU_BORES = [20, 25, 32, 40, 50, 63, 80, 100, 125]


def size_clamps(inp: Dict[str, Any], scheme: Dict[str, Any], cut: Dict[str, Any],
                part_mass_kg: float, part_size: Optional[Tuple[float, float, float]] = None) -> Dict[str, Any]:
    """Total clamping force needed (the rules-file inequality) and a bore or size for each clamp."""
    op = (inp.get("operation") or "").lower()
    coolant = op in MACHINING_OPS
    mu = 0.12 if coolant else 0.15
    sf = 2.5
    fc = float(cut.get("force_n") or 0)
    fvib = round(max(200.0, 0.1 * fc), 0) if fc else 0.0
    clamps = scheme.get("clamps") or []
    if fc:
        need = sf * (fc / mu) + fvib
    elif not clamps:
        need = 0.0                       # no cut and no clamps: held by gravity in its cradles
    else:
        need = max(300.0, part_mass_kg * 9.81 * 4)
    n = max(1, len(clamps))          # the scheme describes ONE station; each station has its own set
    each = need / n
    ctype = inp.get("clamping") or "manual"
    p = _f(inp.get("pressure_bar")) or (70.0 if ctype == "hydraulic" else 6.0)
    total = 0.0
    for c in clamps:
        eff = 0.9 if c.get("type") == "push_cylinder" else 0.8
        if c.get("type") in fm.MADE_TYPES or c.get("type") == "toggle_clamp":
            fm.size_manual(c, each, part_size or (100.0, 100.0, 50.0), inp.get("made_material") or "EN8")
        elif ctype in ("hydraulic", "pneumatic"):
            bores = HYD_BORES if ctype == "hydraulic" else PNEU_BORES
            pick = None
            for b in bores:
                f = p * 0.1 * math.pi * b * b / 4 * eff
                if f >= each:
                    pick = (b, f)
                    break
            if not pick:
                b = bores[-1]
                pick = (b, p * 0.1 * math.pi * b * b / 4 * eff)
            c["bore_mm"] = pick[0]
            c["force_n"] = round(pick[1], 0)
            c["size"] = f"Ø{pick[0]} bore at {p:g} bar"
        else:                            # swing / push cylinder with manual clamping: normalise converts these
            fm.size_manual(c, each, part_size or (100.0, 100.0, 50.0), inp.get("made_material") or "EN8")
        total += float(c.get("force_n") or 0)
    return {"f_cutting_n": fc, "mu": mu, "sf": sf, "f_vibration_n": fvib, "required_n": round(need, 0),
            "per_clamp_required_n": round(each, 0), "f_clamp_n": round(total, 0), "coolant": coolant,
            "pressure_bar": p if ctype != "manual" else None, "clamping": ctype,
            "formula": (f"{sf} x ({fc:,.0f} / {mu}) + {fvib:,.0f} = {need:,.0f} N" if fc else
                        ("no cutting load and no clamps: the part is held by its own weight" if not clamps else
                         f"no cutting load: 4 x part weight, at least 300 N = {need:,.0f} N")),
            "margin_pct": round((total / need - 1) * 100, 0) if need else None}


# ----------------------------------------------------------------------------- scheme -> checks

def _hole_map(feat: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {h["id"]: h for h in (feat or {}).get("holes") or []}


def _face_map(feat: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {f["id"]: f for f in (feat or {}).get("faces") or []}


def normalise_clamps(scheme: Dict[str, Any], inp: Dict[str, Any]) -> None:
    """Make the clamp types match the clamping chosen. With manual clamping there is no swing clamp
    or cylinder: a swing clamp becomes a strap clamp and a push cylinder a side screw clamp (or a
    push-pull toggle clamp when bought clamps were asked for). Notes say what changed."""
    # A note stays only while its clamp still has the type it was changed to (an engineer's edit
    # to that clamp drops it), and is never added twice when the checks run again.
    by_id = {str(c.get("id")): c for c in scheme.get("clamps") or []}
    notes = [n for n in scheme.get("clamp_notes") or [] if isinstance(n, dict)
             and (by_id.get(n.get("id")) or {}).get("type") == n.get("to")]
    scheme["clamp_notes"] = notes
    if (inp.get("clamping") or "manual") != "manual":
        return
    mob = inp.get("make_or_buy") or "either"

    def note(c, to, text):
        c["type"] = to
        notes.append({"id": str(c.get("id")), "to": to, "text": f"clamp {c.get('id')}: {text}"})

    for c in scheme.get("clamps") or []:
        t = c.get("type")
        if t == "swing_clamp":
            note(c, "strap_clamp", "a swing clamp needs hydraulics or air, so it is a strap clamp made in-house instead.")
        elif t == "push_cylinder":
            if mob == "bought":
                c["toggle_style"] = "push_pull"
                note(c, "toggle_clamp", "a push cylinder needs hydraulics or air, so it is a push-pull toggle clamp instead.")
            else:
                note(c, "screw_clamp", "a push cylinder needs hydraulics or air, so it is a side screw clamp made "
                     "in-house instead.")
        if c.get("type") == "toggle_clamp" and not c.get("toggle_style"):
            c["toggle_style"] = "push_pull" if c.get("face") else "vertical"


def normalise(scheme: Dict[str, Any], feat: Dict[str, Any], inp: Dict[str, Any]) -> List[Finding]:
    """Snap pins to their holes and fill derived values. Returns findings for what can't be trusted."""
    out: List[Finding] = []
    holes = _hole_map(feat)
    mh = set(inp.get("machined_holes") or [])
    rnd = None
    for l in scheme.get("locators") or []:
        t = l.get("type")
        if t in ("round_pin", "diamond_pin"):
            hid = l.get("hole_id")
            h = holes.get(hid) if hid else None
            if holes and not h:
                out.append(Finding(ERROR, "LOCATING/pin-in-hole",
                                   f"pin {l.get('id')} is not in a hole from the part's hole list "
                                   f"(hole_id {hid!r}). Pins must go into real, finished holes.", refs=[l.get("id", "?")]))
                continue
            if h:
                if abs(abs(h["axis"][2]) - 1) > 0.02:
                    out.append(Finding(ERROR, "LOCATING/pin-in-hole",
                                       f"pin {l.get('id')} is in hole {hid}, whose axis is not vertical; a pin from "
                                       f"the plate can only enter a hole square to datum A.", refs=[l.get("id", "?")]))
                if hid in mh:
                    out.append(Finding(ERROR, "LOCATING/pin-in-hole",
                                       f"pin {l.get('id')} is in hole {hid}, which is machined in this setup; "
                                       f"locate from holes finished before it.", refs=[l.get("id", "?")]))
                if h.get("kind") != "hole":
                    out.append(Finding(ERROR, "LOCATING/pin-in-hole",
                                       f"{hid} is a boss, not a hole.", refs=[l.get("id", "?")]))
                l["x"], l["y"] = h["center"][0], h["center"][1]
                l["dia_mm"] = h["diameter_mm"]
            if t == "round_pin":
                rnd = l
    for l in scheme.get("locators") or []:
        if l.get("type") == "diamond_pin" and rnd:
            l["relief_deg"] = round(math.degrees(math.atan2(l["y"] - rnd["y"], l["x"] - rnd["x"])) % 180.0, 1)
    return out


def geometry_checks(scheme: Dict[str, Any], feat: Dict[str, Any], inp: Dict[str, Any],
                    machine: Optional[Dict[str, Any]], build: Optional[Dict[str, Any]],
                    part_size: Tuple[float, float, float]) -> List[Finding]:
    """Checks the rules file asks for that need the part's geometry: pads on datum A, tool access,
    machine fit."""
    out: List[Finding] = []
    faces = _face_map(feat)
    bx, by, bz = part_size
    a_face = faces.get((inp.get("datums") or {}).get("a") or "")
    # Rest pads inside the datum A face (its XY extent after orientation).
    for l in scheme.get("locators") or []:
        if l.get("type") != "rest_pad":
            continue
        x, y = float(l.get("x") or 0), float(l.get("y") or 0)
        if not (-1 <= x <= bx + 1 and -1 <= y <= by + 1):
            out.append(Finding(ERROR, "LOCATING/pad-on-face",
                               f"rest pad {l.get('id')} at ({x:.0f}, {y:.0f}) is outside the part's footprint.",
                               refs=[l.get("id", "?")]))
        elif a_face:
            c, e = a_face["center"], a_face["extent"]
            if not (c[0] - e[0] / 2 - 1 <= x <= c[0] + e[0] / 2 + 1 and c[1] - e[1] / 2 - 1 <= y <= c[1] + e[1] / 2 + 1):
                out.append(Finding(ERROR, "LOCATING/pad-on-face",
                                   f"rest pad {l.get('id')} at ({x:.0f}, {y:.0f}) is not under datum A "
                                   f"({a_face['id']}).", refs=[l.get("id", "?")]))
    # Tool access: no clamp contact on, or within the tool radius of, a face or hole machined in this setup.
    tool_r = (_f(inp.get("tool_dia_mm")) or _f((scheme.get("cutting") or {}).get("tool_dia_mm")) or 20.0) / 2
    keep_out = []
    for fid in inp.get("machined_faces") or []:
        f = faces.get(fid)
        if f and f["normal"][2] > 0.9:      # faces machined from above
            c, e = f["center"], f["extent"]
            keep_out.append((fid, c[0] - e[0] / 2, c[1] - e[1] / 2, c[0] + e[0] / 2, c[1] + e[1] / 2, c[2]))
    holes = _hole_map(feat)
    for hid in inp.get("machined_holes") or []:
        h = holes.get(hid)
        if h and abs(h["axis"][2]) > 0.9:
            r = h["diameter_mm"] / 2
            c = h["center"]
            keep_out.append((hid, c[0] - r, c[1] - r, c[0] + r, c[1] + r, c[2] + h["length_mm"] / 2))
    for cl in scheme.get("clamps") or []:
        if cl.get("type") == "push_cylinder":
            continue
        x, y, z = float(cl.get("x") or 0), float(cl.get("y") or 0), float(cl.get("z") or 0)
        for kid, x0, y0, x1, y1, ztop in keep_out:
            if x0 - tool_r - 8 <= x <= x1 + tool_r + 8 and y0 - tool_r - 8 <= y <= y1 + tool_r + 8 and z >= ztop - 30:
                out.append(Finding(ERROR, "ACCESS/tool-path",
                                   f"clamp {cl.get('id')} at ({x:.0f}, {y:.0f}) is within the tool radius of "
                                   f"{kid}, which is machined in this setup. Move it to a flange or a face the "
                                   f"tool never reaches.", refs=[cl.get("id", "?"), kid]))
                break
    # Side pushers must push the part onto a side stop on the opposite face.
    stops = {l.get("face") for l in scheme.get("locators") or [] if l.get("type") == "side_stop"}
    for cl in scheme.get("clamps") or []:
        if not (cl.get("type") == "push_cylinder" or fm.is_side_acting(cl)):
            continue
        what = (cl.get("type") or "").replace("_", " ")
        if not cl.get("face"):
            out.append(Finding(ERROR, "CLAMPING/placement",
                               f"{what} {cl.get('id')} pushes sideways but no face is given for it to push on.",
                               refs=[cl.get("id", "?")]))
            continue
        opp = {"+x": "-x", "-x": "+x", "+y": "-y", "-y": "+y"}.get(cl.get("face") or "")
        if opp not in stops:
            out.append(Finding(ERROR, "CLAMPING/placement",
                               f"{what} {cl.get('id')} pushes on face {cl.get('face')} but there is no side "
                               f"stop on the opposite face ({opp}) to push the part onto.", refs=[cl.get("id", "?")]))
    # Made clamps: the bending check on each strap or bracket.
    for cl in scheme.get("clamps") or []:
        st = cl.get("strength") or {}
        if cl.get("made") and st and not st.get("ok", True):
            out.append(Finding(ERROR, "CLAMPING/strength",
                               f"{(cl.get('type') or '').replace('_', ' ')} {cl.get('id')}: {st.get('text')}. "
                               f"Shorten the reach, use a thicker or stronger strap, or use another clamp.",
                               refs=[cl.get("id", "?")], value=st.get("stress_mpa"), limit=st.get("allow_mpa")))
    if (inp.get("clamping") or "manual") == "manual" and (inp.get("make_or_buy") or "either") == "made":
        for cl in scheme.get("clamps") or []:
            if cl.get("type") == "toggle_clamp":
                out.append(Finding(WARN, "CLAMPING/make-or-buy",
                                   f"clamp {cl.get('id')} is a bought toggle clamp, but made-in-house clamps were asked "
                                   f"for.", refs=[cl.get("id", "?")]))
    # Machine fit.
    if machine and build:
        p = build.get("plate") or {}
        L, W = float(p.get("length_mm") or 0), float(p.get("width_mm") or 0)
        tx, ty, tz = _f(machine.get("travel_x_mm")), _f(machine.get("travel_y_mm")), _f(machine.get("travel_z_mm"))
        rot = _f(machine.get("rotary_table_dia_mm"))
        if rot and "trunnion" in str(machine.get("rotary_axis") or "").lower() + str(machine.get("rotary_table_model") or "").lower():
            diag = math.hypot(L, W)
            if diag > rot * 1.25:
                out.append(Finding(WARN, "MACHINE/fit",
                                   f"plate {L:.0f} x {W:.0f} mm is large for the {rot:.0f} mm trunnion platter; "
                                   f"check it clears the trunnion when tilted.", value=diag, limit=rot * 1.25))
        if tx and ty:
            if (L > tx or W > ty) and (L > ty or W > tx):
                out.append(Finding(ERROR, "MACHINE/fit",
                                   f"plate {L:.0f} x {W:.0f} mm is bigger than the machine travel "
                                   f"{tx:.0f} x {ty:.0f} mm.", value=max(L, W), limit=max(tx, ty)))
            else:
                out.append(Finding(OK, "MACHINE/fit", f"plate {L:.0f} x {W:.0f} mm fits the {tx:.0f} x {ty:.0f} mm travel."))
        if tz:
            h = float((build.get("overall_mm") or {}).get("z") or 0)
            spare = tz - h
            if spare < 200:
                out.append(Finding(WARN, "MACHINE/fit",
                                   f"fixture plus part is {h:.0f} mm tall; only {spare:.0f} mm of Z travel is left "
                                   f"for the tool and holder. Check the longest tool.", value=spare, limit=200))
    return out


def to_check_scheme(scheme: Dict[str, Any], inp: Dict[str, Any], part_size: Tuple[float, float, float],
                    clamp_calc: Dict[str, Any], build: Optional[Dict[str, Any]],
                    feat: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The scheme in fixture_checks.py's format (positions centred on the part, as it expects)."""
    bx, by, bz = part_size
    cx, cy = bx / 2, by / 2
    locs = []
    for l in scheme.get("locators") or []:
        t = l.get("type")
        d = {"id": l.get("id"), "datum": l.get("datum"), "type": t,
             "pos": (float(l.get("x") or 0) - cx, float(l.get("y") or 0) - cy),
             "hardness_hrc": 58, "replaceable": True, "floating": bool(l.get("floating")),
             "points": 2 if t in ("round_pin", "cradle_post") else 1}
        if t == "diamond_pin" and l.get("relief_deg") is not None:
            d["relief_axis"] = l["relief_deg"]
        if t == "v_block":
            d["points"] = 2
        locs.append(d)
    held = {l.get("id") for l in scheme.get("locators") or [] if l.get("datum") == "A"}
    held |= {x.get("id") for x in scheme.get("supports") or []}
    clamps = []
    for c in scheme.get("clamps") or []:
        if c.get("type") == "push_cylinder" or fm.is_side_acting(c):
            continue                     # side pushers: checked in geometry_checks against their stop
        clamps.append({"id": c.get("id"), "pos": (float(c.get("x") or 0) - cx, float(c.get("y") or 0) - cy),
                       "onto": c.get("bears_on"), "direction_into_locator": c.get("pushes_onto") in held})
    mass = (build or {}).get("fixture_mass_kg")
    pt = _f(inp.get("part_tol_mm"))
    com = (feat or {}).get("center_of_mass") if isinstance(feat, dict) else None
    return {
        "part_bbox": [bx, by, bz],
        "part_com": (com[0] - cx, com[1] - cy) if com else (0.0, 0.0),
        "part_flexible": bool(inp.get("part_flexible")),
        "process": inp.get("operation"),
        "part_tol_mm": pt,
        "fixture_tol_mm": round(pt * 0.25, 4) if pt else None,
        "fixture_mass_kg": mass,
        "lifting_point": bool(mass and mass > 25),
        "support_reach_mm": 25.0,
        "poka_yoke": scheme.get("poka_yoke") or "",
        "locators": locs,
        "supports": [{"id": s.get("id"), "pos": (float(s.get("x") or 0) - cx, float(s.get("y") or 0) - cy)}
                     for s in scheme.get("supports") or []],
        "clamps": clamps,
        "clamping": {k: clamp_calc.get(k) for k in ("f_cutting_n", "mu", "sf", "f_vibration_n", "f_clamp_n", "coolant")},
    }


def run_checks(scheme, feat, inp, machine, build, part_size, clamp_calc) -> Dict[str, Any]:
    pre = normalise(scheme, feat, inp)
    cs = to_check_scheme(scheme, inp, part_size, clamp_calc, build, feat)
    r = review(cs)
    # The force check in fixture_checks uses the total; add the per-clamp view the engineer needs.
    extra = pre + geometry_checks(scheme, feat, inp, machine, build, part_size)
    extra += [Finding(WARN, "CLAMPING/type", n["text"]) for n in scheme.get("clamp_notes") or []]
    if clamp_calc.get("f_clamp_n", 0) < clamp_calc.get("required_n", 0):
        extra.append(Finding(ERROR, "CLAMPING/force",
                             f"the largest standard clamps give {clamp_calc['f_clamp_n']:,.0f} N in total, below the "
                             f"{clamp_calc['required_n']:,.0f} N needed. Add clamps, change the clamp type, or reduce the cut.",
                             value=clamp_calc["f_clamp_n"], limit=clamp_calc["required_n"]))
    rf = r["findings"]
    op = (inp.get("operation") or "").lower()
    if op in HEAT_OPS or op in ("assembly", "inspection", "leak_test"):
        # 3-2-1 and the pad spread are machining-accuracy rules; on a brazing or welding fixture the
        # heat rule governs (locate one end, let the rest float), so they are advice here, not errors.
        loose = [f for f in rf if f["rule"].startswith(("LOCATING/3-2-1", "LOCATING/spread"))
                 and f["severity"] in (ERROR, WARN, NOT_CHECKED)]
        if loose:
            rf = [f for f in rf if f not in loose]
            extra.append(Finding(OK, "LOCATING/3-2-1", f"{op.replace('_', ' ')}: the part only has to sit in place, "
                                                       "not resist a cutter, so it is not fully locked down"
                                                       + (" (one end located, the rest free to move with heat)"
                                                          if op in HEAT_OPS else "")))
        if not scheme.get("clamps"):
            rf = [f for f in rf if f["rule"] != "CLAMPING/placement"]
            extra.append(Finding(OK, "CLAMPING/placement", "no clamps: the part is held by its own weight in "
                                                          "the cradles and slots"))
    findings = [f.as_dict() for f in extra if f.severity != OK] + rf
    passes = [f.as_dict() for f in extra if f.severity == OK]
    errors = [f for f in findings if f["severity"] == ERROR]
    warns = [f for f in findings if f["severity"] == WARN]
    nc = [f for f in findings if f["severity"] == NOT_CHECKED]
    verdict = "FAILED" if errors else ("NOT FULLY CHECKED" if nc else "OK")
    return {"verdict": verdict, "counts": {"error": len(errors), "warn": len(warns), "not_checked": len(nc)},
            "findings": findings, "passed": passes + _passed_rules(r, errors), "checks_run": r.get("checks_run")}


def _passed_rules(r, errors) -> List[Dict[str, Any]]:
    """Name the rule groups that raised nothing, so the engineer sees what WAS checked."""
    raised = {f["rule"].split("/")[0] + "/" + f["rule"].split("/")[1] if "/" in f["rule"] else f["rule"]
              for f in r["findings"]}
    names = {"LOCATING/3-2-1": "3-2-1 point count", "LOCATING/spread": "primary pads spread and enclose the centre",
             "LOCATING/diamond-pin": "one round and one diamond pin, relief on the right axis",
             "CLAMPING/force": "clamping force covers the cutting force", "CLAMPING/placement": "clamps over support, into locators",
             "CLAMPING/strength": "made-in-house clamp straps and brackets strong enough",
             "CHECKLIST/7-poka-yoke": "wrong-way loading blocked", "MATERIALS/hardening": "locators hardened",
             "TOLERANCES/1-to-5": "fixture accuracy against part tolerance",
             "CHECKLIST/13-handling": "weight and lifting", "CHECKLIST/8-heat": "free to expand under heat"}
    return [{"severity": OK, "rule": k, "message": v} for k, v in names.items() if k not in raised]


# ----------------------------------------------------------------------------- builder spec

# ----------------------------------------------------------------------------- Denplex tube brazing fixture

def _top_bar_template(feat: Dict[str, Any], inp: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Denplex's top-bar brazing fixture for one main pipe with child tubes, built without the AI.

    The concept from the D-head fixture (A16387NVUK PR000): the main pipe lies along X with its legs
    side by side at one height, resting in U-slot posts (two on the long leg, one on the short leg's
    collar). The child tubes rise to a top bar that runs along the pipe on two end plates, with a slot
    at each tube's end to hold the pitch. No clamps: the part sits by its own weight. The plate is just
    longer than the part, with pockets between the posts and a part-number tag.
    Coordinates are in the oriented part frame (bbox corner at 0; Z up).
    """
    t = (feat or {}).get("tubes") or {}
    if not t.get("oriented") or not t.get("legs") or not t.get("children"):
        return None
    bb = feat.get("bbox_mm") or {}
    bx, by = float(bb.get("x") or 0), float(bb.get("y") or 0)
    od = float(t.get("main_od") or 10)
    legs = t["legs"]
    kids = t["children"]
    axis_h = float(inp.get("tube_axis_height_mm") or min(90.0, max(45.0, round(6 * od))))
    z_axis = float(legs[0]["z"])
    pad = round(axis_h - z_axis, 1)
    bar_t, bar_w, end_t, gap = 12.0, 30.0, 12.0, 15.0

    locs: List[Dict[str, Any]] = []
    main = legs[0]
    x0, x1 = float(main["x0"]), float(main["x1"])
    kx = [float(c["end"][0]) for c in kids]

    def clear_of_joints(x: float) -> float:
        # Keep a post 15 mm or more from a child joint, so the torch reaches every joint.
        for k in kx:
            if abs(x - k) < 15:
                x = k + 15 if x >= k else k - 15
        return min(max(x, x0 + 8), x1 - 8)

    for i, frac in enumerate((0.25, 0.85)):
        locs.append({"id": f"P{i + 1}", "datum": "A", "type": "cradle_post", "x": round(clear_of_joints(x0 + frac * (x1 - x0)), 1),
                     "y": round(float(main["y"]), 2), "dia_mm": round(od + 0.5, 2), "hole_id": None, "face": None,
                     "length_mm": None, "z": round(z_axis, 2), "axis": "x", "slots": [], "floating": i == 1,
                     "reason": "main pipe rests in the U slot" + ("; the datum end" if i == 0 else "; free to grow with heat")})
    if len(legs) > 1:
        L2 = legs[1]
        seat = float(L2.get("max_od") or L2["od"])
        # On the collar where the leg has one (it is the stiffest place), else mid-leg.
        xs = float(L2["seat_x"]) if L2.get("seat_x") is not None and seat > L2["od"] + 0.5 else \
            (float(L2["x0"]) + float(L2["x1"])) / 2
        locs.append({"id": "P3", "datum": "B", "type": "cradle_post", "x": round(xs, 1), "y": round(float(L2["y"]), 2),
                     "dia_mm": round(seat + 0.4, 2), "hole_id": None, "face": None, "length_mm": None,
                     "z": round(float(L2["z"]), 2), "axis": "x", "slots": [], "floating": True,
                     "reason": "second leg rests in the U slot, on its collar where it has one"})
    # Top bar along the pipe, the full plate length, on an end plate at each end.
    ends_z = [float(c["end"][2]) for c in kids]
    ends_y = [float(c["end"][1]) for c in kids]
    plate_x0, plate_x1 = -(end_t + gap), bx + end_t + gap
    plate_x1 = plate_x0 + math.ceil((plate_x1 - plate_x0) / 5.0) * 5.0
    bar_len = plate_x1 - plate_x0
    end_y = sum(ends_y) / len(ends_y)
    side = 1.0 if float(main["y"]) >= end_y else -1.0          # the main pipe's side of the bar
    bar_y = end_y + side * 8.0
    bar_under = min(ends_z) - 0.8 * bar_t
    # Each slot is open toward the main pipe, so a tube slides in from the side.
    slot_pts = [{"x": round(float(c["end"][0]), 2), "y": round(float(c["end"][1]), 2), "z": round(float(c["end"][2]), 2),
                 "dir": c.get("dir") or [0, 0, 1], "dia": round(float(c["od"]) + 0.3, 2), "open": [0, side, 0]}
                for c in kids]
    locs.append({"id": "K1", "datum": "C", "type": "comb_bar", "x": round((plate_x0 + plate_x1) / 2, 1), "y": round(bar_y, 2),
                 "dia_mm": round(float(kids[0]["od"]) + 0.3, 2), "hole_id": None, "face": None, "length_mm": round(bar_len, 1),
                 "z": round(bar_under, 2), "axis": "x", "floating": True,
                 "slots": [round(float(c["end"][0]) - (plate_x0 + plate_x1) / 2, 1) for c in kids],
                 "slot_pts": slot_pts, "end_plates": True, "width_mm": bar_w, "thick_mm": bar_t,
                 "reason": "keeps every child tube at its pitch while it is brazed"})
    ys = [float(l["y"]) for l in legs] + ends_y
    post_w = max(16.0, od + 4.5)
    y_lo = min(min(ys) - post_w / 2, bar_y - bar_w / 2) - 20
    y_hi = max(max(ys) + post_w / 2, bar_y + bar_w / 2) + 20
    y_lo = round(y_lo, 1)
    y_hi = y_lo + math.ceil((y_hi - y_lo) / 5.0) * 5.0
    n = len(kids)
    return {
        "fixture_type": "Brazing fixture, Denplex top-bar style", "stations": 1,
        "summary": (f"Main pipe Ø{od:g} along the plate on {len(locs) - 1} U-slot posts, {n} child tube"
                    f"{'s' if n > 1 else ''} held at their pitch by a slotted top bar on two end plates. No clamps: "
                    "the part sits by its own weight and every joint is open to the torch."),
        "plate": {"material": "MS", "thickness_mm": 12, "lightening_cutouts": True, "tag_plate": True,
                  "extent": [round(plate_x0, 1), round(y_lo, 1), round(plate_x1, 1), round(y_hi, 1)]},
        "pad_height_mm": pad, "locators": locs, "supports": [], "clamps": [],
        "poka_yoke": "the short leg only fits its own post, so the part cannot go in reversed",
        "cutting": {"kind": "none", "tool_dia_mm": 0, "ap_mm": 0, "ae_mm": 0, "fz_mm": 0, "teeth": 0,
                    "main_force_direction": ""},
        "access_notes": [f"Main pipe axis {axis_h:g} mm above the plate, so the torch reaches under every joint."],
        "risks": [], "inspection_points": [],
        "operator_steps": ["Lay the main pipe in the U-slot posts, short leg on its own post.",
                           "Fit each child tube into its hole in the main pipe, its top end in the bar's slot.",
                           "Braze, let it cool, and lift the part out; the slots are open on one side."],
        "assumptions": ["Built from Denplex's standard tube brazing fixture; the AI was not needed."],
        "open_questions": [], "notes": [], "source": "denplex_tube_template",
        "_bbox": [bx, by, float(bb.get("z") or 0)],
    }


SMALL_ASSEMBLY_MM = 400.0      # longest side; up to this the child tubes lean back 30 deg, bigger ones stand at 90
PART_ANGLES = ("auto", "30", "90")


def tube_angle_choice(tubes: Optional[Dict[str, Any]], inp: Dict[str, Any],
                      bbox: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """How Denplex sets a brazed tube assembly in its fixture (Neel, Dec 22 2026):
    - small assemblies (like the L-header): the child tubes lean back 30 deg, so the flux spreads,
      gravity keeps each child tube seated, and the brazer sees the joints better;
    - bigger assemblies: the child tubes stand at 90 deg to the base, so every joint is brazed from the top.
    Returns the target lean from vertical and why."""
    choice = str(inp.get("part_angle") or "auto").lower()
    size = max([float((bbox or {}).get(k) or 0) for k in ("x", "y", "z")] or [0.0])
    if choice == "30":
        target, why = 30.0, "you chose 30 degrees"
    elif choice == "90":
        target, why = 0.0, "you chose 90 degrees (upright)"
    elif size and size <= SMALL_ASSEMBLY_MM:
        target, why = 30.0, f"small assembly ({size:.0f} mm, up to {SMALL_ASSEMBLY_MM:.0f} mm)"
    else:
        target, why = 0.0, (f"bigger assembly ({size:.0f} mm, over {SMALL_ASSEMBLY_MM:.0f} mm)" if size
                            else "size not known")
    return {"lean_deg": target, "choice": choice, "why": why, "size_mm": round(size)}


def _rot(v, k, ang):
    """v turned about unit axis k by ang radians (Rodrigues)."""
    c, sn = math.cos(ang), math.sin(ang)
    kx = (k[1] * v[2] - k[2] * v[1], k[2] * v[0] - k[0] * v[2], k[0] * v[1] - k[1] * v[0])
    kd = sum(k[i] * v[i] for i in range(3))
    return tuple(v[i] * c + kx[i] * sn + k[i] * kd * (1 - c) for i in range(3))


def _lean_of(d, m, n):
    """Signed lean of direction d from up n, about the main axis m, positive leaning back (+Y in the
    fixture, away from the operator). The fixture's front (-Y) is m x n."""
    front = (m[1] * n[2] - m[2] * n[1], m[2] * n[0] - m[0] * n[2], m[0] * n[1] - m[1] * n[0])
    dz = sum(d[i] * n[i] for i in range(3))
    dy = -sum(d[i] * front[i] for i in range(3))
    return math.degrees(math.atan2(dy, dz))


def tube_orient(tubes: Optional[Dict[str, Any]], inp: Dict[str, Any],
                bbox: Optional[Dict[str, Any]]) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    """The turn that lays the part in the fixture: main pipe along X, then turned about it so the child
    tubes lean back 30 deg (small assemblies) or stand at 90 deg (bigger ones). A part whose tubes are
    already within 10 deg of that is left as modelled, as the D-head is (its tubes lean about 35 deg)."""
    choice = tube_angle_choice(tubes, inp, bbox)
    if not tubes or not tubes.get("orient"):
        return None, choice
    m = _u3(tubes.get("axis") or (1, 0, 0))
    n = _u3(tubes.get("up") or (0, 0, 1))
    kids = tubes.get("children") or []
    if not kids:
        return tubes["orient"], choice
    dm = _u3([sum(float(c["dir"][i]) for c in kids) for i in range(3)])
    lean0 = _lean_of(dm, m, n)
    target = choice["lean_deg"]
    choice["lean_as_modelled_deg"] = round(lean0, 1)
    if abs(abs(lean0) - target) <= 10.0:
        choice["turned_deg"] = 0.0
        choice["lean_deg"] = round(abs(lean0), 1)
        return tubes["orient"], choice
    goal = target                       # a lean is always back, away from the operator at the front
    best = None
    for sgn in (1.0, -1.0):
        delta = math.radians(sgn * (goal - lean0))
        n2 = _u3(_rot(n, m, delta))
        err = abs(_lean_of(dm, m, n2) - goal)
        if best is None or err < best[0]:
            best = (err, n2, sgn * (goal - lean0))
    _e, n2, turned = best
    b2 = (m[1] * n2[2] - m[2] * n2[1], m[2] * n2[0] - m[0] * n2[2], m[0] * n2[1] - m[1] * n2[0])
    choice["turned_deg"] = round(turned, 1)
    return {"a": [round(-v, 6) for v in n2], "b": [round(v, 6) for v in b2]}, choice


BRAZING_STYLES = ("finger", "top_bar")


def _u3(v):
    n = math.sqrt(sum(float(c) ** 2 for c in v)) or 1.0
    return tuple(float(c) / n for c in v)


def _rect_of(x, y, n, W, a0, a1):
    """Axis-aligned box (x0, y0, x1, y1) around a finger standing at (x, y) with horizontal normal n,
    W wide, from a0 to a1 along n."""
    u = (-n[1], n[0])
    xs, ys = [], []
    for a in (a0, a1):
        for sv in (-W / 2, W / 2):
            xs.append(x + n[0] * a + u[0] * sv)
            ys.append(y + n[1] * a + u[1] * sv)
    return min(xs), min(ys), max(xs), max(ys)


def _overlap(r1, r2, gap=4.0):
    return not (r1[2] + gap <= r2[0] or r2[2] + gap <= r1[0] or r1[3] + gap <= r2[1] or r2[3] + gap <= r1[1])


def check_hole_row(kids: List[Dict[str, Any]], y_front: float) -> Tuple[List[Dict[str, Any]], float]:
    """A row of holes along the front edge to check the part after brazing: stand the part upside
    down with its tube ends in the holes; if every end drops in, the pitch is right. The part turned
    over about X puts an end at (x, -y), so the row keeps the ends' X and mirrors their spread in Y.
    Returns the holes (part frame) and the new front edge of the plate."""
    if not kids:
        return [], y_front
    ys = [float(c["end"][1]) for c in kids]
    mid = sum(ys) / len(ys)
    dmax = max(float(c["od"]) for c in kids) + 0.4
    row_y = y_front - 12 - dmax / 2 - (mid - min(ys))
    holes = [{"x": round(float(c["end"][0]), 2), "y": round(row_y - (float(c["end"][1]) - mid), 2),
              "dia": round(float(c["od"]) + 0.4, 2)} for c in kids]
    new_front = row_y - (max(ys) - mid) - dmax / 2 - 15
    return holes, new_front


def _finger_template(feat: Dict[str, Any], inp: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Denplex's laser-cut brazing fixture (the Hitachi A12411060A fixtures and the L-header
    A16387NNC0): a 10 mm MS base plate with most of it cut away, and a separate finger plate, cut on
    the laser and standing on edge, for each place a tube is held. The main pipe lies in U slots in
    fingers across it; each child tube's end sits in a slot in its own finger, cut to the tube's angle.
    A tube end that points almost straight up gets an L finger: an upright with a flat slotted tab on
    top, open toward the main pipe. Every finger drops into slots in the base on tabs, then is tack
    welded, so nothing needs machining. No clamps: the part sits by its own weight."""
    t = (feat or {}).get("tubes") or {}
    if not t.get("oriented") or not t.get("legs") or not t.get("children"):
        return None
    bb = feat.get("bbox_mm") or {}
    bx, by = float(bb.get("x") or 0), float(bb.get("y") or 0)
    od = float(t.get("main_od") or 10)
    legs, kids = t["legs"], t["children"]
    T, base_t = 10.0, 10.0
    axis_h = float(inp.get("tube_axis_height_mm") or min(90.0, max(45.0, round(6 * od))))
    main = legs[0]
    z_axis = float(main["z"])
    pad = round(axis_h - z_axis, 1)
    x0, x1 = float(main["x0"]), float(main["x1"])

    # Child tube fingers first: they are where the ends are, so the main pipe's fingers move around them.
    child_f: List[Dict[str, Any]] = []
    for c in kids:
        d = _u3(c.get("dir") or (0, 0, 1))
        r = (float(c["od"]) + 0.4) / 2
        end = [float(v) for v in c["end"]]
        hz = math.hypot(d[0], d[1])
        if hz >= 0.34:
            # The tube leans: a plain finger across it, crossing 10 mm in from the end.
            n = (d[0] / hz, d[1] / hz, 0.0)
            inset = T / 2 + 5
            C = [end[i] - d[i] * inset for i in range(3)]
            ds, dh = (-n[1] * d[0] + n[0] * d[1]), d[2]
            a, b = r / max(hz, 0.2), r
            ang = math.atan2(dh, ds)
            half_s = math.sqrt((a * math.cos(ang)) ** 2 + (b * math.sin(ang)) ** 2)
            half_h = math.sqrt((a * math.sin(ang)) ** 2 + (b * math.cos(ang)) ** 2)
            W = max(30.0, round(2 * half_s + 20))
            child_f.append({"type": "finger_plate", "n": n, "x": C[0], "y": C[1], "W": W, "a0": -T / 2, "a1": T / 2,
                            "top_z": C[2] + 0.6 * half_h,
                            "slots": [{"x": round(C[0], 2), "y": round(C[1], 2), "z": round(C[2], 2),
                                       "dir": [round(v, 4) for v in d], "dia": round(2 * r, 2)}]})
        else:
            # Points up: an L finger, upright on the far side, slotted tab on top open toward the main pipe.
            to_main = float(main["y"]) - end[1]
            n = (0.0, 1.0 if to_main >= 0 else -1.0, 0.0) if abs(to_main) > 1 else (0.0, -1.0, 0.0)
            reach = r + 12 + T / 2
            ux, uy = end[0] - n[0] * reach, end[1] - n[1] * reach
            tab_z = end[2] - 0.8 * T
            dz = d[2] if abs(d[2]) > 1e-6 else 1.0
            k = (end[2] - (tab_z + T / 2)) / dz
            P = [end[i] - d[i] * k for i in range(3)]
            L = 2 * r + 24 + T
            child_f.append({"type": "finger_l", "n": n, "x": ux, "y": uy, "W": 30.0, "a0": -T / 2, "a1": L - T / 2,
                            "tab_z": tab_z, "tab_len": L,
                            "slots": [{"x": round(P[0], 2), "y": round(P[1], 2), "z": round(P[2], 2),
                                       "dir": [round(v, 4) for v in d], "dia": round(2 * r, 2)}]})
    # Fingers that would touch become one wider finger with a slot for each tube.
    child_f.sort(key=lambda f: (f["type"], round(f["n"][0], 2), round(f["n"][1], 2), f["x"], f["y"]))
    merged: List[Dict[str, Any]] = []
    for f in child_f:
        last = merged[-1] if merged else None
        if last and last["type"] == f["type"] and abs(last["n"][0] - f["n"][0]) < 0.02 and abs(last["n"][1] - f["n"][1]) < 0.02:
            u = (-f["n"][1], f["n"][0])
            along = (f["x"] - last["x"]) * u[0] + (f["y"] - last["y"]) * u[1]
            across = (f["x"] - last["x"]) * f["n"][0] + (f["y"] - last["y"]) * f["n"][1]
            if abs(along) < (last["W"] + f["W"]) / 2 + 4 and abs(across) < T + 4:
                lo = min(-last["W"] / 2, along - f["W"] / 2)
                hi = max(last["W"] / 2, along + f["W"] / 2)
                mid = (lo + hi) / 2
                last["x"] += u[0] * mid
                last["y"] += u[1] * mid
                last["W"] = hi - lo
                last["slots"] += f["slots"]
                if f["type"] == "finger_plate":
                    last["top_z"] = max(last["top_z"], f["top_z"])
                else:
                    last["tab_z"] = min(last["tab_z"], f["tab_z"])
                continue
        merged.append(dict(f))
    child_f = merged
    child_rects = [_rect_of(f["x"], f["y"], f["n"], f["W"], f["a0"], f["a1"]) for f in child_f]

    def free_x(x: float, y: float, W: float) -> float:
        # Away from the child joints (torch room) and clear of every child finger.
        kx = [float(c["end"][0]) for c in kids]
        for _ in range(6):
            moved = False
            for k in kx:
                if abs(x - k) < 15:
                    x = k + 15 if x >= k else k - 15
                    moved = True
            rect = _rect_of(x, y, (1.0, 0.0, 0.0), W, -T / 2, T / 2)
            for cr in child_rects:
                if _overlap(rect, cr):
                    x = cr[2] + T / 2 + 5 if x >= (cr[0] + cr[2]) / 2 else cr[0] - T / 2 - 5
                    moved = True
            x = min(max(x, x0 + 8), x1 - 8)
            if not moved:
                break
        return x

    locs: List[Dict[str, Any]] = []
    dia_m = round(od + 0.5, 2)
    Wm = max(30.0, round(dia_m + 20))
    for i, frac in enumerate((0.25, 0.85)):
        xp = round(free_x(x0 + frac * (x1 - x0), float(main["y"]), Wm), 1)
        locs.append({"id": f"P{i + 1}", "datum": "A", "type": "finger_plate", "x": xp, "y": round(float(main["y"]), 2),
                     "normal": [1, 0, 0], "width_mm": Wm, "thick_mm": T, "top_z": round(z_axis + 0.3 * dia_m, 2),
                     "slot_pts": [{"x": xp, "y": round(float(main["y"]), 2), "z": round(z_axis, 2), "dir": [1, 0, 0], "dia": dia_m}],
                     "dia_mm": dia_m, "hole_id": None, "face": None, "length_mm": None, "z": round(z_axis, 2),
                     "axis": "x", "slots": [], "floating": i == 1,
                     "reason": "main pipe rests in the U slot" + ("; the datum end" if i == 0 else "; free to grow with heat")})
    if len(legs) > 1:
        L2 = legs[1]
        seat = float(L2.get("max_od") or L2["od"])
        xs = float(L2["seat_x"]) if L2.get("seat_x") is not None and seat > L2["od"] + 0.5 else \
            (float(L2["x0"]) + float(L2["x1"])) / 2
        d2 = round(seat + 0.4, 2)
        W2 = max(30.0, round(d2 + 20))
        locs.append({"id": "P3", "datum": "B", "type": "finger_plate", "x": round(xs, 1), "y": round(float(L2["y"]), 2),
                     "normal": [1, 0, 0], "width_mm": W2, "thick_mm": T, "top_z": round(float(L2["z"]) + 0.3 * d2, 2),
                     "slot_pts": [{"x": round(xs, 1), "y": round(float(L2["y"]), 2), "z": round(float(L2["z"]), 2),
                                   "dir": [1, 0, 0], "dia": d2}],
                     "dia_mm": d2, "hole_id": None, "face": None, "length_mm": None, "z": round(float(L2["z"]), 2),
                     "axis": "x", "slots": [], "floating": True,
                     "reason": "second leg rests in the U slot, on its collar where it has one"})
    for i, f in enumerate(child_f):
        loc = {"id": f"F{i + 1}", "datum": "C", "type": f["type"], "x": round(f["x"], 2), "y": round(f["y"], 2),
               "normal": [round(f["n"][0], 4), round(f["n"][1], 4), 0], "width_mm": round(f["W"], 1), "thick_mm": T,
               "slot_pts": f["slots"], "dia_mm": f["slots"][0]["dia"], "hole_id": None, "face": None, "length_mm": None,
               "z": f["slots"][0]["z"], "axis": "x", "slots": [], "floating": True,
               "reason": ("holds the child tube" + ("s" if len(f["slots"]) > 1 else "") + " at the end, at its own angle")}
        if f["type"] == "finger_plate":
            loc["top_z"] = round(f["top_z"], 2)
        else:
            loc["tab_z"] = round(f["tab_z"], 2)
            loc["tab_len"] = round(f["tab_len"], 1)
        locs.append(loc)

    # The plate: just bigger than the part and every finger.
    rects = child_rects + [_rect_of(l["x"], l["y"], (1.0, 0.0, 0.0), l["width_mm"], -T / 2, T / 2)
                           for l in locs if l["id"].startswith("P")]
    ex0 = min([0.0] + [r[0] for r in rects]) - 15
    ey0 = min([0.0] + [r[1] for r in rects]) - 15
    ex1 = max([bx] + [r[2] for r in rects]) + 15
    ey1 = max([by] + [r[3] for r in rects]) + 15
    holes: List[Dict[str, Any]] = []
    if inp.get("check_holes"):
        holes, ey0 = check_hole_row(kids, ey0)
    ex0 = math.floor(ex0 / 5.0) * 5.0
    ey0 = math.floor(ey0 / 5.0) * 5.0
    ex1 = ex0 + math.ceil((ex1 - ex0) / 5.0) * 5.0
    ey1 = ey0 + math.ceil((ey1 - ey0) / 5.0) * 5.0
    n = len(kids)
    n_f = len(locs)
    steps = ["Lay the main pipe in the U slots of its finger plates" + (", short leg on its own finger." if len(legs) > 1 else "."),
             "Fit each child tube into its hole in the main pipe, its end in its own finger's slot.",
             "Braze, let it cool, and lift the part straight up out of the open slots."]
    if holes:
        steps.append("Check it: stand the brazed part upside down with its tube ends in the row of holes "
                     "along the front; every end must drop in.")
    return {
        "fixture_type": "Brazing fixture, Denplex laser-cut finger plates", "stations": 1,
        "summary": (f"Main pipe Ø{od:g} in U slots on {sum(1 for l in locs if l['id'].startswith('P'))} finger plates, "
                    f"{n} child tube{'s' if n > 1 else ''} each held at the end in a slotted finger, cut to the tube's "
                    f"angle. All {n_f} fingers and the base are laser-cut from 10 mm MS and tab into the base. No clamps: "
                    "the part sits by its own weight and every joint is open to the torch."
                    + (" A row of holes along the front checks the part after brazing." if holes else "")),
        "plate": {"material": "MS", "thickness_mm": base_t, "lightening_cutouts": True, "tag_plate": False, "laser": True,
                  "extent": [ex0, ey0, ex1, ey1], "check_holes": holes},
        "pad_height_mm": pad, "locators": locs, "supports": [], "clamps": [],
        "poka_yoke": ("the short leg only fits its own finger, so the part cannot go in reversed" if len(legs) > 1
                      else "each tube end only fits its own finger's slot"),
        "cutting": {"kind": "none", "tool_dia_mm": 0, "ap_mm": 0, "ae_mm": 0, "fz_mm": 0, "teeth": 0,
                    "main_force_direction": ""},
        "access_notes": [f"Main pipe axis {axis_h:g} mm above the plate, so the torch reaches under every joint."],
        "risks": [], "inspection_points": ([f"Check-hole row: {len(holes)} holes for the tube ends"] if holes else []),
        "operator_steps": steps,
        "assumptions": _angle_note(inp) + ["Built from Denplex's laser-cut brazing fixtures; the AI was not needed.",
                        "Base and fingers 10 mm MS cut on the fiber laser; fingers tab into the base and are tack welded.",
                        "Part number laser-engraved on the base plate in place of a separate tag plate."],
        "open_questions": [], "notes": [], "source": "denplex_tube_template", "style": "finger",
        "_bbox": [bx, by, float(bb.get("z") or 0)],
    }


def _angle_note(inp: Dict[str, Any]) -> List[str]:
    a = inp.get("tube_angle") or {}
    if not a:
        return []
    if not a.get("lean_deg"):
        what = "child tubes stand at 90 degrees to the base, so every joint is brazed from the top"
    else:
        what = (f"child tubes lean {a['lean_deg']:g} degrees from upright, so the flux spreads, gravity keeps each "
                "child tube seated and the brazer sees the joints")
    how = (f"the part was turned {abs(a['turned_deg']):g} degrees about the main pipe" if a.get("turned_deg")
           else "the part sits as modelled")
    return [f"Part angle: {what}; {how} ({a.get('why')})."]


def tube_template(feat: Dict[str, Any], inp: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Denplex's standard brazing fixture for one main pipe with child tubes, built without the AI.
    Separate laser-cut finger plates are the usual way (brazing_style "finger", the default); the
    top bar on two end plates (the D-head fixture A16387NVUK) is used sometimes ("top_bar")."""
    style = str(inp.get("brazing_style") or "finger").lower()
    if style == "top_bar":
        s = _top_bar_template(feat, inp)
        if s:
            s["style"] = "top_bar"
            s["assumptions"] = _angle_note(inp) + list(s.get("assumptions") or [])
            if inp.get("check_holes"):
                ext = s["plate"]["extent"]
                holes, y0 = check_hole_row((feat.get("tubes") or {}).get("children") or [], ext[1])
                s["plate"]["check_holes"] = holes
                s["plate"]["extent"] = [ext[0], math.floor(y0 / 5.0) * 5.0, ext[2], ext[3]]
                s["operator_steps"].append("Check it: stand the brazed part upside down with its tube ends in the "
                                           "row of holes along the front; every end must drop in.")
        return s
    return _finger_template(feat, inp)



TEMPLATE_FIELDS = ("slot_pts", "normal", "top_z", "tab_z", "tab_len", "end_plates", "width_mm", "thick_mm")
PLATE_FIELDS = ("laser", "check_holes", "extent", "tag_plate", "lightening_cutouts")


def keep_template_fields(old: Dict[str, Any], new: Dict[str, Any]) -> Dict[str, Any]:
    """An AI revision returns only the fields its schema knows. Carry the built-in layout's own fields
    (finger slots, the top bar's drilled slots, the laser plate) over to the same element when the AI
    kept it, so a small asked change does not lose them."""
    if not old or not new:
        return new
    prev = {(l.get("id"), l.get("type")): l for l in old.get("locators") or []}
    for l in new.get("locators") or []:
        o = prev.get((l.get("id"), l.get("type")))
        if not o:
            continue
        for k in TEMPLATE_FIELDS:
            if l.get(k) in (None, [], "") and o.get(k) not in (None, [], ""):
                l[k] = o[k]
    op, np_ = old.get("plate") or {}, new.setdefault("plate", {})
    for k in PLATE_FIELDS:
        if np_.get(k) in (None, [], "") and op.get(k) not in (None, [], ""):
            np_[k] = op[k]
    for k in ("source", "style"):
        if old.get(k) and not new.get(k):
            new[k] = old[k]
    return new


def build_spec(scheme: Dict[str, Any], part_size: Tuple[float, float, float]) -> Dict[str, Any]:
    els: List[Dict[str, Any]] = []
    for l in scheme.get("locators") or []:
        els.append({"id": l.get("id"), "type": l.get("type"), "x": l.get("x"), "y": l.get("y"),
                    "dia_mm": l.get("dia_mm"), "face": l.get("face"), "length_mm": l.get("length_mm"),
                    "relief_deg": l.get("relief_deg"), "z": l.get("z"), "axis": l.get("axis"),
                    "slots": l.get("slots") or [], "slot_pts": l.get("slot_pts"), "end_plates": l.get("end_plates"),
                    "width_mm": l.get("width_mm"), "thick_mm": l.get("thick_mm"), "normal": l.get("normal"),
                    "top_z": l.get("top_z"), "tab_z": l.get("tab_z"), "tab_len": l.get("tab_len")})
    for s in scheme.get("supports") or []:
        els.append({"id": s.get("id"), "type": "work_support", "x": s.get("x"), "y": s.get("y"),
                    "dia_mm": s.get("dia_mm")})
    for c in scheme.get("clamps") or []:
        els.append({"id": c.get("id"), "type": c.get("type"), "x": c.get("x"), "y": c.get("y"), "z": c.get("z"),
                    "face": c.get("face"), "side": c.get("side"), "bore_mm": c.get("bore_mm"),
                    "toggle_style": c.get("toggle_style"), "stud_d": c.get("stud_d"), "cam_d": c.get("cam_d"),
                    "stud_xy": c.get("stud_xy"), "dims": c.get("dims"), "made": bool(c.get("made"))})
    plate = scheme.get("plate") or {}
    return {"part_bbox": list(part_size), "pad_height_mm": scheme.get("pad_height_mm") or 15,
            "stations": scheme.get("stations") or 1,
            "plate": {"thickness_mm": plate.get("thickness_mm") or 25, "material": plate.get("material") or "MS",
                      "margin_mm": 20, "lightening_cutouts": bool(plate.get("lightening_cutouts")),
                      "tag_plate": bool(plate.get("tag_plate")), "extent": plate.get("extent"),
                      "laser": bool(plate.get("laser")), "check_holes": plate.get("check_holes") or []}, "elements": els}


# ----------------------------------------------------------------------------- parts list and cost

DEFAULT_PARTS = [
    # key, name, unit (price and lead time are Denplex's to fill in)
    ("rest_pad", "Rest pad, hardened and ground (by diameter)"),
    ("round_pin", "Round locating pin, g6, hardened (by diameter)"),
    ("diamond_pin", "Diamond (relieved) locating pin, hardened (by diameter)"),
    ("side_stop", "Side stop with hardened insert (made in-house)"),
    ("v_block", "V-block / cradle (made in-house)"),
    ("work_support_hydraulic", "Hydraulic work support"),
    ("work_support", "Work support, mechanical / spring"),
    ("swing_clamp_hydraulic", "Hydraulic swing clamp (by bore)"),
    ("swing_clamp_pneumatic", "Pneumatic swing clamp (by bore)"),
    ("push_cylinder_hydraulic", "Hydraulic block cylinder (by bore)"),
    ("push_cylinder_pneumatic", "Pneumatic cylinder (by bore)"),
    ("toggle_clamp_vertical", "Toggle clamp, vertical hold-down"),
    ("toggle_clamp_horizontal", "Toggle clamp, horizontal hold-down"),
    ("toggle_clamp_push_pull", "Toggle clamp, push-pull"),
    ("strap_hardware", "Strap clamp hardware: stud, flange nut, spherical washers, spring (set)"),
    ("clamp_screw", "Clamp screw with swivel pad and tommy bar"),
    ("cam_hardware", "Cam pivot pin, circlips and screws (set)"),
    ("wedge_screw", "Wedge clamp screw with spring (set)"),
    ("hyd_manifold", "Hydraulic manifold, fittings and hoses"),
    ("pneu_valve", "Pneumatic valve, fittings and tubing"),
    ("eye_bolt", "Eye bolt M12"),
    ("fasteners", "SHCS, dowels and tags (set)"),
]


# Raw materials Denplex uses, with density (g/cc). Rates are Denplex's to fill in once.
DEFAULT_MATERIALS = [
    ("MS", 7.85), ("SS", 7.9), ("Brass", 8.5), ("Gunmetal", 8.8), ("Teflon (PTFE)", 2.2), ("Delrin (POM)", 1.41),
    ("Nylon", 1.14), ("Aluminium", 2.7), ("EN31", 7.81), ("EN9", 7.85), ("EN8", 7.85), ("EN19", 7.85),
    ("WPS", 7.85),
]


def default_materials() -> List[Dict[str, Any]]:
    return [{"name": n, "density": d, "rate_per_kg_inr": 0.0} for n, d in DEFAULT_MATERIALS]


def material_rate(settings: Dict[str, Any], name: str) -> Tuple[float, float]:
    """(rate per kg, density) for a material name like 'MS', 'EN8 (080M40), normalised' or 'Al 6061'."""
    name = (name or "").lower()
    aliases = {"al": "aluminium", "alu": "aluminium", "mild": "ms", "is2062": "ms", "is 2062": "ms",
               "ptfe": "teflon", "pom": "delrin", "acetal": "delrin", "stainless": "ss"}
    for k, v in aliases.items():
        if name.startswith(k):
            name = v
            break
    best = None
    for m in settings.get("materials") or []:
        mn = str(m.get("name") or "").lower()
        key = mn.split(" ")[0]
        if key and (name.startswith(key) or key.startswith(name.split(" ")[0] if name else "~")):
            best = m
            break
    rate = float((best or {}).get("rate_per_kg_inr") or 0)
    dens = float((best or {}).get("density") or 7.85)
    if not rate and name.startswith("ms"):
        rate = float(settings.get("plate_rate_per_kg_inr") or 0)      # the older single plate rate
    return rate, dens


def locator_made_parts(scheme: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Brazing / welding elements Denplex makes itself: cradle posts, the comb bar and its pillars, the tag."""
    out: List[Dict[str, Any]] = []
    pad = float(scheme.get("pad_height_mm") or 15)
    for l in scheme.get("locators") or []:
        t = l.get("type")
        dia = float(l.get("dia_mm") or 20)
        z = float(l.get("z") or dia / 2)
        if t == "cradle_post":
            w, d, h = max(16.0, round(dia + 4.5)), 16.0, pad + z + dia * 0.15
            out.append({"name": f"Cradle post for Ø{dia:g} tube", "size": f"{w:.0f} x {d:.0f} x {h:.0f} mm, U slot R{dia / 2:g}",
                        "qty": 1, "mass_kg": round(w * d * h * 7.85e-6, 2), "hours": 1.0, "material": "MS",
                        "for": [str(l.get("id"))]})
        elif t == "comb_bar":
            L = float(l.get("length_mm") or 200)
            n = len(l.get("slots") or [])
            hp = pad + z
            bw = float(l.get("width_mm") or max(25.0, dia + 12))
            bt = float(l.get("thick_mm") or 20)
            out.append({"name": "Comb bar", "size": f"{L:.0f} x {bw:.0f} x {bt:.0f} mm, {n} slots for Ø{dia:g}", "qty": 1,
                        "mass_kg": round(L * bw * bt * 7.85e-6, 2), "hours": round(1.5 + 0.2 * n, 1), "material": "MS",
                        "for": [str(l.get("id"))]})
            if l.get("end_plates"):
                out.append({"name": "End plate for top bar", "size": f"12 x {bw:.0f} x {hp:.0f} mm", "qty": 2,
                            "mass_kg": round(12 * bw * hp * 7.85e-6, 2), "hours": 0.5, "material": "MS",
                            "for": [str(l.get("id"))]})
                continue
            out.append({"name": "Pillar for comb bar", "size": f"30 x 30 x {hp:.0f} mm", "qty": 2,
                        "mass_kg": round(30 * 30 * hp * 7.85e-6, 2), "hours": 0.5, "material": "MS",
                        "for": [str(l.get("id"))]})
    if (scheme.get("plate") or {}).get("tag_plate"):
        out.append({"name": "Part-number tag plate", "size": "120 x 30 x 3 mm, engraved", "qty": 1,
                    "mass_kg": 0.08, "hours": 0.25, "material": "SS", "for": ["plate"]})
    # Identical parts (two posts for the same tube at the same height) are one line with a quantity.
    merged: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for m in out:
        k = (m["name"], m["size"])
        if k in merged:
            merged[k]["qty"] += m["qty"]
            merged[k]["for"] = merged[k]["for"] + m["for"]
        else:
            merged[k] = dict(m)
    return list(merged.values())


def default_parts() -> List[Dict[str, Any]]:
    return [{"key": k, "name": n, "unit_price_inr": 0.0, "lead_days": 0} for k, n in DEFAULT_PARTS]


def bom_and_cost(scheme: Dict[str, Any], inp: Dict[str, Any], build: Optional[Dict[str, Any]],
                 parts: List[Dict[str, Any]], settings: Dict[str, Any], machine_rate: float) -> Dict[str, Any]:
    pmap = {p["key"]: p for p in parts or []}
    st = max(1, int(scheme.get("stations") or 1))
    ctype = inp.get("clamping") or "manual"
    lines: List[Dict[str, Any]] = []

    def add(key, label, qty, size=""):
        p = pmap.get(key) or {}
        price = float(p.get("unit_price_inr") or 0)
        lines.append({"key": key, "item": label + (f", {size}" if size else ""), "qty": qty,
                      "unit_price_inr": price or None, "amount_inr": round(price * qty, 0) if price else None,
                      "lead_days": int(p.get("lead_days") or 0) or None})

    groups: Dict[Tuple[str, str], int] = {}
    n_brazing = 0
    for l in scheme.get("locators") or []:
        t = l.get("type")
        if t in ("cradle_post", "comb_bar") or t in LASER_TYPES:
            n_brazing += 1 if t == "cradle_post" else (0 if t in LASER_TYPES else 3)
            continue                      # made in-house: priced below by weight and hours, or laser cut
        size = f"Ø{l.get('dia_mm'):g}" if l.get("dia_mm") else ""
        groups[(t, size)] = groups.get((t, size), 0) + 1
    for s in scheme.get("supports") or []:
        key = "work_support_hydraulic" if ctype == "hydraulic" else "work_support"
        groups[(key, "")] = groups.get((key, ""), 0) + 1
    hw_keys = {"strap_clamp": "strap_hardware", "screw_clamp": "clamp_screw", "cam_clamp": "cam_hardware",
               "wedge_clamp": "wedge_screw"}
    for c in scheme.get("clamps") or []:
        t = c.get("type")
        if t in ("swing_clamp", "push_cylinder") and ctype in ("hydraulic", "pneumatic"):
            key, size = f"{t}_{ctype}", c.get("size") or ""
        elif t == "toggle_clamp":
            key, size = f"toggle_clamp_{c.get('toggle_style') or 'vertical'}", f"holding {c.get('holding_n') or '?'} N"
        elif t in hw_keys:
            key = hw_keys[t]
            size = f"M{c['stud_d']}" if c.get("stud_d") else (f"cam Ø{c['cam_d']}" if c.get("cam_d") else "")
        else:
            key, size = t, c.get("size") or ""
        groups[(key, size)] = groups.get((key, size), 0) + 1
    names = dict(DEFAULT_PARTS)
    for (key, size), q in groups.items():
        add(key, names.get(key, key.replace("_", " ")), q * st, size)
    if ctype == "hydraulic":
        add("hyd_manifold", names["hyd_manifold"], 1)
    elif ctype == "pneumatic":
        add("pneu_valve", names["pneu_valve"], 1)
    mass = float((build or {}).get("fixture_mass_kg") or 0)
    if mass > 25:
        add("eye_bolt", names["eye_bolt"], 2)
    laser = list((build or {}).get("laser_parts") or [])
    if not laser:
        add("fasteners", names["fasteners"], 1)

    # Sub-plate: material by weight, machining by hours at the machine's rate.
    plate = (build or {}).get("plate") or {}
    L, W, T = (float(plate.get(k) or 0) for k in ("length_mm", "width_mm", "thickness_mm"))
    pm = str((scheme.get("plate") or {}).get("material") or "MS")
    dens = 2.7 if pm.lower().startswith("al") else 7.85
    plate_kg = round(L * W * T / 1e6 * dens, 1) if L else 0.0
    rate_kg, dens_p = material_rate(settings, pm)
    if dens_p and L:
        plate_kg = round(L * W * T / 1e6 * dens_p, 1)
    lathe_rate = float(settings.get("lathe_rate_inr") or 0) or machine_rate
    drill_rate = float(settings.get("drilling_rate_inr") or 0) or machine_rate
    # Non-standard parts made in-house: material by weight plus machine hours.
    made = fm.made_parts_list(scheme, st)
    for m in locator_made_parts(scheme):
        made.append({**m, "qty": m["qty"] * st})
    made_hours = 0.0
    for m in made:
        mat = str(m.get("material") or "EN8")
        r_kg, _d = material_rate(settings, mat)
        if not r_kg and settings.get("steel_rate_per_kg_inr"):
            r_kg = float(settings["steel_rate_per_kg_inr"])
        hr = lathe_rate if "cam" in m["name"].lower() else machine_rate
        kg = round(float(m.get("mass_kg") or 0) * m["qty"], 2)
        h = round(float(m.get("hours") or 0) * m["qty"], 2)
        made_hours += h
        ok = bool(r_kg and hr)
        amt = kg * r_kg + h * hr
        lines.append({"key": "made_part", "item": f"Made in-house: {m['name']}, {m['size']}", "qty": m["qty"],
                      "unit_price_inr": round(amt / m["qty"], 0) if ok else None,
                      "amount_inr": round(amt, 0) if ok else None, "lead_days": None,
                      "made": True, "mass_kg": kg, "hours": h, "material": m.get("material")})
    if laser:
        # Laser-cut fixture: every part is steel by weight plus laser cutting by the metre; no machining.
        r_ms, _d = material_rate(settings, "MS")
        if not r_ms and settings.get("steel_rate_per_kg_inr"):
            r_ms = float(settings["steel_rate_per_kg_inr"])
        r_laser = float(settings.get("laser_rate_per_m_inr") or 0)
        labels = {"base": "base plate", "finger": "finger plate", "upright": "upright for an L finger",
                  "tab": "slotted tab for an L finger"}
        total_kg = 0.0
        for p in laser:
            q = int(p.get("qty") or 1)
            kg = round(float(p.get("mass_kg") or 0) * q, 2)
            cut = round(float(p.get("cut_m") or 0) * q, 2)
            total_kg += kg
            ok = bool(r_ms and r_laser)
            amt = kg * r_ms + cut * r_laser
            label = labels.get(str(p.get("name") or "").split("_")[0], "plate")
            thk = float(p.get("thickness_mm") or 10)
            lines.append({"key": "laser_part", "item": f"Laser-cut {label}, MS {thk:g} mm, {p.get('size')} mm "
                                                       f"({kg:g} kg, {cut:g} m of cut)",
                          "qty": q, "unit_price_inr": round(amt / q, 0) if ok else None,
                          "amount_inr": round(amt, 0) if ok else None, "lead_days": None,
                          "laser": True, "mass_kg": kg, "cut_m": cut, "file": p.get("file")})
        base = sum(l["amount_inr"] for l in lines if l["amount_inr"] is not None)
        for key, label in (("design_pct", "Design"), ("development_assembly_pct", "Development and assembly"),
                           ("transport_pct", "Transport")):
            pct = float(settings.get(key) or 0)
            if pct:
                lines.append({"key": key, "item": f"{label} ({pct:g}% of parts and cutting)", "qty": 1,
                              "unit_price_inr": None, "amount_inr": round(base * pct / 100.0, 0), "lead_days": None})
        priced = [l for l in lines if l["amount_inr"] is not None]
        missing = [l["item"] for l in lines if l["amount_inr"] is None]
        leads = [l["lead_days"] for l in lines if l.get("lead_days")]
        return {"lines": lines, "total_known_inr": round(sum(l["amount_inr"] for l in priced), 0), "unpriced": missing,
                "lead_time_days": (max(leads) + 3) if leads else None, "machining_hours": 0.0,
                "plate_kg": round(total_kg, 1), "made_parts": made, "made_hours": round(made_hours, 1),
                "laser": True, "laser_cut_m": round(sum(l["cut_m"] for l in lines if l.get("laser")), 2),
                "missing_rates": [n for n, v in (("MS rate per kg", r_ms), ("Laser cutting per metre", r_laser)) if not v]}
    n_mount = (sum(groups.values()) + n_brazing) * st
    cutouts = bool((scheme.get("plate") or {}).get("lightening_cutouts"))
    hours = round(1.5 + 0.15 * n_mount + (1.0 if ctype == "hydraulic" else 0.0) + (1.0 if L > 600 else 0.0)
                  + (0.5 if cutouts else 0.0), 1)
    drill_h = round(0.1 * n_mount + 0.5, 1)
    lines.insert(0, {"key": "plate_material", "item": f"Sub-plate {pm} {L:.0f} x {W:.0f} x {T:.0f} mm ({plate_kg} kg)",
                     "qty": 1, "unit_price_inr": None, "amount_inr": round(plate_kg * rate_kg, 0) if rate_kg else None,
                     "lead_days": None})
    lines.insert(1, {"key": "machining", "item": f"Plate machining, facing and pockets ({hours} h)",
                     "qty": hours, "unit_price_inr": machine_rate or None,
                     "amount_inr": round(hours * machine_rate, 0) if machine_rate else None, "lead_days": None})
    lines.insert(2, {"key": "drilling", "item": f"Plate drilling, tapping and dowel holes ({drill_h} h)",
                     "qty": drill_h, "unit_price_inr": drill_rate or None,
                     "amount_inr": round(drill_h * drill_rate, 0) if drill_rate else None, "lead_days": None})
    hours = round(hours + drill_h, 1)
    # Percentages on top of the priced lines: design, development and assembly, transport.
    base = sum(l["amount_inr"] for l in lines if l["amount_inr"] is not None)
    for key, label in (("design_pct", "Design"), ("development_assembly_pct", "Development and assembly"),
                       ("transport_pct", "Transport")):
        pct = float(settings.get(key) or 0)
        if pct:
            lines.append({"key": key, "item": f"{label} ({pct:g}% of parts and machining)", "qty": 1,
                          "unit_price_inr": None, "amount_inr": round(base * pct / 100.0, 0), "lead_days": None})
    priced = [l for l in lines if l["amount_inr"] is not None]
    missing = [l["item"] for l in lines if l["amount_inr"] is None]
    total = round(sum(l["amount_inr"] for l in priced), 0)
    leads = [l["lead_days"] for l in lines if l.get("lead_days")]
    lead = (max(leads) if leads else 0) + math.ceil((hours + made_hours) / 8) + 3 if leads else None
    return {"lines": lines, "total_known_inr": total, "unpriced": missing, "lead_time_days": lead,
            "machining_hours": hours, "plate_kg": plate_kg, "made_parts": made,
            "made_hours": round(made_hours, 1)}


# ----------------------------------------------------------------------------- AI calls

class FixtureAIError(Exception):
    def __init__(self, status: int, message: str, info: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.info = info          # tokens and cost when the call ran and was billed


_BLANK_TO_NONE = {
    "locators": ("dia_mm", "hole_id", "face", "length_mm", "z", "axis"),
    "supports": ("dia_mm",),
    "clamps": ("toggle_style", "face", "side"),
}
_CUT_BLANK = ("tool_dia_mm", "ap_mm", "ae_mm", "fz_mm", "teeth", "main_force_direction")


def clean_blanks(scheme: Dict[str, Any]) -> Dict[str, Any]:
    """Turn the schema's "" and 0 placeholders back into None, so 'not set' reads as not set."""
    for group, keys in _BLANK_TO_NONE.items():
        for item in scheme.get(group) or []:
            for k in keys:
                if item.get(k) in ("", 0, 0.0):
                    item[k] = None
    cut = scheme.get("cutting")
    if isinstance(cut, dict):
        for k in _CUT_BLANK:
            if cut.get(k) in ("", 0, 0.0):
                cut[k] = None
    return scheme


def cost_usd(model: str, usage: Dict[str, Any]) -> Optional[float]:
    price = PRICE_PER_MTOK.get(model)
    if not price or not usage:
        return None
    inp = (usage.get("input_tokens") or 0) + (usage.get("cache_creation_input_tokens") or 0) * 1.25 \
        + (usage.get("cache_read_input_tokens") or 0) * 0.1
    out = usage.get("output_tokens") or 0
    return round(inp / 1e6 * price[0] + out / 1e6 * price[1], 4)


async def ask_scheme(api_key: str, base_url: str, content: List[Dict[str, Any]],
                     model: Optional[str] = None, effort: Optional[str] = None) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """One structured design call. Returns (scheme, info with tokens and cost)."""
    import anthropic

    model = model or FIXTURE_MODEL
    effort = effort or FIXTURE_EFFORT
    client = anthropic.AsyncAnthropic(api_key=api_key, base_url=base_url or None, max_retries=2, timeout=900.0)
    output_config: Dict[str, Any] = {"format": {"type": "json_schema", "schema": SCHEME_SCHEMA}}
    if effort and not any(old in model for old in ("-4-5", "-4-1", "-4-0", "claude-3")):
        output_config["effort"] = effort
    kw: Dict[str, Any] = {}
    if model in _FALLBACK_MODELS:
        kw = {"betas": [FALLBACK_BETA], "fallbacks": "default"}

    async def _run(cfg, sys_text):
        async with client.beta.messages.stream(model=model, max_tokens=MAX_TOKENS, system=sys_text,
                                               messages=[{"role": "user", "content": content}],
                                               output_config=cfg, **kw) as stream:
            return await stream.get_final_message()

    try:
        try:
            msg = await _run(output_config, SYSTEM)
        except anthropic.BadRequestError as e:
            text = (getattr(e, "message", "") or str(e)).lower()
            logging.getLogger(__name__).warning("fixture AI request refused (%s); retrying without the schema",
                                                (getattr(e, "message", "") or str(e))[:500])
            if "schema" not in text and "format" not in text and "output_config" not in text:
                raise
            cfg = {k: v for k, v in output_config.items() if k != "format"}
            msg = await _run(cfg, SYSTEM + "\n\nAnswer with ONE JSON object only, matching this JSON schema:\n"
                             + json.dumps(SCHEME_SCHEMA))
    except anthropic.AuthenticationError:
        raise FixtureAIError(503, "The Anthropic API key was refused. Check ANTHROPIC_API_KEY in the backend settings.")
    except (anthropic.PermissionDeniedError, anthropic.NotFoundError):
        raise FixtureAIError(503, f"This API key cannot use the model {model}. Set FIXTURE_MODEL to a model it can use.")
    except anthropic.RateLimitError:
        raise FixtureAIError(429, "The AI service is busy or the usage limit was reached. Try again in a minute.")
    except anthropic.BadRequestError as e:
        raise FixtureAIError(400, f"The AI service rejected the request: {(getattr(e, 'message', '') or str(e))[:300]}")
    except anthropic.APIConnectionError:
        raise FixtureAIError(502, "Could not reach the AI service. Try again.")
    except anthropic.APIStatusError as e:
        raise FixtureAIError(502, f"AI service error {e.status_code}. Try again.")

    usage = msg.usage.model_dump() if getattr(msg, "usage", None) else {}
    used = getattr(msg, "model", None) or model
    info = {"model": used, "input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens"),
            "cost_usd": cost_usd(used, usage) or cost_usd(model, usage) or 0.0}
    if msg.stop_reason == "refusal":
        raise FixtureAIError(422, "The AI declined this request. Check the files and notes, then try again.", info)
    if msg.stop_reason == "max_tokens":
        raise FixtureAIError(422, "The AI's answer was cut off before it finished. Press Try again; if it happens "
                                  "again, tell Denplex's admin.", info)
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
    try:
        data = json.loads(text)
    except Exception:
        s, e = text.find("{"), text.rfind("}")
        try:
            data = json.loads(text[s:e + 1])
        except Exception:
            raise FixtureAIError(502, "The AI answer could not be read. Try again.", info)
    return clean_blanks(data), info


MAX_REFERENCES = 4


def _attach(content: List[Dict[str, Any]], data: str, mime: str):
    b64 = (data or "").split(",")[-1]
    if not b64:
        return
    mt = mime or "image/png"
    if mt == "application/pdf":
        content.append({"type": "document", "source": {"type": "base64", "media_type": mt, "data": b64}})
    else:
        content.append({"type": "image", "source": {"type": "base64", "media_type": mt, "data": b64}})


def design_content(inp: Dict[str, Any], feat: Dict[str, Any], machine: Optional[Dict[str, Any]],
                   part_views: List[str], drawing: Optional[Dict[str, str]],
                   references: Optional[List[Dict[str, str]]] = None) -> List[Dict[str, Any]]:
    op = (inp.get("operation") or "").lower()
    content: List[Dict[str, Any]] = []
    refs = [r for r in (references or []) if r.get("data")][:MAX_REFERENCES]
    for r in refs:
        _attach(content, r["data"], r.get("mime") or "image/png")
    if refs:
        notes = [f"- reference {i + 1}: {r['note'][:200]}" for i, r in enumerate(refs) if (r.get("note") or "").strip()]
        content.append({"type": "text", "text": (
            f"The {len(refs)} attachment(s) above are Denplex's own fixtures or concept sketches for similar parts. "
            "Use the SAME concept: the same kind of base, supports, locating and holding, the same build style and "
            "the same made parts. Change only what this part needs (sizes, positions, number of tubes or slots, "
            "heights). Do not invent a new concept unless the reference cannot hold this part; if so, say why in "
            "the notes." + ("\n" + "\n".join(notes) if notes else ""))})
    if drawing and drawing.get("data"):
        _attach(content, drawing["data"], drawing.get("mime") or "image/png")
    for v in (part_views or [])[:3]:
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": v}})
    content.append({"type": "text", "text": "\n\n".join([
        PACKS.get(op, PACK_MACHINING),
        "THE JOB\n" + job_text(inp, machine),
        "THE PART (oriented on its datums)\n" + features_text(feat, inp),
        ("The pictures are renders of the oriented part (iso, top, right)." if part_views else "")
        + (" The attachment just before these renders is the customer's drawing: use it for tolerances and "
           "finished holes." if drawing else ""),
        "Design the fixture now. Return the scheme as JSON.",
    ])})
    return content


def fix_content(inp, feat, machine, scheme, findings, request: Optional[str] = None) -> List[Dict[str, Any]]:
    """A follow-up call with no pictures: the current scheme plus what to change. Cheap on purpose."""
    op = (inp.get("operation") or "").lower()
    errs = [f for f in findings if f.get("severity") in (ERROR, WARN)]
    parts = [PACKS.get(op, PACK_MACHINING), "THE JOB\n" + job_text(inp, machine),
             "THE PART (oriented on its datums)\n" + features_text(feat, inp),
             "YOUR CURRENT SCHEME (JSON)\n" + json.dumps(_strip(scheme), ensure_ascii=False)]
    if errs:
        parts.append("THE CHECKS FOUND THESE PROBLEMS. Fix every ERROR; fix a WARN if it is cheap to:\n"
                     + "\n".join(f"- {f['severity']} {f['rule']}: {f['message']}" for f in errs))
    if request:
        parts.append("THE ENGINEER ASKS FOR THIS CHANGE (change only what it needs; keep the rest exactly):\n" + request)
    parts.append("Return the complete corrected scheme as JSON.")
    return [{"type": "text", "text": "\n\n".join(parts)}]


def _strip(scheme: Dict[str, Any]) -> Dict[str, Any]:
    """The scheme as the AI wrote it, without the values the ERP added."""
    s = json.loads(json.dumps(scheme))
    s.pop("clamp_notes", None)
    s.pop("_bbox", None)
    for c in s.get("clamps") or []:
        for k in ("bore_mm", "force_n", "size", "made", "stud_d", "cam_d", "dims", "stud_xy", "holding_n",
                  "calc", "strength", "made_parts", "hardware", "material", "torque_nm"):
            c.pop(k, None)
    for l in s.get("locators") or []:
        l.pop("relief_deg", None)
    return s


def part_size_of(feat: Optional[Dict[str, Any]], inp: Dict[str, Any]) -> Tuple[float, float, float]:
    if feat and feat.get("bbox_mm"):
        b = feat["bbox_mm"]
        return float(b["x"]), float(b["y"]), float(b["z"])
    d = inp.get("part_size_mm") or {}
    return float(_f(d.get("x"), 100.0)), float(_f(d.get("y"), 100.0)), float(_f(d.get("z"), 50.0))


def part_mass_kg(feat: Optional[Dict[str, Any]], inp: Dict[str, Any]) -> float:
    vol = (feat or {}).get("volume_cm3")
    kc11, _mc, mat = material_kc(inp.get("material") or "")
    dens = 7.85
    if mat in ("al", "alum", "6061", "6082", "7075"):
        dens = 2.7
    elif kc11 <= 200:
        dens = 1.0
    elif mat in ("brass", "bronze", "copper", "cu"):
        dens = 8.6
    elif kc11 in (1100.0, 1400.0):
        dens = 7.2
    if vol:
        return round(float(vol) * dens / 1000.0, 2)
    x, y, z = part_size_of(feat, inp)
    return round(x * y * z / 1000.0 * dens / 1000.0 * 0.5, 2)


def finalise(scheme, feat, inp, machine, build, cut=None) -> Dict[str, Any]:
    """Everything the ERP computes around a scheme: forces, clamp sizes, checks."""
    size = part_size_of(feat, inp)
    cut = cut or cutting_force(inp, scheme, size)
    normalise_clamps(scheme, inp)
    calc = size_clamps(inp, scheme, cut, part_mass_kg(feat, inp), size)
    checks = run_checks(scheme, feat, inp, machine, build, size, calc)
    return {"cutting": cut, "clamping": calc, "checks": checks}


def ai_cost_inr(usd: float, rate: float) -> float:
    return round((usd or 0) * (rate or 88.0), 1)


def estimate_first_run_inr(rate: float, has_drawing: bool, n_views: int, n_refs: int = 0) -> Dict[str, float]:
    """A rough figure shown before the first run, so nobody is surprised.

    Typical sizes: about 9k tokens of rules and part data, about 1.6k per picture, a drawing page
    about 3k; the answer with its reasoning runs 8-14k tokens. A fix round sends no pictures.
    """
    p_in, p_out = PRICE_PER_MTOK.get(FIXTURE_MODEL, (4.0, 20.0))
    tin = 9000 + 1600 * (n_views + n_refs) + (3000 if has_drawing else 0)
    first = (tin * p_in + 11000 * p_out) / 1e6
    fix = ((9000) * p_in + 8000 * p_out) / 1e6
    return {"first_inr": round(first * rate, 0), "fix_or_revision_inr": round(fix * rate, 0),
            "worst_case_three_runs_inr": round((first + 2 * fix) * rate, 0)}
