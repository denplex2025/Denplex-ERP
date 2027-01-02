"""The faults found in the module review (Dec 2026), driven through the real API on an empty in-memory
database. Nothing here can reach the live one.
Run: cd backend && pip install -r requirements-dev.txt && python -m pytest tests/test_module_fixes.py"""
import os
import sys
from datetime import timedelta

import pytest

mongomock_motor = pytest.importorskip("mongomock_motor")
from fastapi.testclient import TestClient  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class _NoFiles:   # stored files are not part of these tests
    def __init__(self, *a, **k): pass


@pytest.fixture(scope="module")
def erp():
    import motor.motor_asyncio as motor
    mp = pytest.MonkeyPatch()
    mp.setattr(motor, "AsyncIOMotorClient", mongomock_motor.AsyncMongoMockClient)
    mp.setattr(motor, "AsyncIOMotorGridFSBucket", _NoFiles)
    for k, v in {"MONGO_URL": "mongodb://localhost:1", "DB_NAME": "test", "JWT_SECRET": "only-for-this-test-run-0123456789"}.items():
        mp.setenv(k, v)
    sys.modules.pop("server", None)
    import server
    server.app.dependency_overrides[server.get_current_user] = lambda: {"id": "u1", "email": "t@example.com", "name": "Tester", "role": "admin"}
    yield server
    sys.modules.pop("server", None)
    mp.undo()


@pytest.fixture(scope="module")
def api(erp):
    client = TestClient(erp.app)   # not entered as a context: start-up jobs (mail, Meta) stay off

    def call(method, path, **body):
        r = client.request(method, f"/api{path}", json=body or None)
        assert r.status_code == 200, f"{method} {path}: {r.status_code} {r.text[:300]}"
        return r.json()
    return call


def _invoice(api, party, total=1000, **extra):
    return api("POST", "/invoices", customer_id=party["id"], customer_name=party["name"], date="2026-10-01", status="sent",
               lines=[{"description": "Part", "qty": 1, "rate": total, "gst_rate": 0}], **extra)


def _binned(api, code):
    return [b for b in api("GET", "/recycle-bin") if b.get("title") == code]


def test_deleting_a_payment_opens_the_invoice_again_and_restoring_closes_it(api):
    c = api("POST", "/customers", name="Apex Test")
    inv = _invoice(api, c)
    status = lambda: next(i for i in api("GET", "/invoices") if i["id"] == inv["id"])["status"]  # noqa: E731
    pay = api("POST", "/payments-in", party_id=c["id"], party_name=c["name"], date="2026-10-05", amount=inv["total"],
              allocations=[{"document_id": inv["id"], "document_code": inv["code"], "document_type": "invoice", "amount": inv["total"]}])
    assert status() == "paid"
    api("DELETE", f"/payments-in/{pay['id']}")
    assert status() != "paid"
    entry = _binned(api, pay["code"])[0]
    api("POST", f"/recycle-bin/{entry['id']}/restore")
    assert status() == "paid"


def test_payment_out_answers_after_saving(api):
    s = api("POST", "/suppliers", name="Steel Test")
    doc = api("POST", "/payments-out", party_id=s["id"], party_name=s["name"], date="2026-10-05", amount=500, allocations=[])
    assert doc["code"] and [p for p in api("GET", "/payments-out") if p["id"] == doc["id"]]


def test_editing_a_work_order_keeps_what_the_form_does_not_show(api):
    c = api("POST", "/customers", name="WO Test")
    wo = api("POST", "/work-orders", customer_id=c["id"], customer_name=c["name"], product="Jig", qty=2, bom_id="bom-1", start_date="2026-10-01")
    api("PUT", f"/work-orders/{wo['id']}", product="Jig", qty=3)
    now = next(w for w in api("GET", "/work-orders") if w["id"] == wo["id"])
    assert (now["qty"], now["customer_id"], now["bom_id"], now["start_date"]) == (3, c["id"], "bom-1", "2026-10-01")


def test_a_lead_can_wait_to_be_checked(api):
    lead = api("POST", "/leads", name="Buyer", status="to_check")
    api("PUT", f"/leads/{lead['id']}", name="Buyer 2", status="to_check")
    now = next(x for x in api("GET", "/leads") if x["id"] == lead["id"])
    assert (now["name"], now["status"]) == ("Buyer 2", "to_check")


def test_dashboard_counts_late_jobs_and_short_items(api, erp):
    before = api("GET", "/dashboard/shopfloor")
    late = (erp.ist_today() - timedelta(days=3)).isoformat()
    wo = api("POST", "/work-orders", customer_name="Late Test", product="Fixture", qty=1, due_date=late)
    api("POST", "/work-orders", customer_name="Late Test", product="Fixture", qty=1, due_date=erp.ist_today().isoformat())   # due today is not late
    api("POST", "/inventory/items", sku="LOW-1", name="End mill", qty_on_hand=1, reorder_level=5)
    api("POST", "/inventory/items", sku="LOW-2", name="No reorder level", qty_on_hand=0, reorder_level=0)
    now = api("GET", "/dashboard/shopfloor")
    assert now["delayed_jobs"] - before["delayed_jobs"] == 1
    assert now["material_shortage"] - before["material_shortage"] == 1
    assert wo["code"] in [w["code"] for w in now["delayed_list"]]
    assert "LOW-1" in [i["sku"] for i in now["low_stock_top"]]


