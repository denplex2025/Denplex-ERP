"""E-way bills: what is sent, what stops a filing, what an answer means, and what a bill locks.
Run: cd backend && python -m pytest tests/test_eway.py"""
import os
import sys
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import eway as E  # noqa: E402

NOW = datetime(2026, 12, 28, 11, 0, tzinfo=E.IST)
US = {"company_gstin": "24AAAAA0000A1Z5", "company_name": "Test Works", "company_address": "Shed 1, Santej"}


def line(**k):
    return {"description": "Fixture", "hsn": "84662000", "qty": 2, "unit": "Nos", "rate": 50000, "gst_rate": 18, **k}


def invoice(lines=None, inter=True, charges=0.0, charge_gst=0.0, round_off=0.0, tds=0.0, **k):
    lines = lines or [line()]
    sub = sum(E.line_value(l) for l in lines)
    gst = sum(E.line_value(l) * l["gst_rate"] / 100 for l in lines) + charge_gst
    return {"id": "i1", "code": "2627/0042", "date": "2026-12-28", "status": "sent", "invoice_type": "gst", "customer_id": "c1",
            "customer_name": "Buyer Ltd", "customer_gstin": "27BBBBB0000B1Z5", "place_of_supply": "Maharashtra", "is_interstate": inter,
            "lines": lines, "subtotal": sub, "round_off": round_off, "tds": tds, "igst": gst if inter else 0,
            "cgst": 0 if inter else gst / 2, "sgst": 0 if inter else gst / 2, "total": round(sub + gst + charges + round_off - tds, 2), **k}


def form(**k):
    return {"transaction_type": "Regular", "dispatch_state": "Gujarat", "dispatch_place": "Santej", "dispatch_pin": "382721",
            "dispatch_address": "Shed 1, Santej", "ship_state": "Maharashtra", "ship_place": "Pune", "ship_pin": "411001",
            "ship_address": "Plot 9, Pune", "mode": "Road", "vehicle_no": "gj 01-ab 1234", "distance_km": 650, **k}


def prep(inv=None, d=None, **k):
    return E.prepare(inv or invoice(), d or form(), US, US["company_gstin"], now=NOW, **k)


def adds_up(p):
    parts = sum(p[k] for k in ("totalValue", "cgstValue", "sgstValue", "igstValue", "cessValue", "cessNonAdvolValue", "otherValue"))
    assert abs(parts - p["totInvValue"]) < 0.01
    assert abs(sum(i["taxableAmount"] for i in p["itemList"]) - p["totalValue"]) < 0.01


def test_plain_bill_is_complete():
    out = prep()
    p = out["payload"]
    assert out["problems"] == []
    assert p["transactionType"] == 1 and p["docNo"] == "2627/0042" and p["docDate"] == "28/12/2026"
    assert p["vehicleNo"] == "GJ01AB1234" and p["transMode"] == "1" and p["fromPlace"] == "Santej"
    assert (p["fromStateCode"], p["actFromStateCode"], p["toStateCode"], p["actToStateCode"]) == (24, 24, 27, 27)
    assert out["summary"]["days"] == 4
    adds_up(p)


def test_money_adds_up():
    p = prep(invoice([line(discount_pct=10, discount_amount=500)]))["payload"]
    assert p["totalValue"] == 89500 and p["itemList"][0]["taxableAmount"] == 89500
    adds_up(p)
    out = prep(invoice(charges=1000, charge_gst=180))
    assert out["payload"]["otherValue"] == 1000 and not out["problems"]
    adds_up(out["payload"])
    out = prep(invoice(tds=2000))                       # held back on payment, not off the value
    assert out["payload"]["totInvValue"] == 118000 and out["payload"]["otherValue"] == 0
    out = prep(invoice([line(rate=50000.33)], round_off=-0.78))
    assert not out["problems"]
    adds_up(out["payload"])


def test_customer_without_gstin():
    p = prep(invoice(customer_gstin=""))["payload"]
    assert p["toGstin"] == "URP" and p["toStateCode"] == 27


def test_units():
    assert [E.unit_code(u)[0] for u in ("Kg", "Meter", "Pair", "Nos", "pcs", "Sq.Ft", "SET", None)] == \
        ["KGS", "MTR", "PRS", "NOS", "PCS", "SQF", "SET", "NOS"]
    out = prep(invoice([line(unit="jhola")]))
    assert out["payload"]["itemList"][0]["qtyUnit"] == "OTH" and out["warnings"] and not out["problems"]


def test_ship_to_another_state_needs_its_type():
    inv, d = invoice(), form(ship_state="24-Gujarat", ship_pin="380001", ship_place="Ahmedabad")
    assert any("Bill To - Ship To" in x for x in prep(inv, d)["problems"])
    out = prep(inv, {**d, "transaction_type": "Bill To - Ship To"})
    assert not out["problems"] and out["payload"]["transactionType"] == 2
    assert out["payload"]["toStateCode"] == 27 and out["payload"]["actToStateCode"] == 24


def test_an_empty_form_is_stopped():
    text = " ".join(E.prepare(invoice(), {}, {**US, "company_address": ""}, US["company_gstin"], now=NOW)["problems"])
    for word in ("PIN code for the dispatch", "PIN code for the delivery", "city the goods go to", "vehicle number"):
        assert word in text


