"""Buyer enquiries from IndiaMART and TradeIndia, pulled into Sales > Leads.

Kept out of server.py on purpose, like meta_marketing.py: everything here is pure (no database,
no auth, no network), so it can be tested without Mongo and read in one sitting. server.py owns
the settings, the background loop, storage and the routes.

How each marketplace hands enquiries to other software (checked December 2026):

* IndiaMART "Lead Manager Pull API" (help.indiamart.com/knowledge-base/lms-crm-integration-v2).
  GET https://mapi.indiamart.com/wservce/crm/crmListing/v2/?glusr_crm_key=KEY&start_time=..&end_time=..
  - The key comes from seller.indiamart.com > Lead Manager > three dots > Import/Export Leads >
    Pull API > Generate Key (or seller.indiamart.com/leadmanager/crmapi). Paid sellers only.
  - At most one call every 5 minutes; more than 5 calls in a minute blocks the key for 15 minutes.
  - A window is at most 7 days and no older than 365 days. Times are IST, e.g. 18-Dec-202609:00:00.
  - A key that isn't used for 7 days expires, and generating a new key kills the old one.
  - Answers carry CODE: 200 with RESPONSE rows, 204 for "no leads", 401 bad/expired key,
    429 too soon, 400 bad window, 500 their side.

* TradeIndia "My Inquiry API". The seller finds User ID, Profile ID and Key under
  Dashboard > Inquiries & Contacts > My Inquiry API (CRM vendors say a paid plan is needed).
  GET https://www.tradeindia.com/utils/my_inquiry.html?userid=..&profile_id=..&key=..
      &from_date=YYYY-MM-DD&to_date=YYYY-MM-DD&limit=..&page_no=..
  - TradeIndia publishes no rate limit, but integrators report about 5 calls per 5 minutes per
    key and a 15 minute block beyond that, so each run stays well under it.
  - The answer is a JSON list of enquiries (some accounts get {"inquiries": [...]}); an error is a
    JSON object with an error / message field.

Both APIs put the secret key in the URL, so a URL must never be logged or stored. Errors that
might carry it are passed through redact() before they are kept.
"""
from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

IST = timezone(timedelta(hours=5, minutes=30))

INDIAMART_URL = "https://mapi.indiamart.com/wservce/crm/crmListing/v2/"
TRADEINDIA_URL = "https://www.tradeindia.com/utils/my_inquiry.html"

# IndiaMART's own rule is one call per 5 minutes. A little slack keeps clock drift between
# Railway and IndiaMART from tipping a call into a 429.
INDIAMART_MIN_GAP = timedelta(minutes=5, seconds=20)
INDIAMART_MAX_WINDOW = timedelta(days=7)
INDIAMART_OVERLAP = timedelta(minutes=10)
TRADEINDIA_MIN_GAP = timedelta(minutes=5)
TRADEINDIA_PAGE_SIZE = 100
TRADEINDIA_MAX_PAGES = 4           # 4 calls a run stays under 5 calls per 5 minutes
BLOCK_AFTER_LIMIT = timedelta(minutes=15)

DEFAULT_INTERVAL_MIN = 15
MIN_INTERVAL_MIN = 10
MAX_INTERVAL_MIN = 240

INDIAMART_QUERY_TYPES = {
    "W": "Direct enquiry",
    "B": "Bought lead",
    "P": "Phone call",
    "BIZ": "Catalogue view",
    "WA": "WhatsApp enquiry",
}

SOURCE_LABELS = {"indiamart": "IndiaMART", "tradeindia": "TradeIndia", "indiamart_email": "IndiaMART emails",
                 "email_enquiry": "Enquiry emails"}


