"""Tests for fixture_checks.

Discipline here: a check is only trusted once it has been seen to FAIL on a planted fault of
the kind it guards against. So every check gets a paired test -- a good scheme it must stay
quiet about, and a deliberately broken one it must catch. A checker that passes everything
is indistinguishable from no checker at all, and far more dangerous because it looks like a
review.
"""

import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fixture_checks import (ERROR, NOT_CHECKED, WARN, check_clamp_placement,  # noqa: E402
                            check_clamping_force, check_heat_constraint,
                            check_locator_count, check_pin_scheme, check_poka_yoke,
                            check_primary_spread, check_stability_and_handling,
                            check_tolerances, check_wear_surfaces, review)


def sev(findings, severity):
    return [f for f in findings if f.severity == severity]


# A deliberately CORRECT scheme: 3-2-1, widely spread, one round + one diamond pin,
# hardened replaceable locators, clamps over support and into locators, asymmetric.
GOOD = {
    "part_bbox": [200.0, 150.0, 40.0],
    "part_com": (0.0, 0.0),
    "part_flexible": False,
    "process": "milling",
    "part_tol_mm": 0.10,
    "fixture_tol_mm": 0.025,
    "fixture_mass_kg": 18.0,
    "support_reach_mm": 30.0,
    "poka_yoke": "blocking pin at +X end, fouls a reversed part",
    "locators": [
        {"id": "A1", "datum": "A", "type": "rest_pad", "pos": (-70, -50),
         "hardness_hrc": 58, "replaceable": True},
        {"id": "A2", "datum": "A", "type": "rest_pad", "pos": (70, -50),
         "hardness_hrc": 58, "replaceable": True},
        {"id": "A3", "datum": "A", "type": "rest_pad", "pos": (0, 60),
         "hardness_hrc": 58, "replaceable": True},
        {"id": "B1", "datum": "B", "type": "round_pin", "pos": (-60, -70),
         "hardness_hrc": 60, "replaceable": True},
        {"id": "B2", "datum": "B", "type": "diamond_pin", "pos": (60, -70),
         "hardness_hrc": 60, "replaceable": True, "relief_axis": 0},
        {"id": "C1", "datum": "C", "type": "rest_pad", "pos": (-95, 20),
         "hardness_hrc": 58, "replaceable": True},
    ],
    "clamps": [
        {"id": "CL1", "pos": (-70, -40), "onto": "rib", "direction_into_locator": True},
        {"id": "CL2", "pos": (70, -40), "onto": "flange", "direction_into_locator": True},
    ],
    "clamping": {"f_cutting_n": 800, "mu": 0.15, "sf": 2.5,
                 "f_vibration_n": 500, "f_clamp_n": 14000},
}


def bad(**changes):
    s = copy.deepcopy(GOOD)
    s.update(changes)
    return s


# ---------------------------------------------------------------- the good scheme

def test_good_scheme_raises_no_errors():
    r = review(GOOD)
    errs = [f for f in r["findings"] if f["severity"] == ERROR]
    assert errs == [], errs
    assert r["verdict"] in ("OK", "NOT FULLY CHECKED"), r["verdict"]


# ---------------------------------------------------------------- locator count

def test_seventh_fixed_locator_is_an_error():
    s = copy.deepcopy(GOOD)
    s["locators"].append({"id": "X7", "datum": "A", "type": "rest_pad", "pos": (0, 0),
                          "hardness_hrc": 58, "replaceable": True})
    f = check_locator_count(s)
    assert sev(f, ERROR), "a 7th fixed locator must be caught"
    assert any("seventh" in x.message or "7 fixed" in x.message for x in sev(f, ERROR))


def test_adjustable_extra_support_on_a_flexible_part_is_not_an_error():
    s = copy.deepcopy(GOOD)
    s["part_flexible"] = True
    s["locators"].append({"id": "S7", "datum": "A", "type": "support_button", "pos": (0, 0),
                          "adjustable": True, "hardness_hrc": 58, "replaceable": True})
    assert not sev(check_locator_count(s), ERROR)


def test_no_locators_is_not_checked_rather_than_pass():
    f = check_locator_count({"locators": []})
    assert sev(f, NOT_CHECKED) and not sev(f, ERROR)


# ---------------------------------------------------------------- spread

