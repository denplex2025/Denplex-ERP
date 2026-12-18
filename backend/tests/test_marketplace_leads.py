"""Tests for marketplace_leads.py: IndiaMART and TradeIndia answers, field mapping, time windows,
quantity parsing and key redaction. No Mongo and no network.

Row shapes follow IndiaMART's Pull API v2 field names (help.indiamart.com, lms-crm-integration-v2)
and the field names CRM integrators use for TradeIndia's My Inquiry API."""

from datetime import date, datetime, timedelta, timezone

import pytest

import marketplace_leads as ml

NOW = datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc)  # 13:30 IST

IM_ROW = {
    "UNIQUE_QUERY_ID": "2786541234",
    "QUERY_TYPE": "W",
    "QUERY_TIME": "2026-12-18 11:42:10",
    "SENDER_NAME": "Rakesh Patel",
    "SENDER_MOBILE": "+91-9812345678",
    "SENDER_EMAIL": "rakesh@example.in",
    "SENDER_COMPANY": "Patel Auto Components",
    "SENDER_CITY": "Rajkot",
    "SENDER_STATE": "Gujarat",
    "SENDER_COUNTRY_ISO": "IN",
    "SENDER_MOBILE_ALT": "+91-9822222222",
    "QUERY_PRODUCT_NAME": "Hydraulic Fixture",
    "QUERY_MESSAGE": "I am interested in buying Hydraulic Fixture.<br>Quantity : 4 Piece<br>Probable Order Value : Rs. 1 to 2 Lakh",
    "QUERY_MCAT_NAME": "Machining Fixtures",
}

TI_ROW = {
    "rfi_id": "98123",
    "sender_name": "Anil Shah",
    "sender_co": "Shah Precision",
    "sender_mobile": "9898989898",
    "sender_other_mobiles": "9898000000, 9898989898",
    "sender_email": "anil@example.in",
    "sender_city": "Vadodara",
    "sender_state": "Gujarat",
    "sender_country": "India",
    "product_name": "VMC Job Work",
    "subject": "Requirement for VMC Job Work",
    "message": "Need VMC machining of 200 pcs flanges, drawing attached.",
    "quantity": "200",
    "quantity_unit": "Pieces",
    "generated_date": "2026-12-17",
    "generated_time": "16:05:00",
}


# ------------------------------------------------------------------ IndiaMART

def test_indiamart_row_maps_to_lead_fields():
    n = ml.normalize_indiamart(IM_ROW)
    assert n["external_id"] == "indiamart:2786541234"
    assert n["legacy_external_id"] == "2786541234"
    assert n["name"] == "Rakesh Patel" and n["company"] == "Patel Auto Components"
    assert n["product"] == "Hydraulic Fixture"
    assert n["quantity"] == "4 Piece"
    assert n["city"] == "Rajkot" and n["state"] == "Gujarat"
    assert n["enquiry_type"] == "Direct enquiry"
    assert n["alt_phones"] == ["+91-9822222222"]
    # 11:42 IST is 06:12 UTC
    assert n["enquiry_at"].startswith("2026-12-18T06:12:10")
    assert "<br>" not in n["message"] and "Quantity : 4 Piece" in n["message"]


def test_indiamart_falls_back_to_category_and_placeholder_name():
    row = {"UNIQUE_QUERY_ID": "1", "QUERY_MCAT_NAME": "Jigs", "QUERY_TIME": "2026-12-18 09:00:00"}
    n = ml.normalize_indiamart(row)
    assert n["product"] == "Jigs" and n["name"] == "IndiaMART buyer" and n["quantity"] == ""


def test_indiamart_row_without_id_is_skipped():
    assert ml.normalize_indiamart({"SENDER_NAME": "x"}) is None


def test_indiamart_answers():
    assert ml.indiamart_rows({"CODE": 200, "STATUS": "SUCCESS", "RESPONSE": [IM_ROW]}) == [IM_ROW]
    assert ml.indiamart_rows({"CODE": "204", "MESSAGE": "There are no leads in the given time duration."}) == []
    with pytest.raises(ml.MarketplaceError) as e:
        ml.indiamart_rows({"CODE": 401, "MESSAGE": "Pull API Key that you are using is incorrect."})
    assert e.value.kind == "auth"
    with pytest.raises(ml.MarketplaceError) as e:
        ml.indiamart_rows({"CODE": 401, "MESSAGE": "Key has expired as it was no longer in use."})
    assert e.value.kind == "auth" and "expired" in e.value.message
    with pytest.raises(ml.MarketplaceError) as e:
        ml.indiamart_rows({"CODE": 429, "MESSAGE": "It is advised to hit this API once in every 5 minutes"})
    assert e.value.kind == "rate_limited"
    with pytest.raises(ml.MarketplaceError) as e:
        ml.indiamart_rows({"CODE": 500, "MESSAGE": "Some Error Occured."})
    assert e.value.kind == "server"
    with pytest.raises(ml.MarketplaceError):
        ml.indiamart_rows("not json")