class MarketplaceError(Exception):
    """kind is one of: auth, rate_limited, bad_request, server, format."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


# ----------------------------------------------------------------------------- helpers

def redact(text: Any, secrets: Iterable[str]) -> str:
    """Take every secret (and anything that looks like a key in a query string) out of text."""
    out = str(text or "")
    for s in secrets:
        s = (s or "").strip()
        if len(s) >= 4:
            out = out.replace(s, "•••")
    out = re.sub(r"(glusr_crm_key|key|userid|profile_id)=[^&\s'\"]+", r"\1=•••", out, flags=re.I)
    return out[:300]


def clean_text(value: Any) -> str:
    """Marketplace text arrives with <br>, HTML entities and escaped newlines. Make it plain."""
    if value is None:
        return ""
    s = str(value)
    s = s.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\t", " ")
    s = re.sub(r"<\s*br\s*/?\s*>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in s.split("\n")]
    out = "\n".join(ln for ln in lines if ln)
    return out.strip()


_QTY_RE = re.compile(
    r"(?:order\s+)?(?:quantity|qty)\.?\s*(?:required)?\s*[:\-=]?\s*"
    r"([0-9][0-9,.]*\s*[A-Za-z./ ]{0,20}?)\s*(?:\n|$|,|;|\||probable|approx|requirement|order value)",
    re.I,
)


def extract_quantity(*texts: Any) -> str:
    """Find "Quantity: 100 Piece" style text in an enquiry. Returns "" when there's none."""
    for t in texts:
        s = clean_text(t)
        if not s:
            continue
        m = _QTY_RE.search(s + "\n")
        if m:
            q = re.sub(r"\s+", " ", m.group(1)).strip(" .,-")
            if q:
                return q[:40]
    return ""


def _first(row: Dict[str, Any], *keys: str) -> str:
    for k in keys:
        v = row.get(k)
        if v not in (None, "", "null", "NULL"):
            return clean_text(v)
    return ""


def _to_utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def parse_ist(value: Any) -> Optional[datetime]:
    """Parse the date/time formats these sites use; naive values are IST."""
    s = clean_text(value)
    if not s:
        return None
    fmts = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%d-%m-%Y %H:%M:%S",
            "%d-%b-%Y %H:%M:%S", "%Y-%m-%d %I:%M %p", "%Y-%m-%d %I:%M:%S %p", "%d %b %Y %I:%M %p",
            "%Y-%m-%d", "%d-%m-%Y", "%d-%b-%Y")
    for f in fmts:
        try:
            dt = datetime.strptime(s, f)
            return dt.replace(tzinfo=IST)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=IST)
    except ValueError:
        return None


def mask_secret(s: str) -> str:
    s = (s or "").strip()
    if len(s) <= 6:
        return "•" * len(s)
    return f"{s[:3]}•••{s[-3:]}"


# ----------------------------------------------------------------------------- IndiaMART

def indiamart_time(dt: datetime) -> str:
    """IndiaMART wants IST like 18-Dec-202609:00:00 (no space between date and time)."""
    return dt.astimezone(IST).strftime("%d-%b-%Y%H:%M:%S")


def indiamart_window(now: datetime, synced_until: Optional[datetime]) -> Tuple[datetime, datetime]:
    """Window for the next call: from a little before where the last good call ended (so a lead
    stamped late isn't missed; duplicates are dropped by id), at most 7 days back."""
    earliest = now - INDIAMART_MAX_WINDOW + timedelta(minutes=1)
    start = (synced_until - INDIAMART_OVERLAP) if synced_until else earliest
    return max(start, earliest), now


def indiamart_params(key: str, start: datetime, end: datetime) -> Dict[str, str]:
    return {"glusr_crm_key": key, "start_time": indiamart_time(start), "end_time": indiamart_time(end)}