def test_cramped_support_triangle_is_an_error():
    s = copy.deepcopy(GOOD)
    for i, p in enumerate([(-10, -8), (10, -8), (0, 9)]):
        s["locators"][i]["pos"] = p
    f = check_primary_spread(s)
    assert sev(f, ERROR), "a cluster of three pads in the middle must be caught"


def test_com_outside_the_support_triangle_is_an_error():
    """The triangle can be large and the part still rock -- a different fault."""
    s = copy.deepcopy(GOOD)
    for i, p in enumerate([(-90, -70), (-20, -70), (-90, 70)]):
        s["locators"][i]["pos"] = p
    s["part_com"] = (60.0, 40.0)
    f = check_primary_spread(s)
    assert any("centre of mass" in x.message for x in sev(f, ERROR)), [x.message for x in f]


def test_spread_is_not_checked_without_three_primary_points():
    s = copy.deepcopy(GOOD)
    s["locators"] = [l for l in s["locators"] if l["datum"] != "A"]
    assert sev(check_primary_spread(s), NOT_CHECKED)


# ---------------------------------------------------------------- pins

def test_two_round_pins_is_an_error():
    s = copy.deepcopy(GOOD)
    for l in s["locators"]:
        if l["type"] == "diamond_pin":
            l["type"] = "round_pin"
            l.pop("relief_axis", None)
    f = check_pin_scheme(s)
    assert sev(f, ERROR)
    assert any("bind" in x.message for x in sev(f, ERROR))


def test_diamond_relief_on_the_wrong_axis_is_an_error():
    s = copy.deepcopy(GOOD)
    for l in s["locators"]:
        if l["type"] == "diamond_pin":
            l["relief_axis"] = 90      # pins lie along X, so 90deg is fully wrong
    f = check_pin_scheme(s)
    assert sev(f, ERROR), "relief across the wrong axis defeats the diamond pin"


def test_correct_diamond_relief_passes():
    assert not sev(check_pin_scheme(GOOD), ERROR)


# ---------------------------------------------------------------- clamping force

def test_insufficient_clamping_force_is_an_error():
    s = bad(clamping={"f_cutting_n": 800, "mu": 0.15, "sf": 2.5,
                      "f_vibration_n": 500, "f_clamp_n": 5000})
    f = check_clamping_force(s)
    assert sev(f, ERROR)
    # Sf*(Fc/mu)+Fvib = 2.5*(800/0.15)+500 = 13,833 N
    assert abs(sev(f, ERROR)[0].limit - (2.5 * (800 / 0.15) + 500)) < 1.0


def test_missing_clamping_arithmetic_is_not_checked_not_pass():
    s = bad(clamping={"f_clamp_n": 14000})
    f = check_clamping_force(s)
    assert sev(f, NOT_CHECKED) and not sev(f, ERROR)


def test_safety_factor_outside_the_band_warns():
    s = bad(clamping={**GOOD["clamping"], "sf": 1.2, "f_clamp_n": 99999})
    assert sev(check_clamping_force(s), WARN)


# ---------------------------------------------------------------- clamp placement

def test_clamp_over_an_unsupported_span_is_an_error():
    s = copy.deepcopy(GOOD)
    s["clamps"][0]["pos"] = (0, 140)      # far from every locator
    f = check_clamp_placement(s)
    assert sev(f, ERROR)
    assert any("unsupported span" in x.message for x in sev(f, ERROR))


def test_clamping_onto_a_braze_joint_is_an_error():
    s = copy.deepcopy(GOOD)
    s["clamps"][0]["onto"] = "braze_joint"
    assert sev(check_clamp_placement(s), ERROR)


def test_clamp_not_acting_into_a_locator_is_an_error():
    s = copy.deepcopy(GOOD)
    s["clamps"][0]["direction_into_locator"] = False
    f = check_clamp_placement(s)
    assert any("unseats" in x.message for x in sev(f, ERROR))


# ---------------------------------------------------------------- poka-yoke

def test_symmetric_locators_without_poka_yoke_is_an_error():
    s = copy.deepcopy(GOOD)
    s.pop("poka_yoke")
    s["locators"] = [
        {"id": "P1", "datum": "A", "pos": (-60, -40), "hardness_hrc": 58},
        {"id": "P2", "datum": "A", "pos": (60, 40), "hardness_hrc": 58},
        {"id": "P3", "datum": "A", "pos": (-60, 40), "hardness_hrc": 58},
        {"id": "P4", "datum": "B", "pos": (60, -40), "hardness_hrc": 58},
    ]
    f = check_poka_yoke(s)
    assert sev(f, ERROR), "a 180deg-symmetric locator set must be flagged"


