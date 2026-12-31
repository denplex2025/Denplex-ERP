"""Machining check on parts built here, each with a known fault or known to be clean.

Run from cad-service/:  python -m pytest tests/test_machinability.py
"""
import math
import os
import sys

import cadquery as cq
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import machinability as mc  # noqa: E402


def run(tmp_path, wp, **opts):
    p = str(tmp_path / "part.step")
    cq.exporters.export(wp, p)
    res, _ = mc.check_file(p, opts)
    return res


def found(res):
    return {(f["rule"], f["level"]) for f in res["findings"]}


def one(res, rule):
    rows = [f for f in res["findings"] if f["rule"] == rule]
    assert rows, f"{rule} not reported: {found(res)}"
    return rows[0]


def plate(x=100, y=60, z=20):
    return cq.Workplane("XY").box(x, y, z, centered=(True, True, False))


def pocket(wp, x, y, depth, r=None):
    c = cq.Workplane("XY").box(x, y, depth + 5, centered=(True, True, False))
    if r:
        c = c.edges("|Z").fillet(r)
    top = wp.val().BoundingBox().zmax
    return wp.cut(c.translate((0, 0, top - depth)))


# ---------------------------------------------------------------- clean parts stay clean
@pytest.mark.parametrize("name,make", [
    ("block", lambda: plate()),
    ("bolt plate", lambda: plate().faces(">Z").workplane().rect(80, 40, forConstruction=True).vertices().hole(9)),
    ("counterbored", lambda: plate().faces(">Z").workplane().rect(80, 40, forConstruction=True).vertices().cboreHole(9, 15, 8)),
    ("countersunk", lambda: plate().faces(">Z").workplane().rect(80, 40, forConstruction=True).vertices().cskHole(9, 18, 90)),
    ("round-corner pocket", lambda: pocket(plate(), 50, 30, 10, 5)),
    ("L bracket", lambda: plate(100, 60, 10).union(cq.Workplane("XY").box(10, 60, 60, centered=(False, True, False)).translate((-50, 0, 0)))),
    ("step", lambda: plate().cut(cq.Workplane("XY").box(40, 100, 10, centered=(False, True, False)).translate((20, 0, 10)))),
    ("open slot", lambda: plate().cut(cq.Workplane("XY").box(200, 12, 10, centered=(True, True, False)).translate((0, 0, 10)))),
    ("holes near the edge", lambda: plate(120, 80, 25).faces(">Z").workplane().rect(100, 60, forConstruction=True).vertices().cboreHole(9, 15, 9)),
    ("shaft with a circlip groove", lambda: cq.Workplane("XY").circle(20).extrude(80).cut(cq.Workplane("XY").circle(30).circle(18).extrude(1.6).translate((0, 0, 70)))),
    ("boss", lambda: plate().union(cq.Workplane("XY").circle(12).extrude(35))),
    ("shaft", lambda: cq.Workplane("XY").circle(20).extrude(40).faces(">Z").workplane().circle(12).extrude(40)),
    ("chamfered", lambda: plate().edges("|Z").chamfer(5).faces(">Z").edges().chamfer(1)),
    ("floor radius", lambda: plate().cut(cq.Workplane("XY").box(200, 30, 20, centered=(True, True, False)).edges("|X and <Z").fillet(3).translate((0, 0, 8)))),
    ("V groove", lambda: plate().cut(cq.Workplane("YZ").polyline([(-8, 21), (8, 21), (0, 11)]).close().extrude(200, both=True))),
    ("cross holes", lambda: plate(60, 60, 40).faces(">Z").workplane().hole(12).faces(">X").workplane(centerOption="CenterOfMass").hole(8)),
])
def test_clean(tmp_path, name, make):
    res = run(tmp_path, make())
    assert res["findings"] == [], (name, res["findings"])
    assert res["status"] == "clear" and res["complete"]
    assert all(r["status"] == "passed" for r in res["rules"])


# ---------------------------------------------------------------- each fault is found, and only it
def test_square_pocket(tmp_path):
    res = run(tmp_path, pocket(plate(), 50, 30, 10))
    assert found(res) == {("sharp_corner", "cannot")}
    f = one(res, "sharp_corner")
    assert f["count"] == 4 and res["status"] == "cannot"
    assert {(abs(p["at"][0]), abs(p["at"][1])) for p in f["places"]} == {(25.0, 15.0)}
    assert f["places"][0]["height"] == 10


