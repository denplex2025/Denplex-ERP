"""The website's PO tracker (Jan 2027): the rules on their own, then the real API on an empty in-memory
database with made-up customers. Run: cd backend && python -m pytest tests/test_po_tracking.py"""
import os
import sys
from datetime import date, timedelta

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import po_tracking as pt  # noqa: E402

T = date(2027, 1, 20)


def _o(days_ago=0, **k):
    return {"po_number": "1", "ordered": T - timedelta(days=days_ago), "lines": [{"description": "Shaft", "qty": 10, "rate": 5}], **k}


def _t(days_ago=0, **k):
    return pt.track(_o(days_ago, **k), T)


def test_po_numbers_match_however_they_are_typed():
    assert pt.po_key("PO-26/001") == pt.po_key(" po 26 001 ") == pt.po_key("26001") == "26001"
    assert pt.po_key("POLY7") == "POLY7" and pt.po_key(None) == ""


@pytest.mark.parametrize("line,kind", [
    ({"description": "Welding fixture for bracket"}, "fixture"), ({"description": "GO GAUGE 12MM"}, "fixture"),
    ({"description": "ANGLE MS 50X50X5MM THK", "unit": "Kg"}, "material"), ({"description": "Spacer", "unit": "Mtr"}, "material"),
    ({"description": "Chopper assy"}, "machining")])
def test_kind_is_guessed_from_the_line(line, kind):
    assert pt.line_kind(line) == kind


def test_mixed_order_goes_by_its_slowest_kind():
    assert pt.guess_kind([{"description": "MS plate"}, {"description": "Drill jig"}, {"description": "Shaft"}]) == "fixture"
    assert pt.guess_kind([]) == "machining"


@pytest.mark.parametrize("kind,day,percent,lo,hi", [
    ("material", 0, 60, 7, 7), ("material", 1, 60, 7, 7), ("material", 7, 95, 7, 7), ("machining", 0, 10, 12, 15),
    ("machining", 15, 95, 12, 15), ("fixture", 0, 10, 25, 25), ("fixture", 25, 95, 25, 25)])
def test_estimates_use_the_usual_times(kind, day, percent, lo, hi):
    t = _t(day, manual={"kind": kind})
    assert (t["percent"], t["source"], t["kind_from"]) == (percent, "estimate", "set")
    ordered = T - timedelta(days=day)
    assert (t["expected_from"], t["expected_to"]) == (max(ordered + timedelta(lo), T).isoformat(), (ordered + timedelta(hi)).isoformat())


def test_a_passed_estimate_shows_no_number_and_no_date():
    t = _t(16)
    assert t["late"] and t["percent"] is None and t["expected_to"] == "" and t["stage"] == "in_progress"
    v = pt.public_view("1", t)
    assert v["date_pending"] and v["estimated"] and v["percent"] is None


def test_erp_news_beats_the_estimate():
    assert _t(5, work_orders=[{"status": "planned"}])["stage"] == "received"
    t = _t(5, work_orders=[{"status": "in_progress", "done": 0.5}, {"status": "cancelled"}])
    assert (t["stage"], t["percent"], t["source"]) == ("production", 55, "work_order")
    assert _t(5, work_orders=[{"status": "qc"}, {"status": "completed"}])["stage"] == "qc"
    assert _t(5, work_orders=[{"status": "completed"}])["stage"] == "ready"
    t = _t(5, work_orders=[{"status": "completed"}], manual={"stage": "qc", "percent": 80, "expected_date": "2027-01-25"})
    assert (t["stage"], t["percent"], t["source"], t["expected_to"], t["date_from"]) == ("qc", 80, "manual", "2027-01-25", "manual")


def test_invoices_show_dispatch():
    inv = lambda q, **k: {"date": "2027-01-18", "status": "sent", "lines": [{"description": "SHAFT", "qty": q, "rate": 5}], **k}  # noqa: E731
    t = _t(20, invoices=[inv(4)])
    assert (t["stage"], t["percent"], t["dispatched_on"]) == ("part_dispatched", 40, "2027-01-18")
    t = _t(20, invoices=[inv(4), inv(6)], manual={"stage": "production"})       # a stage left behind doesn't hide it
    assert (t["stage"], t["percent"], t["late"], t["expected_to"]) == ("dispatched", 100, False, "")
    assert _t(20, invoices=[inv(10, status="draft"), inv(10, is_raised=False)])["source"] == "estimate"
    other = {"date": "2027-01-18", "status": "sent", "lines": [], "subtotal": 50}    # other names, same money
    assert _t(20, invoices=[other])["stage"] == "dispatched"
    assert _t(20, invoices=[inv(10)], manual={"stage": "cancelled"})["stage"] == "cancelled"


def test_dates_set_by_a_person_then_the_sale_order_then_the_usual_time():
    assert _t(1, delivery_date="2027-02-10")["expected_to"] == "2027-02-10"
    assert _t(1, delivery_date="2027-02-10", manual={"expected_date": "2027-02-01"})["expected_to"] == "2027-02-01"
    t = _t(1, delivery_date="2027-01-10")
    assert t["late"] and t["expected_to"] == ""
    assert _t(1, manual={"stage": "on_hold"})["percent"] is None


