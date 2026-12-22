import math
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
import fixture_manual as fm  # noqa: E402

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
    assert not r["ready"] and len(r["missing"]) >= 4
    assert fe.readiness(INP, FEAT)["ready"]
    no_machined = dict(INP, machined_faces=[], machined_holes=[])
    assert not fe.readiness(no_machined, FEAT)["ready"]
    # a few words instead of ticks are enough
    assert fe.readiness(dict(no_machined, machined_text="face mill the top"), FEAT)["ready"]


def test_machine_and_datums_are_optional():
    loose = dict(INP, machine_id="", datums={})
    feat = dict(FEAT, suggested_datums={"a": "F1", "b": "F5", "c": None})
    r = fe.readiness(loose, feat)
    assert r["ready"], r
    assert any("No machine chosen" in w for w in r["warnings"])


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


# ----------------------------------------------------------------------------- manual clamping

MANUAL = dict(INP, clamping="manual", pressure_bar=None, make_or_buy="made")


def _with_types(t, **extra):
    s = copy.deepcopy(GOOD)
    for c in s["clamps"]:
        c["type"] = t
        c.update(extra)
    return s


def test_manual_strap_clamps_are_sized_and_strength_checked():
    s, out = run(_with_types("strap_clamp"), inp=MANUAL)
    assert not errors(out), errors(out)
    for c in s["clamps"]:
        assert c["made"] and c["stud_d"] in (10, 12, 16, 20, 24)
        assert c["strength"]["ok"] and c["strength"]["stress_mpa"] <= c["strength"]["allow_mpa"]
        assert c["dims"]["strap_t"] in (10, 12, 16, 20, 25, 32, 40, 50)
        assert c["force_n"] >= out["clamping"]["per_clamp_required_n"]
    assert out["clamping"]["f_clamp_n"] >= out["clamping"]["required_n"]


def test_strap_force_follows_the_lever_rule():
    c = {"id": "C1", "type": "strap_clamp", "x": 12, "y": 84, "z": 20}
    r = fm.size_manual(c, 1.0, (214, 168, 92))          # tiny need: smallest stud
    fs = fm.STRAP_TORQUE[10] / (0.2 * 0.010)
    a, b = r["dims"]["a_mm"], r["dims"]["b_mm"]
    assert abs(r["force_n"] - round(fs * b / (a + b))) <= 1


def test_swing_clamps_become_strap_clamps_with_manual_clamping():
    s, out = run(GOOD, inp=MANUAL)
    assert all(c["type"] == "strap_clamp" for c in s["clamps"])
    assert any(f["rule"] == "CLAMPING/type" for f in out["checks"]["findings"])


def test_toggle_clamp_uses_exerted_force_not_holding_capacity():
    c = {"id": "T1", "type": "toggle_clamp", "toggle_style": "vertical", "x": 12, "y": 84, "z": 20}
    fm.size_manual(c, 500.0, (214, 168, 92))
    assert c["holding_n"] * 0.3 == c["force_n"] and c["force_n"] >= 500
    assert not c["made"]


def test_toggle_clamps_cannot_hold_a_heavy_milling_cut():
    weak = dict(MANUAL, make_or_buy="bought", ap_mm=4)
    _, out = run(_with_types("toggle_clamp", toggle_style="vertical"), inp=weak)
    assert any(f["rule"] == "CLAMPING/force" for f in errors(out))


def test_overreaching_strap_fails_the_strength_check():
    c = {"id": "C1", "type": "strap_clamp", "x": 100, "y": 84, "z": 20, "side": "-x"}   # 100 mm reach
    fm.size_manual(c, 60000.0, (214, 168, 92), "MS")
    assert not c["strength"]["ok"]


def test_side_screw_and_wedge_clamps_need_an_opposite_stop():
    bad = copy.deepcopy(GOOD)
    bad["clamps"][0].update(type="wedge_clamp", face="+x")
    bad["clamps"][1].update(type="screw_clamp", face="+y")
    _, out = run(bad, inp=MANUAL)
    msgs = " ".join(f["message"] for f in errors(out))
    assert "wedge clamp C1" in msgs and "screw clamp C2" in msgs


