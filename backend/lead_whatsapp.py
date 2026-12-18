"""A WhatsApp welcome to each new IndiaMART / TradeIndia lead, sent from the business number
through AiSensy.

Kept out of server.py on purpose, like marketplace_leads.py: everything here is pure (no database,
no auth, no network), so it can be tested without Mongo and read in one sitting. server.py owns
the settings, storage, the send and the routes.

How AiSensy takes a message from other software (checked December 2026, aisensy.com/docs and
AiSensy's partner FAQ):

* POST https://backend.aisensy.com/campaign/t1/api/v2 with a JSON body:
    apiKey        the project's API Campaign key (AiSensy > Manage / Developer > API Key)
    campaignName  an API campaign whose status is Live, built on a Meta-approved template
    destination   the buyer's number, ideally +91XXXXXXXXXX
    userName      the buyer's name (required by AiSensy)
    templateParams one string per {{n}} in the template, in order; a wrong count is rejected
    source        optional lead source; AiSensy uses it to build a segment
  A 200 means AiSensy took the message. A new number becomes a contact in AiSensy on its own.
* WhatsApp only lets a business start a chat with an approved template, which is why the
  wording lives in AiSensy (and Meta) and the ERP only fills in the blanks.

The API key sits in the request body, not the URL, but every error kept is still run through
redact() so the key can never reach a log or the Settings screen.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

AISENSY_URL = "https://backend.aisensy.com/campaign/t1/api/v2"

# The template has three blanks: {{1}} buyer's first name, {{2}} what they asked about,
# {{3}} where they asked (IndiaMART / TradeIndia).
TEMPLATE_PARAM_COUNT = 3
SUGGESTED_TEMPLATE_NAME = "lead_enquiry_ack"
SUGGESTED_TEMPLATE_BODY = (
    "Hello {{1}}, thank you for your enquiry about {{2}} on {{3}}.\n\n"
    "This is Denplex Engineering Company, Ahmedabad. Our team will review your requirement "
    "and get back to you shortly.\n\n"
    "To help us prepare your quote, you can reply here with your drawing (PDF or STEP), "
    "material and quantity."
)
SUGGESTED_TEMPLATE_FOOTER = "Reply STOP to stop these messages"

# Which lead sources may get the welcome. Manual leads never do.
SOURCES = ("indiamart", "indiamart_email", "tradeindia")
SOURCE_PLACE = {"indiamart": "IndiaMART", "indiamart_email": "IndiaMART", "tradeindia": "TradeIndia"}

DEFAULT_DAILY_LIMIT = 30
MIN_DAILY_LIMIT = 1
MAX_DAILY_LIMIT = 300

# A welcome only makes sense soon after the buyer asked. Older enquiries (the first email read
# goes 14 days back) are left alone.
MAX_ENQUIRY_AGE = timedelta(hours=48)
# The same buyer often asks twice; one welcome per number in this window.
REPEAT_WINDOW = timedelta(days=30)

PRODUCT_FALLBACK = "our machining services"
NAME_FALLBACK = "there"
_MAX_PARAM = 60

_NAMEISH_JUNK = {"buyer", "customer", "user", "na", "n/a", "unknown", "mr", "mrs", "ms", "dr", "sir", "madam"}


class SendError(Exception):
    """kind is one of: plan, auth, campaign, params, number, server, format, network."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


# ----------------------------------------------------------------------------- helpers

def redact(text: Any, secrets: Iterable[str]) -> str:
    out = str(text or "")
    for s in secrets:
        if s and len(s) >= 4:
            out = out.replace(s, "••••")
    out = re.sub(r'("?apiKey"?\s*[:=]\s*"?)[^",\s}]+', r"\1••••", out, flags=re.I)
    return out[:400]


def mask_secret(s: str) -> str:
    s = (s or "").strip()
    if len(s) <= 8:
        return "••••"
    return f"{s[:4]}…{s[-4:]}"


def clamp_daily_limit(v: Any) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        return DEFAULT_DAILY_LIMIT
    return max(MIN_DAILY_LIMIT, min(MAX_DAILY_LIMIT, n))


def valid_campaign_name(name: str) -> bool:
    name = (name or "").strip()
    return 1 <= len(name) <= 120 and not re.search(r"[\r\n\t]", name)


def india_mobile(raw: Any) -> str:
    """+91 and ten digits for an Indian mobile number, else "". Marketplace numbers come as
    '+91-9812345678', '09812345678', '919812345678' or with spaces. Landlines and foreign numbers
    are skipped: they can't take WhatsApp from this setup reliably and a wrong guess costs money."""
    s = str(raw or "").strip()
    if not s:
        return ""
    if s.startswith("+") and not s.startswith("+91"):
        return ""
    if re.match(r"^0\d{2,4}-", s):
        return ""  # STD code written with a dash, like 079-26401234: a landline
    digits = re.sub(r"\D", "", s)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) != 10 or digits[0] not in "6789":
        return ""
    if len(set(digits)) == 1:  # 9999999999 and friends
        return ""
    return "+91" + digits


def _one_line(s: Any) -> str:
    # Meta rejects a template parameter with a new line, a tab or more than 4 spaces in a row.
    s = re.sub(r"[\r\n\t]+", " ", str(s or ""))
    s = re.sub(r" {2,}", " ", s).strip()
    return s