def test_material_is_60_percent_when_received():
    assert _t(1, manual={"kind": "material", "stage": "received"})["percent"] == 60


def test_second_detail():
    o = {"customer_name": "Apex Pumps Pvt. Ltd.", "phones": ["+91 98250 11122", ""], "values": [11800.4, None, 10000]}
    ok = lambda k, g: pt.second_detail_ok(k, g, o)  # noqa: E731
    assert ok("company", "apex pumps") and ok("company", "Apex Pumps Private Limited") and not ok("company", "ape") and not ok("company", "Nova")
    assert ok("phone", "1122") and not ok("phone", "122") and not ok("phone", "9999")
    assert ok("value", "₹11,800") and ok("value", "10000.00") and not ok("value", "9000") and not ok("value", "")
    assert ok("none", "")


# ---------------- the API ----------------
pytest.importorskip("mongomock_motor")
from test_module_fixes import api, erp  # noqa: F401,E402

_n = iter(range(1, 1000))


@pytest.fixture()
def web(erp):  # noqa: F811
    """The website's own call, each time from a new connection unless told otherwise."""
    from fastapi.testclient import TestClient
    c = TestClient(erp.app)

    def ask(po, detail="", ip=None, code=200):
        r = c.post("/api/portal/po-status", data={"po_number": po, "detail": detail},
                   headers={"x-forwarded-for": ip or f"10.0.0.{next(_n)}", "origin": "https://example.com"})
        assert r.status_code == code and r.headers["access-control-allow-origin"] == "*"
        return r.json()
    return ask


def _order(api, name, po, days=3, **extra):  # noqa: F811
    c = next((c for c in api("GET", "/customers") if c["name"] == name), None) or api("POST", "/customers", name=name, phone="+91 98250 11122")
    line = {"description": "Secret shaft", "qty": 10, "rate": 100, "gst_rate": 18}
    d = (_ist() - timedelta(days=days)).isoformat()
    api("POST", "/sale-orders", **{"customer_id": c["id"], "customer_name": name, "po_number": po, "date": d, "status": "sent", "lines": [line], **extra})
    return c


def _ist():
    import server
    return server._pt_today()


def _rows(api):  # noqa: F811
    return {r["po_number"]: r for r in api("GET", "/po-tracker")["rows"]}


def test_the_website_gets_status_and_dates_only(api, web):  # noqa: F811
    _order(api, "Apex Pumps", "AP/101")
    a = web("ap 101")
    assert a["found"] and a["estimated"] and a["status"] == "In progress" and a["percent"] == 22
    assert set(a) == {"found", "po_number", "stage", "status", "percent", "estimated", "expected_from", "expected_to",
                      "date_estimated", "date_pending", "dispatched_on"}
    assert web("AP/102") == web("") == web("1") == {"found": False}


def test_staff_updates_reach_the_website_and_can_be_undone(api, web):  # noqa: F811
    c = _order(api, "Apex Pumps", "AP/201")
    when = (_ist() + timedelta(days=4)).isoformat()
    api("PUT", "/po-tracker", po_number="AP/201", customer_id=c["id"], stage="qc", percent=88, expected_date=when)
    a = web("AP/201")
    assert (a["status"], a["percent"], a["estimated"], a["expected_to"], a["date_estimated"]) == ("Quality check", 88, False, when, False)
    assert _rows(api)["AP/201"]["manual"]["updated_by"] == "Tester"
    api("PUT", "/po-tracker", po_number="AP/201", customer_id=c["id"])
    assert web("AP/201")["estimated"]
    api("PUT", "/po-tracker", po_number="AP/201", customer_id=c["id"], hidden=True)
    assert web("AP/201") == {"found": False} and _rows(api)["AP/201"]["hidden"]


def test_usual_kind_for_a_customer(api, web):  # noqa: F811
    c = _order(api, "Delta Pipes", "DP-10", days=0)
    _order(api, "Delta Pipes", "DP-20", days=0)
    api("PUT", "/po-tracker", po_number="DP-10", customer_id=c["id"], kind="material", kind_for_customer=True)
    assert web("DP-20")["percent"] == 60 and _rows(api)["DP-20"]["kind_from"] == "customer"


def test_an_invoice_with_the_po_number_shows_dispatched(api, web):  # noqa: F811
    c = _order(api, "Apex Pumps", "AP/301")
    day = _ist().isoformat()
    inv = lambda q: api("POST", "/invoices", customer_id=c["id"], customer_name="Apex Pumps", date=day, status="sent", po_number="AP-301",  # noqa: E731
                        lines=[{"description": "Secret shaft", "qty": q, "rate": 100, "gst_rate": 18}])
    inv(3)
    assert (web("AP/301")["status"], web("AP/301")["percent"]) == ("Part dispatched", 30)
    inv(7)
    assert (web("AP/301")["status"], web("AP/301")["dispatched_on"]) == ("Dispatched", day)