def test_bom_lists_made_parts_and_hardware():
    s, out = run(_with_types("strap_clamp"), inp=MANUAL)
    bom = fe.bom_and_cost(s, MANUAL, BUILD, fe.default_parts(),
                          {"steel_rate_per_kg_inr": 90}, 900.0)
    made = [l for l in bom["lines"] if l.get("made")]
    assert any("Strap M" in l["item"] for l in made) and any("Heel block" in l["item"] for l in made)
    assert all(l["amount_inr"] for l in made)
    assert any(l["key"] == "strap_hardware" for l in bom["lines"])
    assert bom["made_hours"] > 0


def test_build_spec_carries_made_clamp_dimensions():
    s, _ = run(_with_types("strap_clamp"), inp=MANUAL)
    spec = fe.build_spec(s, (214, 168, 92))
    els = [e for e in spec["elements"] if e["type"] == "strap_clamp"]
    assert els and all(e["made"] and e["stud_xy"] and e["dims"]["strap_t"] for e in els)


def test_strip_removes_erp_values():
    s, _ = run(_with_types("strap_clamp"), inp=MANUAL)
    st = fe._strip(s)
    assert "clamp_notes" not in st and all("dims" not in c and "strength" not in c for c in st["clamps"])


def test_type_change_note_is_kept_once_across_reruns_and_dropped_after_an_edit():
    s = copy.deepcopy(GOOD)
    fe.finalise(s, FEAT, MANUAL, MACHINE, None)
    out = fe.finalise(s, FEAT, MANUAL, MACHINE, BUILD)
    notes = [f for f in out["checks"]["findings"] if f["rule"] == "CLAMPING/type"]
    assert len(notes) == 3
    s["clamps"][0]["type"] = "cam_clamp"          # the engineer changes one clamp by hand
    out = fe.finalise(s, FEAT, MANUAL, MACHINE, BUILD)
    assert len([f for f in out["checks"]["findings"] if f["rule"] == "CLAMPING/type"]) == 2


def test_schema_has_no_union_types():
    # Union types ("type": [x, "null"]) make the API's compiled grammar too big; keep none.
    found = []

    def walk(n, path):
        if isinstance(n, dict):
            if isinstance(n.get("type"), list) or "anyOf" in n:
                found.append(path)
            for k, v in (n.get("properties") or {}).items():
                walk(v, f"{path}.{k}")
            if n.get("items"):
                walk(n["items"], path + "[]")
    walk(fe.SCHEME_SCHEMA, "")
    assert not found, found


def test_blank_placeholders_become_none():
    s = {"locators": [{"id": "A1", "x": 0, "y": 0, "dia_mm": 0, "hole_id": "", "face": "", "length_mm": 0}],
         "supports": [{"dia_mm": 0}], "clamps": [{"face": "", "side": "", "toggle_style": "", "x": 0}],
         "cutting": {"tool_dia_mm": 0, "teeth": 0, "main_force_direction": ""}}
    fe.clean_blanks(s)
    l = s["locators"][0]
    assert l["x"] == 0 and l["dia_mm"] is None and l["hole_id"] is None and l["face"] is None
    assert s["clamps"][0]["face"] is None and s["clamps"][0]["x"] == 0
    assert s["cutting"]["teeth"] is None and s["cutting"]["main_force_direction"] is None


def test_rates_materials_and_percentages_price_the_fixture():
    settings = {"materials": [{"name": "MS", "density": 7.85, "rate_per_kg_inr": 80},
                              {"name": "EN8", "density": 7.85, "rate_per_kg_inr": 95},
                              {"name": "SS", "density": 7.9, "rate_per_kg_inr": 250}],
                "drilling_rate_inr": 400, "lathe_rate_inr": 500,
                "design_pct": 10, "development_assembly_pct": 5, "transport_pct": 2}
    s, _ = run(_with_types("strap_clamp"), inp=MANUAL)
    bom = fe.bom_and_cost(s, MANUAL, BUILD, fe.default_parts(), settings, 900.0)
    by = {l["key"]: l for l in bom["lines"]}
    assert by["plate_material"]["amount_inr"] > 0 and by["drilling"]["amount_inr"] > 0
    made = [l for l in bom["lines"] if l.get("made")]
    assert made and all(l["amount_inr"] for l in made)
    assert by["design_pct"]["amount_inr"] > by["transport_pct"]["amount_inr"] > 0


