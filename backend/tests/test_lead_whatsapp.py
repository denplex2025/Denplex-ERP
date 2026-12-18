"""Tests for lead_whatsapp.py: who gets the WhatsApp welcome, the template's blanks, phone
numbers, AiSensy's answers and key redaction. No Mongo and no network."""

from datetime import datetime, timedelta, timezone

import pytest

import lead_whatsapp as lw

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
ON = {"enabled": True, "enabled_at": (NOW - timedelta(days=1)).isoformat()}


def lead(**kw):
    base = {
        "id": "l1", "name": "Rakesh Patel", "company": "Patel Auto", "phone": "+91-9812345678",
        "source": "indiamart", "product": "Hydraulic Fixture",
        "enquiry_at": (NOW - timedelta(hours=1)).isoformat(),
        "imported_at": (NOW - timedelta(minutes=5)).isoformat(),
    }
    base.update(kw)
    return base


@pytest.mark.parametrize("raw,want", [
    ("+91-9812345678", "+919812345678"),
    ("09812345678", "+919812345678"),
    ("919812345678", "+919812345678"),
    ("98123 45678", "+919812345678"),
    ("+1 415 555 0100", ""),          # foreign
    ("079-26401234", ""),             # Ahmedabad landline
    ("5812345678", ""),               # not a mobile series
    ("9999999999", ""),
    ("", ""), (None, ""),
])
def test_india_mobile(raw, want):
    assert lw.india_mobile(raw) == want


def test_template_params_fill_three_blanks():
    assert lw.template_params(lead()) == ["Rakesh", "Hydraulic Fixture", "IndiaMART"]
    assert lw.template_params(lead(source="tradeindia"))[2] == "TradeIndia"
    assert lw.template_params(lead(source="indiamart_email"))[2] == "IndiaMART"
    assert len(lw.template_params(lead())) == lw.TEMPLATE_PARAM_COUNT
    assert lw.SUGGESTED_TEMPLATE_BODY.count("{{") == lw.TEMPLATE_PARAM_COUNT


@pytest.mark.parametrize("name,want", [
    ("RAKESH PATEL", "Rakesh"), ("mr. amit shah", "Amit"), ("Buyer", "there"), ("", "there"),
    ("Dr Neha", "Neha"), ("123", "there"), ("McDonald Rao", "McDonald"),
])
def test_first_name(name, want):
    assert lw.first_name(name) == want


def test_product_fallback_and_trim():
    assert lw.product_phrase(lead(product="")) == lw.PRODUCT_FALLBACK
    long = "CNC machined aluminium housing for drone inertial measurement unit with anodising and inspection report"
    p = lw.product_phrase(lead(product=long))
    assert len(p) <= 60 and long.startswith(p)
    assert "\n" not in lw.product_phrase(lead(product="Jig\nand   fixture"))


def test_who_gets_it():
    assert lw.skip_reason(lead(), ON, NOW) == ("", "+919812345678")
    assert lw.skip_reason(lead(), {"enabled": False}, NOW)[0] == "switched_off"
    assert lw.skip_reason(lead(), {**ON, "sources": ["tradeindia"]}, NOW)[0] == "source_off"
    assert lw.skip_reason(lead(), {**ON, "sources": []}, NOW)[0] == "source_off"
    assert lw.skip_reason(lead(source="manual"), ON, NOW)[0] == "source_off"
    # imported before the switch was turned on
    early = lead(imported_at=(NOW - timedelta(days=2)).isoformat())
    assert lw.skip_reason(early, ON, NOW)[0] == "before_switch_on"
    # the first email read brings in enquiries up to 14 days old
    old = lead(enquiry_at=(NOW - timedelta(days=5)).isoformat())
    assert lw.skip_reason(old, ON, NOW)[0] == "too_old"
    assert lw.skip_reason(lead(phone="079-26401234"), ON, NOW)[0] == "no_mobile"


def test_request_body():
    b = lw.request_body("KEY123", " lead_welcome ", "+919812345678", lead())
    assert b == {
        "apiKey": "KEY123", "campaignName": "lead_welcome", "destination": "+919812345678",
        "userName": "Rakesh Patel", "templateParams": ["Rakesh", "Hydraulic Fixture", "IndiaMART"],
        "source": "IndiaMART lead",
    }


def test_answers():
    assert lw.read_answer(200, {"success": "true", "submitted_message_id": "abc"}, "")["id"] == "abc"
    assert lw.read_answer(200, None, "Success.")["ok"]
    with pytest.raises(lw.SendError) as e:
        lw.read_answer(401, {"message": "Invalid API key"}, "")
    assert e.value.kind == "auth"
    with pytest.raises(lw.SendError) as e:
        lw.read_answer(400, {"message": "Campaign does not exist or is not live"}, "")
    assert e.value.kind == "campaign"
    with pytest.raises(lw.SendError) as e:
        lw.read_answer(400, {"message": "Template params does not match the campaign"}, "")
    assert e.value.kind == "params"
    with pytest.raises(lw.SendError) as e:
        lw.read_answer(200, {"success": False, "message": "Invalid destination"}, "")
    assert e.value.kind == "number"
    with pytest.raises(lw.SendError) as e:
        lw.read_answer(403, {"message": "You need a minimum of PRO plan to use this feature"}, "")
    assert e.value.kind == "plan"
    with pytest.raises(lw.SendError) as e:
        lw.read_answer(502, None, "")
    assert e.value.kind == "server"


def test_redact_and_mask():
    key = "eyJhbGciOiJIUzI1NiJ9.secretpart"
    assert key not in lw.redact(f"bad request apiKey={key}", [key])
    assert "secretpart" not in lw.redact('{"apiKey": "other-secretpart"}', [])
    assert lw.mask_secret(key) == "eyJh…part"
    assert lw.mask_secret("short") == "••••"


def test_limits_and_names():
    assert lw.clamp_daily_limit("x") == lw.DEFAULT_DAILY_LIMIT
    assert lw.clamp_daily_limit(0) == 1 and lw.clamp_daily_limit(10000) == lw.MAX_DAILY_LIMIT
    assert lw.valid_campaign_name("Lead welcome")
    assert not lw.valid_campaign_name("") and not lw.valid_campaign_name("a\nb")