def test_square_window(tmp_path):
    res = run(tmp_path, plate().cut(cq.Workplane("XY").box(40, 30, 100)))
    assert found(res) == {("sharp_corner", "cannot")}
    assert one(res, "sharp_corner")["count"] == 4


def test_turned_in_space_still_found(tmp_path):
    wp = pocket(plate(), 50, 30, 10).rotate((0, 0, 0), (1, 2, 3), 37)
    res = run(tmp_path, wp)
    assert found(res) == {("sharp_corner", "cannot")} and one(res, "sharp_corner")["count"] == 4


def test_clean_turned_in_space(tmp_path):
    res = run(tmp_path, pocket(plate(), 50, 30, 10, 5).rotate((0, 0, 0), (1, 2, 3), 37))
    assert res["findings"] == []


def test_keyway_in_bore(tmp_path):
    wp = plate(60, 60, 30).faces(">Z").workplane().hole(25)
    wp = wp.cut(cq.Workplane("XY").box(16, 8, 100).translate((8, 0, 0)))
    assert ("sharp_corner", "cannot") in found(run(tmp_path, wp))


def test_small_radius(tmp_path):
    part = pocket(plate(), 50, 30, 4, 1.0)
    res = run(tmp_path, part)
    assert found(res) == {("small_radius", "hard")}
    f = one(res, "small_radius")
    assert f["count"] == 4 and f["places"][0]["value"] == 1.0 and f["places"][0]["limit"] == 1.5
    assert run(tmp_path, part, min_tool_mm=2)["findings"] == []         # the shop owns a 2 mm cutter
    assert ("small_radius", "cannot") in found(run(tmp_path, pocket(plate(), 50, 30, 4, 0.3)))


def test_deep_corner(tmp_path):
    res = run(tmp_path, pocket(plate(100, 60, 60), 50, 40, 50, 3))
    assert found(res) == {("tool_reach", "hard")}
    f = one(res, "tool_reach")
    assert f["count"] == 4 and f["places"][0]["depth"] == 50 and f["places"][0]["tool"] == 6
    assert f["places"][0]["value"] == pytest.approx(8.33, abs=0.01)


def test_narrow_slot(tmp_path):
    def slot(w, d):
        return plate().cut(cq.Workplane("XY").box(200, w, d, centered=(True, True, False)).translate((0, 0, 20 - d)))
    res = run(tmp_path, slot(2, 6))
    assert found(res) == {("narrow_gap", "hard")}
    assert one(res, "narrow_gap")["places"][0]["value"] == 2 and one(res, "narrow_gap")["count"] == 1
    assert ("narrow_gap", "cannot") in found(run(tmp_path, slot(0.5, 2)))


def test_deep_slot(tmp_path):
    wp = plate(100, 60, 60).cut(cq.Workplane("XY").box(200, 5, 40, centered=(True, True, False)).translate((0, 0, 20)))
    f = one(run(tmp_path, wp), "tool_reach")
    assert f["places"][0]["value"] == 8 and f["places"][0]["tool"] == 5 and f["count"] == 1


def test_deep_and_small_holes(tmp_path):
    res = run(tmp_path, plate(60, 60, 100).faces(">Z").workplane().hole(5))
    assert found(res) == {("deep_hole", "hard")}
    p = one(res, "deep_hole")["places"][0]
    assert (p["diameter"], p["depth"], p["value"]) == (5, 100, 20)
    assert ("deep_hole", "cannot") in found(run(tmp_path, plate(60, 60, 100).faces(">Z").workplane().hole(2)))
    res = run(tmp_path, plate(60, 60, 5).faces(">Z").workplane().hole(0.8))
    assert found(res) == {("small_hole", "hard")}


def test_blind_deep_hole(tmp_path):
    res = run(tmp_path, plate(60, 60, 100).faces(">Z").workplane().hole(5, 80))
    p = one(res, "deep_hole")["places"][0]
    assert p["value"] == 16 and found(res) == {("deep_hole", "hard")}