def test_a_work_order_with_the_po_number_moves_it(api, web):  # noqa: F811
    _order(api, "Apex Pumps", "AP/401")
    wo = api("POST", "/work-orders", customer_name="Apex Pumps", product="Shaft", qty=10, po_ref="AP/401", status="in_progress")
    op = api("POST", f"/work-orders/{wo['id']}/operations", operation="Turning")
    api("POST", f"/work-orders/{wo['id']}/operations", operation="Grinding")
    assert web("AP/401")["percent"] == 50
    api("POST", f"/work-orders/{wo['id']}/operations/{op['id']}/complete")
    assert (web("AP/401")["status"], web("AP/401")["percent"]) == ("In production", 55)


def test_the_old_portal_no_longer_opens_by_po_number(api, erp):  # noqa: F811
    from fastapi.testclient import TestClient
    wo = api("POST", "/work-orders", customer_name="Apex Pumps", product="Shaft", qty=1, po_ref="AP/402")
    c = TestClient(erp.app)
    assert c.get("/api/portal/track", params={"ref": "AP/402"}).status_code == 404
    assert c.get("/api/portal/track", params={"ref": wo["code"]}).status_code == 200


def test_one_number_from_two_customers_is_not_shown(api, web):  # noqa: F811
    _order(api, "Apex Pumps", "0077")
    _order(api, "Nova Valves", "0077")
    assert web("0077") == {"found": False}
    assert all(r["shared"] for r in api("GET", "/po-tracker")["rows"] if r["po_number"] == "0077")


def test_same_company_on_two_records_is_one_order(api, web):  # noqa: F811
    _order(api, "Omega Tools Pvt Ltd", "OM-5")
    _order(api, "Omega Tools Private Limited", "OM-5")
    assert web("OM-5")["found"]


def test_email_po_uses_its_own_date_and_newest_revision(api, web, erp):  # noqa: F811
    import asyncio
    c = _order(api, "Apex Pumps", "AP/999")
    base = {"kind": "customer_po", "status": "linked", "customer_id": c["id"], "customer_name": "Apex Pumps"}
    d0 = _ist() - timedelta(days=2)
    rows = [{**base, "id": "e1", "received_at": d0.isoformat(), "po": {"po_number": "4500", "po_date": d0.isoformat(), "lines": [{"description": "Shaft", "qty": 1}]}},
            {**base, "id": "e2", "received_at": _ist().isoformat(), "po": {"po_number": "4500", "po_date": _ist().isoformat(), "lines": [{"description": "Weld fixture", "qty": 1}]}},
            {**base, "id": "e3", "status": "needs_review", "received_at": d0.isoformat(), "po": {"po_number": "4501"}},
            {**base, "id": "e4", "received_at": "2025-01-01", "po": {"po_number": "4502", "po_date": "2025-01-01"}}]
    asyncio.run(erp.db.email_docs.insert_many(rows))
    a = web("PO 4500")
    assert a["expected_to"] == (d0 + timedelta(days=25)).isoformat()
    assert web("4501") == web("4502") == {"found": False}


def test_guessing_is_stopped_and_an_honest_customer_is_not(api, web):  # noqa: F811
    _order(api, "Apex Pumps", "AP/501")
    for i in range(9):
        assert web(f"guess{i}", ip="9.9.9.9") == {"found": False}
    assert web("AP/501", ip="9.9.9.9", code=429) == {"found": False, "wait": True}
    for _ in range(12):
        assert web("AP/501", ip="8.8.8.8")["found"]


def test_second_detail_switch(api, web):  # noqa: F811
    _order(api, "Apex Pumps", "AP/601")
    _order(api, "Nova Valves", "AP/601")
    api("PUT", "/po-tracker/settings", enabled=True, second_detail="company")
    try:
        assert web("AP/601") == web("nothing") == {"found": False, "need": "company"}
        assert web("AP/601", "Apex Pumps")["found"] and web("AP/601", "Wrong Co") == {"found": False}
        for _ in range(10):
            web("AP/601", "Wrong Co")
        web("AP/601", "Apex Pumps", code=429)
        api("PUT", "/po-tracker/settings", enabled=False, second_detail="none")
        assert web("AP/501") == {"found": False, "off": True}
    finally:
        api("PUT", "/po-tracker/settings", enabled=True, second_detail="none")


def test_lookups_stay_out_of_the_audit_log(api, web, erp):  # noqa: F811
    import asyncio
    web("anything")
    assert asyncio.run(erp.db.audit_logs.count_documents({"entity_id": "/api/portal/po-status"})) == 0


def test_an_older_po_with_no_news_is_told_from_one_with_news():
    assert pt.no_news(_t(90)) and not pt.no_news(_t(2))
    part = [{"status": "sent", "date": "2026-11-01", "lines": [{"description": "Shaft", "qty": 4, "rate": 5}]}]
    whole = [{"status": "sent", "date": "2026-11-01", "lines": [{"description": "Shaft", "qty": 10, "rate": 5}]}]
    assert pt.no_news(_t(90, invoices=part)) and not pt.no_news(_t(90, invoices=whole))
    assert not pt.no_news(_t(90, manual={"stage": "production"})) and not pt.no_news(_t(90, work_orders=[{"status": "in_progress"}]))