def test_material_rate_matches_names_and_aliases():
    st = {"materials": fe.default_materials(), "plate_rate_per_kg_inr": 75}
    for m in st["materials"]:
        m["rate_per_kg_inr"] = 1 + len(m["name"])
    assert fe.material_rate(st, "Al 6061")[1] == 2.7
    assert fe.material_rate(st, "EN8 (080M40), normalised")[0] == 1 + len("EN8")
    assert fe.material_rate(st, "Delrin")[1] == 1.41
    st["materials"][0]["rate_per_kg_inr"] = 0
    assert fe.material_rate(st, "MS")[0] == 75          # falls back to the older plate rate


BRAZE_INP = {"part_name": "D-header", "material": "Copper", "operation": "brazing", "clamping": "manual",
             "batch_qty": 8, "datums": {"a": "F1", "b": "F5"}}


def test_brazing_scheme_with_cradles_and_comb_bar_passes_without_clamps():
    s = copy.deepcopy(GOOD)
    s["clamps"] = []
    s["plate"] = {"material": "MS", "thickness_mm": 16, "lightening_cutouts": True, "tag_plate": True}
    s["locators"] = [
        {"id": "P1", "datum": "A", "type": "cradle_post", "x": 40, "y": 84, "dia_mm": 16, "hole_id": None,
         "face": None, "length_mm": None, "z": 30, "axis": "x", "slots": [], "floating": False, "reason": ""},
        {"id": "P2", "datum": "A", "type": "cradle_post", "x": 170, "y": 84, "dia_mm": 16, "hole_id": None,
         "face": None, "length_mm": None, "z": 30, "axis": "x", "slots": [], "floating": True, "reason": ""},
        {"id": "K1", "datum": "B", "type": "comb_bar", "x": 107, "y": 84, "dia_mm": 16, "hole_id": None,
         "face": None, "length_mm": 200, "z": 60, "axis": "y", "slots": [-60, -20, 20, 60], "floating": True,
         "reason": ""},
    ]
    s2, out = run(s, inp=BRAZE_INP, machine=None)
    assert not errors(out), errors(out)
    assert out["clamping"]["required_n"] == 0
    bom = fe.bom_and_cost(s2, BRAZE_INP, BUILD, fe.default_parts(), {}, 900.0)
    names = " ".join(m["name"] for m in bom["made_parts"])
    assert "Cradle post" in names and "Comb bar" in names and "Pillar" in names and "tag" in names
    spec = fe.build_spec(s2, (214, 168, 92))
    k = next(e for e in spec["elements"] if e["type"] == "comb_bar")
    assert k["slots"] == [-60, -20, 20, 60] and spec["plate"]["lightening_cutouts"]


# The D-head (A16387NVUK) as the CAD service reads it after laying it the Denplex way.
DHEAD_FEAT = {"bbox_mm": {"x": 241.26, "y": 50.41, "z": 59.69}, "holes": [],
              "faces": [{"id": "F1", "normal": [1, 0, 0], "center": [0, 5, 5], "area_mm2": 60, "extent": [0, 11, 11],
                         "label": "faces +X"}],
              "tubes": {"main_od": 9.52, "oriented": True, "axis": [1, 0, 0], "up": [0, 0, 1],
                        "legs": [{"od": 9.52, "max_od": 9.52, "y": 45.65, "z": 5.65, "x0": 24.76, "x1": 187.06,
                                  "length": 162.3, "seat_x": 105.9},
                                 {"od": 9.52, "max_od": 11.3, "y": 5.65, "z": 5.65, "x0": 24.76, "x1": 57.76,
                                  "length": 33.0, "seat_x": 52.76}],
                        "children": [{"od": 4.55, "end": [x, 23.85, 58.38], "dir": [0, -0.574, 0.819]}
                                     for x in (30.76, 94.76, 174.76, 238.76)]}}