def test_declared_poka_yoke_silences_the_check():
    assert check_poka_yoke(GOOD) == []


def test_asymmetric_locators_pass_without_a_declared_feature():
    s = copy.deepcopy(GOOD)
    s.pop("poka_yoke")
    assert not sev(check_poka_yoke(s), ERROR)


# ---------------------------------------------------------------- materials

def test_soft_locator_is_an_error():
    s = copy.deepcopy(GOOD)
    s["locators"][0]["hardness_hrc"] = 30
    f = check_wear_surfaces(s)
    assert sev(f, ERROR)


def test_missing_hardness_is_not_checked_not_pass():
    s = copy.deepcopy(GOOD)
    s["locators"][0].pop("hardness_hrc")
    f = check_wear_surfaces(s)
    assert sev(f, NOT_CHECKED) and not sev(f, ERROR)


# ---------------------------------------------------------------- tolerances

def test_fixture_looser_than_a_third_of_part_tolerance_is_an_error():
    s = bad(part_tol_mm=0.10, fixture_tol_mm=0.08)
    assert sev(check_tolerances(s), ERROR)


def test_absurdly_tight_fixture_tolerance_warns():
    s = bad(part_tol_mm=0.10, fixture_tol_mm=0.002)
    assert sev(check_tolerances(s), WARN)


def test_good_tolerance_ratio_passes():
    assert check_tolerances(GOOD) == []


# ---------------------------------------------------------------- handling / heat

def test_heavy_fixture_without_a_lifting_point_is_an_error():
    assert sev(check_stability_and_handling(bad(fixture_mass_kg=40.0)), ERROR)


def test_heavy_fixture_with_a_lifting_point_only_warns():
    s = bad(fixture_mass_kg=40.0, lifting_point="2 x M12 eye bolts")
    f = check_stability_and_handling(s)
    assert not sev(f, ERROR) and sev(f, WARN)


def test_over_constraint_under_brazing_heat_is_an_error():
    s = bad(process="brazing")
    f = check_heat_constraint(s)
    assert sev(f, ERROR)
    assert any("buckle" in x.message for x in sev(f, ERROR))


def test_milling_fixture_is_not_subject_to_the_heat_rule():
    assert check_heat_constraint(GOOD) == []


# ---------------------------------------------------------------- the runner

def test_verdict_distinguishes_clean_from_unreviewed():
    """NOT_CHECKED must never read as OK -- the most dangerous possible bug here."""
    thin = {"locators": [], "clamps": []}
    r = review(thin)
    assert r["verdict"] == "NOT FULLY CHECKED"
    assert r["counts"]["not_checked"] > 0

    r2 = review(bad(clamping={"f_cutting_n": 800, "mu": 0.15, "sf": 2.5,
                              "f_vibration_n": 500, "f_clamp_n": 100}))
    assert r2["verdict"] == "FAILED"


def test_a_broken_check_reports_not_checked_rather_than_passing():
    """A check that throws must not silently vanish from the review."""
    r = review({"locators": [{"id": "X", "datum": "A", "pos": "not-a-point"}]})
    assert r["verdict"] != "OK"
    assert r["counts"]["not_checked"] > 0


def test_every_check_runs():
    r = review(GOOD)
    assert r["checks_run"] == 10


# ---------------------------------------------------------------- additions for generator v2

def test_round_pin_counted_as_two_points_completes_3_2_1():
    s = copy.deepcopy(GOOD)
    s["locators"] = [l for l in s["locators"] if l["id"] in ("A1", "A2", "A3", "B1", "B2")]
    s["locators"][3]["points"] = 2          # round pin in a hole: two contacts
    s["locators"][4]["datum"] = "C"         # diamond pin: the rotation
    f = check_locator_count(s)
    assert not sev(f, ERROR) and not sev(f, WARN), [x.message for x in f]


def test_work_support_under_a_clamp_counts_as_support():
    s = copy.deepcopy(GOOD)
    s["clamps"] = [{"id": "CL9", "pos": (0, -10), "onto": "rib", "direction_into_locator": True}]
    assert sev(check_clamp_placement(s), ERROR), "no support near (0,-10) in GOOD"
    s["supports"] = [{"id": "S1", "pos": (0, -12)}]
    assert not sev(check_clamp_placement(s), ERROR)