def indiamart_rows(data: Any) -> List[Dict[str, Any]]:
    """Rows from an IndiaMART answer, or MarketplaceError with what went wrong in plain words."""
    if not isinstance(data, dict):
        raise MarketplaceError("format", "IndiaMART sent back something the ERP couldn't read.")
    try:
        code = int(str(data.get("CODE", "")).strip() or 0)
    except ValueError:
        code = 0
    msg = clean_text(data.get("MESSAGE"))
    if code == 200:
        rows = data.get("RESPONSE") or []
        return [r for r in rows if isinstance(r, dict)]
    if code == 204:
        return []
    if code == 401:
        if "expire" in msg.lower():
            raise MarketplaceError("auth", "The IndiaMART key has expired because it wasn't used for 7 days. Generate a new key in the IndiaMART seller panel and paste it here.")
        raise MarketplaceError("auth", "IndiaMART didn't accept the key. Copy it again from the seller panel; a newly generated key replaces the old one.")
    if code == 429:
        raise MarketplaceError("rate_limited", "IndiaMART asked the ERP to wait (it allows one check every 5 minutes). The next check will go through.")
    if code == 400:
        raise MarketplaceError("bad_request", f"IndiaMART refused the request: {msg or 'bad request'}")
    if code >= 500:
        raise MarketplaceError("server", "IndiaMART's server had a problem. The ERP will try again on the next check.")
    raise MarketplaceError("format", f"IndiaMART answered with code {code or 'none'}: {msg or 'no message'}")