DHEAD_INP = {"part_name": "D-head", "material": "Copper", "operation": "brazing", "clamping": "manual", "batch_qty": 8}


def test_tube_template_matches_the_real_dhead_fixture():
    s = fe.tube_template(DHEAD_FEAT, dict(DHEAD_INP, brazing_style="top_bar"))
    posts = [l for l in s["locators"] if l["type"] == "cradle_post"]
    bar = next(l for l in s["locators"] if l["type"] == "comb_bar")
    assert len(posts) == 3 and not s["clamps"]
    ext = s["plate"]["extent"]
    assert ext[2] - ext[0] == 300 and s["plate"]["thickness_mm"] == 12       # Denplex's plate: 300 long, 12 thick
    assert abs(posts[0]["x"] - 65) < 6 and abs(posts[1]["x"] - 162) < 6       # where PR004 x2 stand
    assert posts[2]["dia_mm"] > posts[0]["dia_mm"]                            # the short leg sits on its collar
    assert bar["length_mm"] == 300 and bar["end_plates"] and len(bar["slot_pts"]) == 4
    axis_above_plate = s["pad_height_mm"] + 5.65
    assert 50 <= axis_above_plate <= 65                                        # PR004: 59 mm
    _s, out = run(s, inp=DHEAD_INP, machine=None)
    assert not errors(out), errors(out)
    r = fe.readiness(dict(DHEAD_INP, datums={}), DHEAD_FEAT)
    assert r["ready"] and r["plan"] == "tube_template" and r["tubes"]["children"] == 4


def test_tube_template_needs_child_tubes():
    feat = copy.deepcopy(DHEAD_FEAT)
    feat["tubes"]["children"] = []
    assert fe.tube_template(feat, DHEAD_INP) is None
    assert fe.readiness(dict(DHEAD_INP, operation="milling", machined_text="x"), DHEAD_FEAT)["plan"] == "ai"


def test_finger_plates_are_the_default_brazing_style():
    s = fe.tube_template(DHEAD_FEAT, DHEAD_INP)
    assert s["style"] == "finger" and s["plate"]["laser"] and s["plate"]["thickness_mm"] == 10
    mains = [l for l in s["locators"] if l["id"].startswith("P")]
    kids = [l for l in s["locators"] if l["id"].startswith("F")]
    assert len(mains) == 3 and all(l["type"] == "finger_plate" for l in mains)
    assert len(kids) == 4 and sum(len(l["slot_pts"]) for l in kids) == 4
    # The D-head's child tubes lean about 35 degrees, so each gets a plain finger across it.
    assert all(l["type"] == "finger_plate" and abs(l["normal"][1] + 1) < 1e-3 for l in kids)
    # No main-pipe finger stands where a child finger is.
    for m in mains:
        for k in kids:
            assert not fe._overlap(fe._rect_of(m["x"], m["y"], (1, 0, 0), m["width_mm"], -5, 5),
                                   fe._rect_of(k["x"], k["y"], k["normal"], k["width_mm"], -5, 5), 0)
    assert not s["clamps"] and not s["plate"]["check_holes"]
    _s, out = run(s, inp=DHEAD_INP, machine=None)
    assert not errors(out), errors(out)
    spec = fe.build_spec(s, tuple(s["_bbox"]))
    assert spec["plate"]["laser"] and spec["elements"][3]["normal"] and spec["elements"][3]["top_z"]


def test_upright_child_tubes_get_l_fingers_and_close_ones_share_one():
    feat = copy.deepcopy(DHEAD_FEAT)
    feat["tubes"]["children"] = [{"od": 6.35, "end": [x, 4.8, 120.0], "dir": [0, 0, 1]} for x in (10.0, 30.0, 90.0)]
    s = fe.tube_template(feat, DHEAD_INP)
    kids = [l for l in s["locators"] if l["id"].startswith("F")]
    assert [l["type"] for l in kids] == ["finger_l", "finger_l"]
    assert sorted(len(l["slot_pts"]) for l in kids) == [1, 2]
    for l in kids:
        assert l["tab_z"] < 120 and l["tab_len"] > 30