def first_name(name: Any) -> str:
    s = _one_line(name)
    s = re.sub(r"^(mr|mrs|ms|miss|dr|shri|smt)\.?\s+", "", s, flags=re.I)
    word = s.split(" ")[0] if s else ""
    word = word.strip(".,-")
    if not word or word.lower() in _NAMEISH_JUNK or not re.search(r"[A-Za-z\u0900-\u0AFF]", word):
        return NAME_FALLBACK
    if word.isupper() or word.islower():
        word = word[:1].upper() + word[1:].lower()
    return word[:_MAX_PARAM]


def product_phrase(lead: Dict[str, Any]) -> str:
    p = _one_line(lead.get("product") or "")
    if not p:
        return PRODUCT_FALLBACK
    if len(p) > _MAX_PARAM:
        p = p[:_MAX_PARAM].rsplit(" ", 1)[0].rstrip(",;:-")
    return p or PRODUCT_FALLBACK


def template_params(lead: Dict[str, Any]) -> List[str]:
    return [
        first_name(lead.get("name")),
        product_phrase(lead),
        SOURCE_PLACE.get(lead.get("source", ""), "IndiaMART"),
    ]


def _parse(iso: Any) -> Optional[datetime]:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


# ----------------------------------------------------------------------------- who gets one

def skip_reason(lead: Dict[str, Any], cfg: Dict[str, Any], now: datetime) -> Tuple[str, str]:
    """('', phone) when this lead should get the welcome, else (reason, '').
    The repeat-number and daily-limit checks need the database and live in server.py."""
    if not cfg.get("enabled"):
        return "switched_off", ""
    sources = cfg.get("sources")
    if lead.get("source") not in (SOURCES if sources is None else sources):
        return "source_off", ""
    enabled_at = _parse(cfg.get("enabled_at"))
    imported = _parse(lead.get("imported_at")) or _parse(lead.get("created_at"))
    if enabled_at and imported and imported < enabled_at:
        return "before_switch_on", ""
    asked = _parse(lead.get("enquiry_at")) or imported
    if asked and now - asked > MAX_ENQUIRY_AGE:
        return "too_old", ""
    phone = india_mobile(lead.get("phone"))
    if not phone:
        return "no_mobile", ""
    return "", phone


SKIP_LABELS = {
    "switched_off": "Welcome messages are switched off",
    "source_off": "Welcome messages are off for this marketplace",
    "before_switch_on": "Came in before the welcome was switched on",
    "too_old": "The enquiry is more than 2 days old",
    "no_mobile": "No Indian mobile number on the enquiry",
    "repeat": "This number already got a welcome in the last 30 days",
    "daily_limit": "Today's limit was reached",
}


def request_body(api_key: str, campaign: str, phone: str, lead: Dict[str, Any]) -> Dict[str, Any]:
    params = template_params(lead)
    assert len(params) == TEMPLATE_PARAM_COUNT
    return {
        "apiKey": api_key,
        "campaignName": campaign.strip(),
        "destination": phone,
        "userName": _one_line(lead.get("name")) or "Buyer",
        "templateParams": params,
        "source": SOURCE_PLACE.get(lead.get("source", ""), "Marketplace") + " lead",
    }


def read_answer(status: int, data: Any, text: str) -> Dict[str, Any]:
    """Turn AiSensy's answer into {'ok': True, 'id': ...} or raise SendError with a message that
    tells Neel what to fix. AiSensy documents only the 200; the error words below are the ones its
    API sends back for the common mistakes."""
    msg = ""
    if isinstance(data, dict):
        for k in ("message", "errorMessage", "error", "msg", "detail"):
            v = data.get(k)
            if isinstance(v, str) and v.strip():
                msg = v.strip()
                break
            if isinstance(v, dict) and isinstance(v.get("message"), str):
                msg = v["message"].strip()
                break
    if not msg:
        msg = (text or "").strip()[:200]
    if 200 <= status < 300 and not (isinstance(data, dict) and data.get("success") is False):
        mid = ""
        if isinstance(data, dict):
            mid = str(data.get("submitted_message_id") or data.get("messageId") or data.get("id") or "")
        return {"ok": True, "id": mid}
    low = msg.lower()
    if "plan" in low or "upgrade" in low or "subscription" in low:
        raise SendError("plan", "AiSensy says your plan doesn't include sending through the API. The ERP can't send "
                                "until the plan allows it, so nothing was sent.")
    if status in (401, 403) or "api key" in low or "apikey" in low or "unauthori" in low:
        raise SendError("auth", "AiSensy didn't accept the API key. Copy it again from AiSensy, Manage, API Key. "
                                "If AiSensy says your plan doesn't include the API, the key can't be used yet.")
    if "param" in low:
        raise SendError("params", "The campaign's template doesn't have 3 blanks. Build the campaign on the "
                                  "lead_enquiry_ack template.")
    if "campaign" in low:
        raise SendError("campaign", "AiSensy couldn't use that campaign. Check the campaign name matches exactly and "
                                    "that the campaign is Live.")
    if "destination" in low or "number" in low or "phone" in low:
        raise SendError("number", f"AiSensy couldn't send to that number: {msg}" if msg else "AiSensy couldn't send to that number.")
    if status >= 500:
        raise SendError("server", "AiSensy's server had a problem. The ERP will try the next lead as usual.")
    raise SendError("format", f"AiSensy said no (HTTP {status}){': ' + msg if msg else ''}.")
