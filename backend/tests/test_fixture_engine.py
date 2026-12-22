"""Tests for fixture_engine: the arithmetic and checks that wrap the AI's scheme.

The part is a real STEP read by the CAD service (a pump-housing-like casting: 214 x 168 flange
with two reamed 16 mm holes, a body on top with a 62 mm bore machined in this setup), saved as
JSON so these tests need neither CadQuery nor the AI.
"""
import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fixture_engine as fe  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FEAT = json.load(open(os.path.join(HERE, "fixture_housing_features.json")))

INP = {
    "part_name": "Pump housing", "material": "FG260", "operation": "milling",
    "machine_id": "m1", "clamping": "hydraulic", "pressure_bar": 70, "batch_qty": 400,
    "datums": {"a": "F1", "b": "F5", "c": "F6"},
    "machined_faces": ["F3"], "machined_holes": ["H1"], "part_tol_mm": 0.05,
    "tool_dia_mm": 63, "ap_mm": 2,
}
MACHINE = {"name": "Cosmos VMC", "travel_x_mm": 1300, "travel_y_mm": 700, "travel_z_mm": 700}

# What a good answer looks like: 3 pads under the flange, round + diamond pin in the reamed
# holes, two swing clamps on the flange over pads A1/A2, a work support under the bore.
GOOD = {
    "fixture_type": "Hydraulic milling fixture", "summary": "x", "stations": 1,
    "plate": {"material": "MS", "thickness_mm": 30}, "pad_height_mm": 15,
    "locators": [
        {"id": "A1", "datum": "A", "type": "rest_pad", "x": 15, "y": 84, "dia_mm": 20, "hole_id": None,
         "face": None, "length_mm": None, "floating": False, "reason": ""},
        {"id": "A2", "datum": "A", "type": "rest_pad", "x": 199, "y": 40, "dia_mm": 20, "hole_id": None,
         "face": None, "length_mm": None, "floating": False, "reason": ""},
        {"id": "A3", "datum": "A", "type": "rest_pad", "x": 199, "y": 128, "dia_mm": 20, "hole_id": None,
         "face": None, "length_mm": None, "floating": False, "reason": ""},
        {"id": "P1", "datum": "B", "type": "round_pin", "x": 0, "y": 0, "dia_mm": None, "hole_id": "H2",
         "face": None, "length_mm": None, "floating": False, "reason": ""},
        {"id": "P2", "datum": "C", "type": "diamond_pin", "x": 0, "y": 0, "dia_mm": None, "hole_id": "H3",
         "face": None, "length_mm": None, "floating": False, "reason": ""},
    ],
    "supports": [],
    "clamps": [
        {"id": "C1", "type": "swing_clamp", "x": 12, "y": 84, "z": 20, "face": None, "side": None,
         "pushes_onto": "A1", "bears_on": "flange", "reason": ""},
        {"id": "C2", "type": "swing_clamp", "x": 202, "y": 40, "z": 20, "face": None, "side": None,
         "pushes_onto": "A2", "bears_on": "flange", "reason": ""},
        {"id": "C3", "type": "swing_clamp", "x": 202, "y": 128, "z": 20, "face": None, "side": None,
         "pushes_onto": "A3", "bears_on": "flange", "reason": ""},
    ],
    "poka_yoke": "the two flange holes are diagonal, so a reversed part will not drop onto the pins",
    "cutting": {"kind": "face_mill", "tool_dia_mm": 63, "ap_mm": 2, "ae_mm": 50, "fz_mm": 0.12, "teeth": 5,
                "main_force_direction": "-x"},
    "access_notes": [], "risks": [], "inspection_points": [], "operator_steps": [], "assumptions": [],
    "open_questions": [],
}
BUILD = {"plate": {"length_mm": 330, "width_mm": 240, "thickness_mm": 30}, "overall_mm": {"z": 137},
         "fixture_mass_kg": 21.5}


def run(scheme, inp=INP, machine=MACHINE, build=BUILD):
    s = copy.deepcopy(scheme)
    out = fe.finalise(s, FEAT, inp, machine, build)
    return s, out


def errors(out):
    return [f for f in out["checks"]["findings"] if f["severity"] == "ERROR"]


def test_good_scheme_passes_every_hard_check():
    s, out = run(GOOD)
    assert errors(out) == [], errors(out)


