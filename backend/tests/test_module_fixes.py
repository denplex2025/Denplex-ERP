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