def test_check_hole_row_along_the_front():
    s = fe.tube_template(DHEAD_FEAT, dict(DHEAD_INP, check_holes=True))
    holes = s["plate"]["check_holes"]
    assert len(holes) == 4 and all(abs(h["dia"] - 4.95) < 0.01 for h in holes)
    assert [h["x"] for h in holes] == [30.76, 94.76, 174.76, 238.76]
    assert s["plate"]["extent"][1] < min(h["y"] for h in holes) - 10
    assert any("upside down" in st for st in s["operator_steps"])
    t = fe.tube_template(DHEAD_FEAT, dict(DHEAD_INP, brazing_style="top_bar", check_holes=True))
    assert len(t["plate"]["check_holes"]) == 4 and t["plate"]["extent"][1] < -20


def test_an_ai_revision_keeps_the_finger_slots():
    old = fe.tube_template(DHEAD_FEAT, DHEAD_INP)
    new = copy.deepcopy(old)
    for l in new["locators"]:
        for k in fe.TEMPLATE_FIELDS:
            l.pop(k, None)
    new["plate"] = {"material": "MS", "thickness_mm": 10}
    new["locators"][0]["x"] = 70.0
    out = fe.keep_template_fields(old, new)
    assert out["locators"][0]["x"] == 70.0 and out["locators"][0]["slot_pts"] == old["locators"][0]["slot_pts"]
    assert out["plate"]["laser"] and out["locators"][3]["normal"] == old["locators"][3]["normal"]


LH_TUBES = {"main_od": 9.53, "axis": [1, 0, 0], "up": [0, 0, 1], "orient": {"a": [0, 0, -1], "b": [0, -1, 0]},
            "legs": [], "children": [{"od": 4.55, "end": [x, 4.8, 120.0], "dir": [0, 0, 1]} for x in (10, 90, 170)]}


def test_small_assemblies_lean_back_30_and_big_ones_stand_upright():
    o, a = fe.tube_orient(LH_TUBES, {}, {"x": 229, "y": 20, "z": 120})
    assert a["lean_deg"] == 30 and abs(abs(a["turned_deg"]) - 30) < 0.5
    # Turned about the main pipe (X): up is now 30 degrees back from Z, and the pipe still runs along X.
    up = [-v for v in o["a"]]
    assert abs(up[0]) < 1e-6 and abs(up[2] - math.cos(math.radians(30))) < 1e-3
    assert abs(fe._lean_of((0, 0, 1), (1, 0, 0), tuple(up)) - (-30)) < 0.5 or abs(fe._lean_of((0, 0, 1), (1, 0, 0), tuple(up)) - 30) < 0.5
    o2, a2 = fe.tube_orient(LH_TUBES, {}, {"x": 650, "y": 200, "z": 400})
    assert a2["lean_deg"] == 0 and a2["turned_deg"] == 0 and o2 == LH_TUBES["orient"]
    o3, a3 = fe.tube_orient(LH_TUBES, {"part_angle": "90"}, {"x": 229})
    assert a3["lean_deg"] == 0 and o3 == LH_TUBES["orient"]
    o4, a4 = fe.tube_orient(LH_TUBES, {"part_angle": "30"}, {"x": 900})
    assert a4["lean_deg"] == 30


def test_a_part_already_near_the_angle_stays_as_modelled():
    _o, a = fe.tube_orient(DHEAD_FEAT["tubes"] | {"orient": {"a": [0, 0, -1], "b": [0, -1, 0]}}, {}, {"x": 241})
    assert a["turned_deg"] == 0 and a["lean_deg"] == 35
    note = fe._angle_note({"tube_angle": a})[0]
    assert "35 degrees from upright" in note and "as modelled" in note