def normalize_indiamart(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    qid = _first(row, "UNIQUE_QUERY_ID", "QUERY_ID")
    if not qid:
        return None
    message = _first(row, "QUERY_MESSAGE", "ENQ_MESSAGE")
    product = _first(row, "QUERY_PRODUCT_NAME", "QUERY_MCAT_NAME", "SUBJECT")
    when = parse_ist(row.get("QUERY_TIME"))
    qtype = _first(row, "QUERY_TYPE").upper()
    phone = _first(row, "SENDER_MOBILE", "SENDER_PHONE")
    alt = [p for p in (_first(row, "SENDER_MOBILE_ALT"), _first(row, "SENDER_PHONE_ALT")) if p and p != phone]
    name = _first(row, "SENDER_NAME") or "IndiaMART buyer"
    return {
        "external_id": f"indiamart:{qid}",
        "legacy_external_id": qid,
        "source": "indiamart",
        "name": name,
        "company": _first(row, "SENDER_COMPANY"),
        "phone": phone,
        "alt_phones": alt,
        "email": _first(row, "SENDER_EMAIL") or _first(row, "SENDER_EMAIL_ALT"),
        "city": _first(row, "SENDER_CITY"),
        "state": _first(row, "SENDER_STATE"),
        "country": _first(row, "SENDER_COUNTRY_ISO"),
        "product": product,
        "quantity": extract_quantity(message),
        "message": message,
        "enquiry_type": INDIAMART_QUERY_TYPES.get(qtype, qtype),
        "enquiry_at": _to_utc_iso(when) if when else "",
    }


# ----------------------------------------------------------------------------- TradeIndia

def tradeindia_dates(today_ist: date, synced_until: Optional[datetime]) -> Tuple[str, str]:
    """from_date / to_date. First run looks back 7 days; after that from the day before the last
    good check (TradeIndia works in whole days), never more than 30 days."""
    if synced_until:
        start = synced_until.astimezone(IST).date() - timedelta(days=1)
    else:
        start = today_ist - timedelta(days=7)
    start = max(start, today_ist - timedelta(days=30))
    return start.isoformat(), today_ist.isoformat()


def tradeindia_params(userid: str, profile_id: str, key: str, from_date: str, to_date: str,
                      page: int) -> Dict[str, str]:
    return {"userid": userid, "profile_id": profile_id, "key": key, "from_date": from_date,
            "to_date": to_date, "limit": str(TRADEINDIA_PAGE_SIZE), "page_no": str(page)}


def tradeindia_rows(data: Any) -> List[Dict[str, Any]]:
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if isinstance(data, dict):
        for k in ("inquiries", "data", "RESPONSE", "result"):
            if isinstance(data.get(k), list):
                return [r for r in data[k] if isinstance(r, dict)]
        msg = clean_text(data.get("error") or data.get("message") or data.get("MESSAGE") or data.get("msg") or "")
        low = msg.lower()
        if not msg or "no inquir" in low or "no record" in low or "not found" in low and "user" not in low:
            return []
        if any(w in low for w in ("invalid", "unauthor", "key", "not allowed", "user")):
            raise MarketplaceError("auth", f"TradeIndia didn't accept the User ID, Profile ID or Key: {msg}")
        if "limit" in low or "too many" in low:
            raise MarketplaceError("rate_limited", "TradeIndia asked the ERP to slow down. The next check will go through.")
        raise MarketplaceError("format", f"TradeIndia said: {msg}")
    if data in (None, ""):
        return []
    raise MarketplaceError("format", "TradeIndia sent back something the ERP couldn't read.")


def _tradeindia_when(row: Dict[str, Any]) -> Optional[datetime]:
    d = _first(row, "generated_date", "inquiry_date", "date")
    t = _first(row, "generated_time", "inquiry_time", "time")
    if d and t:
        dt = parse_ist(f"{d} {t}")
        if dt:
            return dt
    return parse_ist(d) if d else None


def normalize_tradeindia(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    rid = _first(row, "rfi_id", "inquiry_id", "id")
    if not rid:
        return None
    message = _first(row, "message", "query_message")
    subject = _first(row, "subject")
    qty = _first(row, "quantity", "qty")
    unit = _first(row, "quantity_unit", "unit")
    if qty and unit and unit.lower() not in qty.lower():
        qty = f"{qty} {unit}"
    when = _tradeindia_when(row)
    phone = _first(row, "sender_mobile", "mobile", "sender_phone")
    others = [p.strip() for p in re.split(r"[,/;]", _first(row, "sender_other_mobiles")) if p.strip() and p.strip() != phone]
    return {
        "external_id": f"tradeindia:{rid}",
        "legacy_external_id": "",
        "source": "tradeindia",
        "name": _first(row, "sender_name", "sender") or "TradeIndia buyer",
        "company": _first(row, "sender_co", "sender_company"),
        "phone": phone,
        "alt_phones": others,
        "email": _first(row, "sender_email", "email"),
        "city": _first(row, "sender_city", "city"),
        "state": _first(row, "sender_state", "state"),
        "country": _first(row, "sender_country", "country"),
        "product": _first(row, "product_name") or subject,
        "quantity": qty or extract_quantity(message, subject),
        "message": message or subject,
        "enquiry_type": _first(row, "inquiry_type", "source"),
        "enquiry_at": _to_utc_iso(when) if when else "",
    }


# ----------------------------------------------------------------------------- lead document

def lead_doc(n: Dict[str, Any], new_id: str, now_iso: str) -> Dict[str, Any]:
    """The db.leads document for a normalized enquiry. created_at is when the buyer asked, so the
    Leads list (sorted by created_at) shows enquiries in the order they came in."""
    loc = ", ".join(x for x in (n.get("city"), n.get("state")) if x)
    requirement = n.get("product") or ""
    if n.get("quantity"):
        requirement = f"{requirement} ({n['quantity']})" if requirement else n["quantity"]
    notes = n.get("message") or ""
    if n.get("alt_phones"):
        notes = (notes + "\n" if notes else "") + "Other numbers: " + ", ".join(n["alt_phones"])
    return {
        "id": new_id,
        "external_id": n["external_id"],
        "name": n.get("name") or "Buyer",
        "company": n.get("company") or "",
        "phone": n.get("phone") or "",
        "email": n.get("email") or "",
        "source": n["source"],
        "requirement": requirement[:500],
        "status": "new",
        "notes": notes[:2000],
        "product": n.get("product") or "",
        "quantity": n.get("quantity") or "",
        "city": n.get("city") or "",
        "state": n.get("state") or "",
        "country": n.get("country") or "",
        "location": loc,
        "enquiry_type": n.get("enquiry_type") or "",
        "enquiry_at": n.get("enquiry_at") or "",
        "imported_at": now_iso,
        "created_at": n.get("enquiry_at") or now_iso,
    }


def clamp_interval(minutes: Any) -> int:
    try:
        m = int(minutes)
    except (TypeError, ValueError):
        return DEFAULT_INTERVAL_MIN
    return max(MIN_INTERVAL_MIN, min(MAX_INTERVAL_MIN, m))