def test_indiamart_window_first_run_is_under_seven_days():
    start, end = ml.indiamart_window(NOW, None)
    assert end == NOW
    assert timedelta(days=6, hours=23) < end - start < timedelta(days=7)


def test_indiamart_window_overlaps_last_sync():
    last = NOW - timedelta(minutes=15)
    start, _ = ml.indiamart_window(NOW, last)
    assert start == last - ml.INDIAMART_OVERLAP


def test_indiamart_window_never_older_than_seven_days():
    start, _ = ml.indiamart_window(NOW, NOW - timedelta(days=30))
    assert NOW - start < timedelta(days=7)


def test_indiamart_time_format_is_ist_without_space():
    assert ml.indiamart_time(NOW) == "18-Dec-202613:30:00"


# ------------------------------------------------------------------ TradeIndia

def test_tradeindia_row_maps_to_lead_fields():
    n = ml.normalize_tradeindia(TI_ROW)
    assert n["external_id"] == "tradeindia:98123"
    assert n["company"] == "Shah Precision" and n["product"] == "VMC Job Work"
    assert n["quantity"] == "200 Pieces"
    assert n["alt_phones"] == ["9898000000"]
    assert n["enquiry_at"].startswith("2026-12-17T10:35:00")  # 16:05 IST


def test_tradeindia_quantity_from_message_when_field_missing():
    row = {"rfi_id": "5", "subject": "Fixture", "message": "Order Quantity: 50 Nos\nDelivery Ahmedabad"}
    assert ml.normalize_tradeindia(row)["quantity"] == "50 Nos"


def test_tradeindia_answers():
    assert ml.tradeindia_rows([TI_ROW]) == [TI_ROW]
    assert ml.tradeindia_rows({"inquiries": [TI_ROW]}) == [TI_ROW]
    assert ml.tradeindia_rows([]) == []
    assert ml.tradeindia_rows({"message": "No inquiries found"}) == []
    with pytest.raises(ml.MarketplaceError) as e:
        ml.tradeindia_rows({"error": "Invalid key"})
    assert e.value.kind == "auth"


def test_tradeindia_dates():
    today = date(2026, 12, 18)
    assert ml.tradeindia_dates(today, None) == ("2026-12-11", "2026-12-18")
    last = datetime(2026, 12, 18, 2, 0, tzinfo=timezone.utc)
    assert ml.tradeindia_dates(today, last) == ("2026-12-17", "2026-12-18")
    old = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert ml.tradeindia_dates(today, old)[0] == "2026-11-18"


# ------------------------------------------------------------------ shared

def test_lead_doc_has_list_columns_and_uses_enquiry_time():
    n = ml.normalize_indiamart(IM_ROW)
    d = ml.lead_doc(n, "id-1", "2026-12-18T08:00:00+00:00")
    assert d["source"] == "indiamart" and d["status"] == "new"
    assert d["requirement"] == "Hydraulic Fixture (4 Piece)"
    assert d["location"] == "Rajkot, Gujarat"
    assert d["created_at"] == n["enquiry_at"] and d["imported_at"] == "2026-12-18T08:00:00+00:00"
    assert "Other numbers: +91-9822222222" in d["notes"]


def test_redact_removes_keys_from_urls_and_text():
    key = "mRyxE7tq5H3BTvex4XKC7l2NqVzE"
    url = f"https://mapi.indiamart.com/wservce/crm/crmListing/v2/?glusr_crm_key={key}&start_time=x"
    out = ml.redact(f"ConnectError for {url}", [key])
    assert key not in out and "glusr_crm_key=•••" in out
    out = ml.redact("GET my_inquiry.html?userid=123&profile_id=456&key=abcd", [])
    assert "123" not in out and "456" not in out and "abcd" not in out


def test_mask_secret():
    assert ml.mask_secret("abcdefghijkl") == "abc•••jkl"
    assert ml.mask_secret("abc") == "•••"


def test_extract_quantity_variants():
    assert ml.extract_quantity("Quantity: 100 Piece") == "100 Piece"
    assert ml.extract_quantity("Qty - 25 nos, urgent") == "25 nos"
    assert ml.extract_quantity("Need a quote for a fixture") == ""


def test_clamp_interval():
    assert ml.clamp_interval(1) == ml.MIN_INTERVAL_MIN
    assert ml.clamp_interval("30") == 30
    assert ml.clamp_interval(None) == ml.DEFAULT_INTERVAL_MIN