def test_reminders_skip_drafts_and_remember_the_last_one(api):
    c = api("POST", "/customers", name="Overdue Test", phone="9800000000", email="a@example.com")
    due = _invoice(api, c, due_date="2026-10-15")
    draft = api("POST", "/invoices", customer_id=c["id"], customer_name=c["name"], date="2026-10-01", due_date="2026-10-15", status="draft",
                lines=[{"description": "Part", "qty": 1, "rate": 10, "gst_rate": 0}])
    rows = {r["code"]: r for r in api("GET", "/reports/overdue")["overdue"]}
    assert draft["code"] not in rows
    row = rows[due["code"]]
    assert (row["phone"], row["email"], row["last_reminder"]) == ("9800000000", "a@example.com", None)
    api("POST", "/payment-reminders", customer_key=row["customer_key"], customer_name=c["name"], channel="whatsapp", invoices=[due["code"]], amount=1000)
    row = next(r for r in api("GET", "/reports/overdue")["overdue"] if r["code"] == due["code"])
    assert row["last_reminder"]["channel"] == "whatsapp"


def test_deleted_records_wait_in_the_recycle_bin(api):
    for path, body in {"/employees": {"name": "Test Worker"}, "/leads": {"name": "Test Lead"}}.items():
        doc = api("POST", path, **body)
        api("DELETE", f"{path}/{doc['id']}")
        entries = [b for b in api("GET", "/recycle-bin") if b.get("doc_id") == doc["id"] or b.get("title") in (doc.get("name"), doc.get("code"))]
        assert entries, path


# ---------- Companies: customer, supplier or both ----------
def _refused(erp, status, **body):
    r = TestClient(erp.app).post("/api/parties", json=body)
    assert r.status_code == status, r.text
    return r.json()["detail"]


def _sides(api, name):
    return [[p for p in api("GET", path) if p["name"] == name] for path in ("/customers", "/suppliers")]


def test_customer_becomes_both_and_back(api):
    c = api("POST", "/parties", role="customer", name="Jobwork Test", phone="98", gstin="24AAAAA0000A1Z5", address="GIDC")
    both = api("POST", "/parties", role="both", name="Jobwork Test", customer_id=c["customer_id"])
    assert both["supplier_id"] == both["customer_id"] == c["customer_id"]   # one id for one company
    (cust,), (supp,) = _sides(api, "Jobwork Test")
    assert (supp["phone"], supp["gstin"], supp["address"]) == ("98", "24AAAAA0000A1Z5", "GIDC") and cust["code"]
    api("POST", "/parties", role="both", name="Jobwork Test Ltd", phone="77", customer_id=cust["id"], supplier_id=supp["id"])
    (cust,), (supp,) = _sides(api, "Jobwork Test Ltd")
    assert cust["phone"] == supp["phone"] == "77" and supp["gstin"] == "24AAAAA0000A1Z5"   # changed on both, the rest kept
    api("POST", "/parties", role="customer", name="Jobwork Test Ltd", customer_id=cust["id"], supplier_id=supp["id"])
    assert [len(x) for x in _sides(api, "Jobwork Test Ltd")] == [1, 0]
    assert _binned(api, "Jobwork Test Ltd")   # the supplier record can be restored


def test_a_side_with_documents_stays(api, erp):
    ids = api("POST", "/parties", role="both", name="Busy Test")
    _invoice(api, {"id": ids["customer_id"], "name": "Busy Test"})
    api("POST", "/payments-out", party_id=ids["supplier_id"], party_name="Busy Test", date="2026-10-05", amount=5, allocations=[])
    assert "1 sale invoice, so it stays a customer" in _refused(erp, 409, role="supplier", name="Busy Test", **{k: ids[k] for k in ("customer_id", "supplier_id")})
    assert "1 payment made" in _refused(erp, 409, role="customer", name="Busy Test", **{k: ids[k] for k in ("customer_id", "supplier_id")})
    assert [len(x) for x in _sides(api, "Busy Test")] == [1, 1]


def test_the_same_name_is_not_added_twice(api, erp):
    api("POST", "/parties", role="supplier", name="Twice Test")
    assert "already in the list as a supplier" in _refused(erp, 409, role="customer", name=" twice test ")
    assert [len(x) for x in _sides(api, "Twice Test")] == [0, 1]


def test_opening_balance_is_not_copied_to_the_other_side(api, erp):
    ids = api("POST", "/parties", role="customer", name="Opening Test")
    erp.app  # the balance comes from the Vyapar import, so it is set in the database here
    import asyncio
    asyncio.run(erp.db.customers.update_one({"id": ids["customer_id"]}, {"$set": {"opening_balance": 700.0, "state": "Gujarat"}}))
    api("POST", "/parties", role="both", name="Opening Test", customer_id=ids["customer_id"])
    supp = _sides(api, "Opening Test")[1][0]
    assert "opening_balance" not in supp and supp["state"] == "Gujarat"
    st = api("GET", f"/parties/{ids['customer_id']}/statement/filtered?kind=both")
    assert st["opening_balance"] == 700.0