def test_pins_snap_to_the_real_holes():
    s, _ = run(GOOD)
    p1 = next(l for l in s["locators"] if l["id"] == "P1")
    p2 = next(l for l in s["locators"] if l["id"] == "P2")
    assert (p1["x"], p1["y"], p1["dia_mm"]) == (18.0, 18.0, 16.0)
    assert (p2["x"], p2["y"]) == (196.0, 150.0)
    assert abs(p2["relief_deg"] - 36.4) < 0.5        # relief along the line between the holes


def test_pin_in_an_invented_hole_is_an_error():
    bad = copy.deepcopy(GOOD)
    bad["locators"][3]["hole_id"] = "H9"
    _, out = run(bad)
    assert any(f["rule"] == "LOCATING/pin-in-hole" for f in errors(out))


def test_pin_in_the_hole_being_machined_is_an_error():
    bad = copy.deepcopy(GOOD)
    bad["locators"][3]["hole_id"] = "H1"
    _, out = run(bad)
    assert any("machined in this setup" in f["message"] for f in errors(out))


def test_clamp_in_the_tool_path_is_an_error():
    bad = copy.deepcopy(GOOD)
    bad["clamps"][0].update({"x": 60, "y": 84, "z": 92})     # on the top face being milled
    _, out = run(bad)
    assert any(f["rule"] == "ACCESS/tool-path" for f in errors(out))


def test_two_clamps_are_sized_bigger_than_three():
    _, three = run(GOOD)
    two = copy.deepcopy(GOOD)
    two["clamps"] = two["clamps"][:2]
    s2, out2 = run(two)
    assert out2["clamping"]["per_clamp_required_n"] > three["clamping"]["per_clamp_required_n"]
    assert out2["clamping"]["f_clamp_n"] >= out2["clamping"]["required_n"]
    assert all(c.get("bore_mm") for c in s2["clamps"])


def test_too_few_manual_clamps_for_the_cut_is_an_error():
    weak = dict(INP, clamping="manual", ap_mm=6, tool_dia_mm=100)
    one = copy.deepcopy(GOOD)
    one["clamps"] = one["clamps"][:1]
    one["clamps"][0]["type"] = "toggle_clamp"
    _, out = run(one, inp=weak)
    assert any(f["rule"] == "CLAMPING/force" for f in errors(out))


def test_plate_bigger_than_the_machine_is_an_error():
    _, out = run(GOOD, build={**BUILD, "plate": {"length_mm": 1500, "width_mm": 800, "thickness_mm": 30}})
    assert any(f["rule"] == "MACHINE/fit" for f in errors(out))


def test_push_cylinder_needs_an_opposite_stop():
    bad = copy.deepcopy(GOOD)
    bad["clamps"].append({"id": "C4", "type": "push_cylinder", "x": 214, "y": 84, "z": 10, "face": "+x",
                          "side": None, "pushes_onto": "S1", "bears_on": "flange", "reason": ""})
    _, out = run(bad)
    assert any("no side stop" in f["message"] for f in errors(out))


def test_readiness_blocks_until_the_design_inputs_are_given():
    r = fe.readiness({}, FEAT)
    assert not r["ready"] and len(r["missing"]) >= 5
    assert fe.readiness(INP, FEAT)["ready"]
    no_machined = dict(INP, machined_faces=[], machined_holes=[])
    assert not fe.readiness(no_machined, FEAT)["ready"]


def test_cutting_force_is_plausible_for_face_milling_cast_iron():
    f = fe.cutting_force(INP, GOOD, (214, 168, 92))
    assert 300 < f["force_n"] < 3000, f


def test_bom_lists_every_element_and_flags_unpriced_items():
    s, out = run(GOOD)
    bom = fe.bom_and_cost(s, INP, BUILD, fe.default_parts(), {}, 900.0)
    items = " ".join(l["item"] for l in bom["lines"])
    assert "Rest pad" in items and "Diamond" in items and "swing clamp" in items.lower()
    assert bom["unpriced"], "no prices set yet, so lines must be listed as unpriced"
    machining = next(l for l in bom["lines"] if l["key"] == "machining")
    assert machining["amount_inr"] == round(machining["qty"] * 900.0, 0)


def test_build_spec_carries_clamp_bores():
    s, _ = run(GOOD)
    spec = fe.build_spec(s, (214, 168, 92))
    clamps = [e for e in spec["elements"] if e["type"] == "swing_clamp"]
    assert clamps and all(e["bore_mm"] for e in clamps)


def test_schema_is_strict():
    def walk(n):
        if isinstance(n, dict):
            if n.get("type") == "object":
                assert n.get("additionalProperties") is False
                assert set(n["required"]) == set(n["properties"])
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    walk(fe.SCHEME_SCHEMA)