def test_thin_wall_metal_and_plastic(tmp_path):
    def walled(t):                              # a pocket that leaves a wall t thick on one side
        c = cq.Workplane("XY").box(40, 40, 30, centered=(False, True, False)).edges("|Z").fillet(6)
        return plate(100, 60, 20).cut(c.translate((50 - 40 - t, 0, 12)))
    res = run(tmp_path, walled(0.6))
    f = one(res, "thin_wall")
    assert f["level"] == "hard" and f["places"][0]["value"] == pytest.approx(0.6, abs=0.01)
    assert one(run(tmp_path, walled(0.4)), "thin_wall")["level"] == "cannot"
    assert not [f for f in run(tmp_path, walled(1.2))["findings"] if f["rule"] == "thin_wall"]
    assert one(run(tmp_path, walled(1.2), material="Nylon"), "thin_wall")["level"] == "hard"


def test_hole_too_close_to_an_edge_or_a_neighbour(tmp_path):
    def hole(x, y, d=10):
        return cq.Workplane("XY").circle(d / 2).extrude(100, both=True).translate((x, y, 0))
    res = run(tmp_path, plate().cut(hole(20, 30 - 5 - 0.4)))
    f = one(res, "thin_wall")
    assert found(res) == {("thin_wall", "cannot")} and f["count"] == 1 and f["places"][0]["value"] == pytest.approx(0.4, abs=0.01)
    f = one(run(tmp_path, plate().cut(hole(0, 0)).cut(hole(10.6 * math.cos(0.5), 10.6 * math.sin(0.5)))), "thin_wall")
    assert f["count"] == 1 and f["places"][0]["value"] == pytest.approx(0.6, abs=0.01)
    assert run(tmp_path, plate().cut(hole(20, 30 - 5 - 1.0)))["findings"] == []


def test_tall_rib(tmp_path):
    wp = plate(100, 60, 10).union(cq.Workplane("XY").box(80, 2, 50, centered=(True, True, False)))
    f = one(run(tmp_path, wp), "tall_wall")
    assert f["count"] == 1 and f["places"][0]["thickness"] == 2 and f["places"][0]["height"] == 40


def test_t_slot_is_a_special_cutter(tmp_path):
    wp = plate(100, 60, 40)
    wp = wp.cut(cq.Workplane("XY").box(200, 14, 30, centered=(True, True, False)).translate((0, 0, 20)))
    # open both ends, so a cutter also sees it from the side; close one direction with a long part
    wp = wp.cut(cq.Workplane("XY").box(200, 24, 8, centered=(True, True, False)).translate((0, 0, 14)))
    res = run(tmp_path, wp)
    assert not [f for f in res["findings"] if f["level"] == "cannot"], res["findings"]


def test_groove_in_bore(tmp_path):
    ring = cq.Workplane("XY").circle(18).extrude(4).translate((0, 0, 13))
    wp = plate(60, 60, 30).faces(">Z").workplane().hole(30).cut(ring)
    res = run(tmp_path, wp)
    assert found(res) == {("undercut", "hard")}
    assert one(res, "undercut")["places"][0]["value"] == pytest.approx(3, abs=1.0)


def test_chamber_too_wide_for_its_opening(tmp_path):
    cave = cq.Workplane("XY").circle(24).extrude(20).translate((0, 0, 10))
    wp = plate(60, 60, 40).cut(cave).faces(">Z").workplane().hole(10, 20)
    assert ("undercut", "cannot") in found(run(tmp_path, wp))


def test_closed_void(tmp_path):
    wp = plate(60, 60, 40).cut(cq.Workplane("XY").sphere(8).translate((0, 0, 20)))
    res = run(tmp_path, wp)
    assert ("closed_void", "cannot") in found(res)


def test_angled_hole_depends_on_the_machine(tmp_path):
    drill = cq.Workplane("XY").circle(5).extrude(200, both=True).rotate((0, 0, 0), (1, 0, 0), 30)
    wp = plate(100, 60, 30).cut(drill)
    assert ("tilted_access", "hard") in found(run(tmp_path, wp, axes=3))
    assert not [f for f in run(tmp_path, wp, axes=4)["findings"] if f["rule"] == "tilted_access"]
    assert not [f for f in run(tmp_path, wp, axes=5)["findings"] if f["rule"] == "tilted_access"]
    twice = cq.Workplane("XY").circle(5).extrude(200, both=True).rotate((0, 0, 0), (1, 1, 0), 30)
    assert ("tilted_access", "hard") in found(run(tmp_path, plate(100, 60, 30).cut(twice), axes=4))