def test_the_state_typed_for_a_company_reaches_both_records(api):
    """The state decides IGST or CGST+SGST for a company with no GSTIN."""
    ids = api("POST", "/parties", role="both", name="State Test", state="Tamil Nadu")
    assert [side[0]["state"] for side in _sides(api, "State Test")] == ["Tamil Nadu"] * 2
    api("POST", "/parties", role="both", name="State Test", state="Kerala", **ids_only(ids))
    assert [side[0]["state"] for side in _sides(api, "State Test")] == ["Kerala"] * 2


def ids_only(ids):
    return {k: ids[k] for k in ("customer_id", "supplier_id")}


def test_ledger_and_statement_of_a_company_that_is_both(api):
    ids = api("POST", "/parties", role="both", name="Contra Test")
    inv = _invoice(api, {"id": ids["customer_id"], "name": "Contra Test"}, total=1000)
    api("POST", "/vendor-bills", supplier_id=ids["supplier_id"], supplier_name="Contra Test", supplier_invoice_no="B1", date="2026-10-02",
        lines=[{"description": "Turning", "qty": 1, "rate": 400, "gst_rate": 0}])
    led = api("GET", f"/parties/{ids['customer_id']}/transactions?kind=both")
    assert led["kind"] == "both" and sorted(t["side"] for t in led["transactions"]) == ["customer", "supplier"]
    st = api("GET", f"/parties/{ids['customer_id']}/statement/filtered?kind=both")
    assert st["closing_balance"] == round(inv["total"] - 400, 2)
    assert api("GET", f"/parties/{ids['customer_id']}/statement/filtered?kind=supplier")["closing_balance"] == -400


def test_sales_can_change_customers_but_not_suppliers(api, erp):
    ids = api("POST", "/parties", role="both", name="Role Test", phone="1")
    key = erp.get_current_user
    admin = erp.app.dependency_overrides[key]
    erp.app.dependency_overrides[key] = lambda: {"id": "u2", "email": "s@example.com", "name": "Sales", "role": "sales"}
    try:
        both = {k: ids[k] for k in ("customer_id", "supplier_id")}
        assert "supplier" in _refused(erp, 403, role="customer", name="Role Test", **both)
        assert "change its name" in _refused(erp, 403, role="both", name="Role Test 2", **both)
        api("POST", "/parties", role="both", name="Role Test", phone="2", **both)
        assert api("POST", "/parties", role="customer", name="Sales Added")["customer_id"]
        assert "supplier" in _refused(erp, 403, role="supplier", name="Sales Added 2")
    finally:
        erp.app.dependency_overrides[key] = admin
    (cust,), (supp,) = _sides(api, "Role Test")
    assert (cust["phone"], supp["phone"]) == ("2", "1")


# ---- what the first look at the live ERP turned up (29 Dec 2026)

def test_gstr1_takes_a_missing_gstin_from_the_company_record(api):
    c = api("POST", "/customers", name="Registered Ltd", gstin="24ABCDE1234F1Z5")
    walk_in = api("POST", "/customers", name="Walk in")
    a, b = _invoice(api, c), _invoice(api, walk_in)       # neither invoice carries a GSTIN, like the ones from Vyapar
    g = api("GET", "/reports/gst/summary?date_from=2026-10-01&date_to=2026-10-01")["gstr1"]
    row = next(r for r in g["b2b"] if r["invoice_no"] == a["code"])
    assert row["gstin"] == "24ABCDE1234F1Z5"
    assert b["code"] not in [r["invoice_no"] for r in g["b2b"]] and g["b2c"]
    # only the report is filled in; the invoice itself is left as it is
    assert not next(i for i in api("GET", "/invoices") if i["id"] == a["id"]).get("customer_gstin")


def test_payments_are_listed_newest_date_first(api):
    c = api("POST", "/customers", name="Payer")
    for d in ("2026-10-03", "2026-10-09", "2026-10-06"):
        api("POST", "/payments-in", party_id=c["id"], party_name=c["name"], date=d, amount=10)
        api("POST", "/payments-out", party_id=c["id"], party_name=c["name"], date=d, amount=10)
    for side in ("in", "out"):
        dates = [p["date"][:10] for p in api("GET", f"/payments-{side}")]
        assert dates == sorted(dates, reverse=True)


def test_shop_floor_counts(api):
    m0 = api("GET", "/dashboard/shopfloor")
    api("POST", "/inventory/items", sku="LOW-9", name="Low bar", qty_on_hand=2, reorder_level=5)
    api("POST", "/inventory/items", sku="NOLEVEL-9", name="No level", qty_on_hand=0, reorder_level=0)
    m = api("GET", "/dashboard/shopfloor")
    assert m["material_shortage"] == m0["material_shortage"] + 1
    assert "NOLEVEL-9" not in [i["sku"] for i in m["low_stock_top"]]
    assert [s["key"] for s in m["workflow_stages"]] == ["planned", "in_progress", "qc", "on_hold", "completed"]