def test_other_stops():
    def says(word, inv=None, d=None):
        assert any(word in x for x in prep(inv, d)["problems"]), word
    says("16 characters", invoice(code="DENPLEX/2026-27/00042"))
    says("180 days", invoice(date="2026-06-01"))
    says("future", invoice(date="2026-12-30"))
    says("HSN", invoice([line(hsn="")]))
    says("service", invoice([line(hsn="998898")]))
    says("draft", invoice(status="draft"))
    says("Only GST", invoice(invoice_type="export"))
    says("IGST", invoice(customer_gstin="24CCCCC0000C1Z5", place_of_supply="Gujarat"), form(ship_state="Gujarat", ship_pin="380001"))
    says("same, so type", None, form(ship_pin="382721", distance_km=0))
    says("transport document number", None, form(mode="Rail"))
    says("vehicle number doesn't", None, form(vehicle_no="GJ1"))


def test_transporter_id_alone_makes_part_a():
    out = prep(None, form(vehicle_no="", transporter_id="24ddddd0000d1z5"))
    p = out["payload"]
    assert not out["problems"] and p["transMode"] == "" and p["vehicleType"] == "" and p["transporterId"] == "24DDDDD0000D1Z5"


def test_test_bills_hold_no_real_customer():
    p = prep(test=True)["payload"]
    assert p["toGstin"] == E.TEST_BUYER_GSTIN and p["toTrdName"] == "Test customer"
    assert p["docNo"] == "T261228110000" and len(p["docNo"]) <= 16


def test_cancel_reasons_are_the_eway_ones():
    assert E.CANCEL_REASONS["2"] == "Order cancelled" and E.CANCEL_REASONS["3"] == "Data entry mistake"


def test_answers():
    assert E.read_answer(200, {"success": True, "result": {"ewayBillNo": 1}})["outcome"] == "ok"
    assert E.read_answer(200, {"success": False, "message": "Invalid HSN Code"})["outcome"] == "refused"
    assert E.read_answer(200, {"success": False, "message": "604: E-way bill(s) are already generated for the same document number"})["duplicate"]
    assert E.read_answer(401, {"error": "invalid_token"})["outcome"] == "login"
    for status, body in ((504, None), (200, None), (500, {"success": False, "message": "Internal Server Error"}),
                         (200, {"success": False, "message": "GSP timed out, try after some time"})):
        assert E.read_answer(status, body)["outcome"] == "unknown"


def test_record():
    r = E.record_from({"ewayBillNo": 12345678901234, "ewayBillDate": "28/12/2026 11:05:00 PM", "validUpto": "01/01/2027 11:59:00 PM",
                       "alert": "Distance between these two pincodes is 655"}, {})
    assert r["eway_bill_no"] == "12345678901234" and r["eway_generated_at"] == "2026-12-28"
    assert r["eway_valid_until"] == "2027-01-01" and r["eway_distance_km"] == 655
    assert E.record_from({"ewayBillNo": None}, {}) == {}


def test_lost_answer_is_found_again():
    rows = [{"docNo": "X", "ewbNo": 1}, {"docNo": "2627/0042", "ewbNo": 9, "status": "CNL"}, {"docNo": "2627/0042", "ewbNo": 7, "status": "ACT"}]
    assert E.find_by_document(rows, "2627/0042")["ewbNo"] == 7 and E.find_by_document(None, "x") is None
    assert E.lookup_days(NOW - timedelta(days=1), "2026-12-28", NOW) == ["28/12/2026", "27/12/2026"]


def test_validity_and_locks():
    assert [E.validity_days(k) for k in (0, 200, 201, 650)] == [1, 1, 2, 4] and E.validity_days(45, True) == 3
    assert E.valid_until(date(2026, 12, 28), 100) == date(2026, 12, 29)
    inv = invoice(eway_bill_no="1", eway_valid_until="2026-12-28")
    assert E.bill_state(inv, NOW) == "active" and E.bill_state(inv, NOW + timedelta(days=1)) == "expired"
    assert E.bill_state({**inv, "eway_valid_until": "01/01/2024"}, NOW) == "expired"        # how it used to be stored
    assert E.edit_block(inv, {**inv, "notes": "paid", "status": "paid"}, NOW) == ""
    assert "items" in E.edit_block(inv, {**inv, "lines": [line(qty=3)]}, NOW)
    assert "locked" in E.edit_block(inv, dict(inv), NOW + timedelta(days=1))
    assert E.delete_block(inv, NOW) and not E.delete_block(invoice(), NOW)
    waiting = invoice(eway_filing={"status": "unknown"})
    assert "Look it up" in E.edit_block(waiting, {**waiting, "lines": []}, NOW) and E.edit_block(waiting, dict(waiting), NOW) == ""
    assert E.edit_block(invoice(), {**invoice(), "lines": []}, NOW) == ""


def test_cancel_window():
    made = (NOW - timedelta(hours=23)).isoformat()
    assert E.cancel_block(made, NOW) == "" and E.cancel_block(made, NOW + timedelta(hours=2)) and E.cancel_block("", NOW) == ""


def test_details_keep_only_form_fields():
    assert E.clean_details({"ship_pin": "1", "irn": "", "gsp_response": {}, "total_value": 5}) == {"ship_pin": "1"}


def test_reverse_charge_and_export_are_left_to_the_portal():
    assert any("Reverse charge" in x for x in prep(invoice(reverse_charge=True))["problems"])
    assert any("Only GST sale" in x for x in prep(invoice(invoice_type="export"))["problems"])