# ---------------------------------------------------------------- "not checked" is never a pass
def test_two_bodies(tmp_path):
    a = cq.Workplane("XY").box(10, 10, 10).add(cq.Workplane("XY").box(10, 10, 10).translate((30, 0, 0)))
    res = run(tmp_path, cq.Workplane(cq.Compound.makeCompound(a.vals())))
    assert res["status"] == "not_checked" and "2 separate bodies" in res["reason"]
    assert all(r["status"] == "not_checked" for r in res["rules"])


def test_surface_only_and_rubbish(tmp_path):
    res = run(tmp_path, cq.Workplane(cq.Face.makePlane(10, 10)))
    assert res["status"] == "not_checked" and "closed solid" in res["reason"]
    p = tmp_path / "bad.step"
    p.write_text("this is not a STEP file")
    assert mc.check_file(str(p))[0]["status"] == "not_checked"


def test_out_of_time_is_not_a_pass(tmp_path):
    p = str(tmp_path / "p.step")
    cq.exporters.export(plate(), p)
    assert mc.check_file(p, seconds=0)[0]["status"] == "not_checked"


def test_one_rule_failing_leaves_the_rest(tmp_path, monkeypatch):
    p = str(tmp_path / "p.step")
    cq.exporters.export(plate(), p)

    def boom(self):
        raise RuntimeError("kernel")
    monkeypatch.setattr(mc.Check, "walls", boom)
    res = mc.check_file(p)[0]
    st = {r["rule"]: r["status"] for r in res["rules"]}
    assert res["status"] == "not_checked" and not res["complete"]
    assert st["thin_wall"] == "not_checked" and st["deep_hole"] == "passed"


def test_too_many_faces(tmp_path, monkeypatch):
    monkeypatch.setitem(mc.LIMITS, "max_faces", 5)
    res = run(tmp_path, plate())
    assert res["status"] == "not_checked" and "6 faces" in res["reason"]


def test_separate_process(tmp_path):
    p = tmp_path / "p.step"
    cq.exporters.export(pocket(plate(), 50, 30, 10), str(p))
    res = mc.check_bytes(p.read_bytes(), {}, picture=False)
    assert res["status"] == "cannot"
    assert mc.check_bytes(b"rubbish", {})["status"] == "not_checked"


def test_crash_is_not_a_pass(monkeypatch):
    class Dead:
        returncode = -11
    monkeypatch.setattr(mc.subprocess, "run", lambda *a, **k: Dead())
    res = mc.check_bytes(b"x", {})
    assert res["status"] == "not_checked" and "stopped" in res["reason"]


def test_words_are_plain(tmp_path):
    res = run(tmp_path, pocket(plate(100, 60, 60), 50, 40, 50))
    for f in res["findings"]:
        assert f["what"] and f["fix"] and "None" not in f["what"] + f["fix"]
    assert math.isclose(res["judged_with"]["min_tool_mm"], 3.0)


def test_dovetail_is_a_special_cutter(tmp_path):
    prof = cq.Workplane("YZ").polyline([(-8, 41), (8, 41), (8, 30), (14, 20), (-14, 20), (-8, 30)]).close()
    res = run(tmp_path, plate(100, 60, 40).cut(prof.extrude(200, both=True)))
    assert found(res) == {("undercut", "hard")}, res["findings"]
    assert one(res, "undercut")["count"] == 1


def test_fast_lines_agree_with_exact_ones(tmp_path):
    """The quick mesh may call a clear way blocked (it is asked again); never a blocked way clear."""
    import random
    p = str(tmp_path / "p.step")
    part = pocket(plate(), 50, 30, 10, 5).faces(">Z").workplane().rect(80, 40, forConstruction=True).vertices().hole(9)
    cq.exporters.export(part, p)
    solid = mc.load_solid(p)
    pt = mc.Part(solid, 1e18)
    pt.read()
    rnd = random.Random(1)
    dirs = [(x, y, z) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1) if (x, y, z) != (0, 0, 0)]
    dirs += [tuple(rnd.uniform(-1, 1) for _ in range(3)) for _ in range(10)]
    slips = 0
    for f in pt.faces:
        for at, n in f.samples:
            for d in map(mc._unit, dirs):
                if mc._dot(n, d) <= 0:
                    continue
                q = mc._add(at, n, mc.EPS)
                slips += (not pt._mesh.blocked(q, d)) and pt._caster.first(q, d) is not None
    assert slips == 0
