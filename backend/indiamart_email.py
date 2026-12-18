"""Read IndiaMART enquiry emails into leads.

For sellers whose IndiaMART plan has no Lead Manager API, every buyer enquiry still arrives by email.
This module turns those emails into the same normalized lead dict that marketplace_leads.py makes
from the API, so the rest of the ERP treats them alike. No database or network here.

Handled emails (all from an @indiamart.com address):
  - "Enquiry for <product> from <buyer>"   (buyershelpdesk@ / buyershelp+enq@): a direct enquiry
  - "Buyer Details for <product>"          (buyleads@): a buy lead the seller bought
Everything else from IndiaMART (tenders, logins, catalog updates, marketing) is skipped.
"""

from __future__ import annotations

import email as emaillib
import html
import re
from datetime import datetime, timezone
from email.header import decode_header
from email.message import Message
from email.utils import parseaddr, parsedate_to_datetime
from typing import Any, Dict, List, Optional, Tuple

import marketplace_leads as ml

SEARCH_FROM = "indiamart.com"

_SUBJ_ENQUIRY = re.compile(r"^\s*(?:Business\s+)?Enquiry\s+for\s+(?P<product>.+?)\s+from\s+(?P<buyer>.+?)\s*$", re.I)
_SUBJ_BUYLEAD = re.compile(r"^\s*Buyer\s+Details\s+for\s+(?P<product>.+?)\s*$", re.I)
_PHONE = re.compile(r"\+\d{1,3}[-\s]?\d[\d\s-]{6,14}\d")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_KV = re.compile(r"^(?P<k>[A-Za-z][A-Za-z /&()-]{1,40}?)\s*:\s*(?P<v>\S.*)$")
_PIN_CITY = re.compile(r"([A-Za-z][A-Za-z .]+?)\s*-\s*\d{6}\b")

# Lines that are IndiaMART's own furniture, not the buyer's words.
_NOISE = re.compile(
    r"^(download app|android|ios|call|chat|reply to this message|regards,?|need help\??|contact us|"
    r"phone\s*✓?.*|email\s*✓?|member since.*|requirements? till (now|date).*|"
    r"if you'?d like to unsubscribe.*|indiamart recommends.*|buy lead through indiamart|"
    r"buyer'?s contact details:?|buylead details:?|below are .*details\s*:?|"
    r"additional details about me:?|interested products.*|products of interest.*|"
    r"products enquired by the buyer\s*:?|hi .*,?|dear .*,?|e-?mail:?.*|click to call.*|mobile:.*)$",
    re.I,
)

# Keys from the requirement table worth keeping in the lead's notes, in this order.
_KEEP_KEYS = ("Quantity", "Material", "Machine Axis", "Service Process", "Usage/Application",
              "Buyer Filled Details", "Probable Order Value", "Probable Requirement Type")


def decode_str(value: Optional[str]) -> str:
    if not value:
        return ""
    out = []
    for part, enc in decode_header(value):
        if isinstance(part, bytes):
            out.append(part.decode(enc or "utf-8", errors="replace"))
        else:
            out.append(part)
    return "".join(out).strip()


def html_to_lines(body: str) -> List[str]:
    """HTML (or plain text) to trimmed, non-empty lines, keeping table cells apart."""
    t = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", body)
    t = re.sub(r"(?i)</t[dh]\s*>", " \t ", t)
    t = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d|table)\s*>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t).replace("\xa0", " ")
    lines = []
    for raw in t.splitlines():
        cells = [re.sub(r"\s+", " ", c).strip() for c in raw.split("\t")]
        cells = [c for c in cells if c]
        if not cells:
            continue
        # "Quantity | : | 30 piece" -> "Quantity : 30 piece"
        line = " ".join(cells)
        line = re.sub(r"\s+:\s+", " : ", line).strip()
        if line:
            lines.append(line)
    return lines


def _message_body(msg: Message) -> str:
    html_part, text_part = "", ""
    for part in (msg.walk() if msg.is_multipart() else [msg]):
        if part.get_content_maintype() == "multipart" or part.get_filename():
            continue
        ctype = part.get_content_type()
        try:
            payload = part.get_payload(decode=True) or b""
            text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        except Exception:
            continue
        if ctype == "text/html" and not html_part:
            html_part = text
        elif ctype == "text/plain" and not text_part:
            text_part = text
    # IndiaMART's plain part is often just "Dear User", so prefer the HTML.
    return html_part or text_part


def _kv(lines: List[str]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for ln in lines:
        m = _KV.match(ln)
        if m:
            k = m.group("k").strip()
            if k.lower() in ("e-mail", "email", "mobile", "click to call", "visit", "call us"):
                continue
            out.setdefault(k, m.group("v").strip())
    return out


def _phones(lines: List[str]) -> List[str]:
    seen: List[str] = []
    for ln in lines:
        for p in _PHONE.findall(ln):
            p = re.sub(r"\s+", "", p)
            if p not in seen:
                seen.append(p)
    return seen


def _buyer_email(lines: List[str]) -> str:
    for ln in lines:
        for e in _EMAIL.findall(ln):
            if not e.lower().endswith("indiamart.com"):
                return e
    return ""


def _city_from(line: str) -> Tuple[str, str]:
    """('Rajkot', 'Gujarat') from '..., Rajkot - 360003, Gujarat, India' or 'Gandhinagar, Gujarat, India'."""
    m = _PIN_CITY.search(line)
    if m:
        city = m.group(1).split(",")[-1].strip()
        after = line[m.end():].split(",")
        state = after[1].strip() if len(after) > 1 else ""
        return city, state
    parts = [p.strip() for p in line.split(",") if p.strip()]
    if parts and parts[-1].lower() == "india":
        parts = parts[:-1]
    if len(parts) >= 2:
        return parts[-2], parts[-1]
    return (parts[0], "") if parts else ("", "")


def _after(lines: List[str], marker: re.Pattern) -> List[str]:
    for i, ln in enumerate(lines):
        if marker.search(ln):
            return lines[i + 1:]
    return []


def _clean_buyer_name(name: str) -> str:
    name = re.sub(r"\s+via\s+IndiaMART\s*$", "", name or "", flags=re.I).strip(" ,")
    return "" if name.lower() in ("indiamart", "indiamart buyer", "") else name


def parse_indiamart_email(raw: bytes, mailbox: str = "") -> Optional[Dict[str, Any]]:
    """A normalized lead dict (same keys as marketplace_leads.normalize_*), or None if the email isn't
    an IndiaMART enquiry or buy lead."""
    msg = emaillib.message_from_bytes(raw)
    from_name, from_addr = parseaddr(decode_str(msg.get("From", "")))
    if not from_addr.lower().endswith("@indiamart.com"):
        return None
    subject = decode_str(msg.get("Subject", ""))
    m_enq = _SUBJ_ENQUIRY.match(subject)
    m_bl = _SUBJ_BUYLEAD.match(subject)
    if not (m_enq or m_bl):
        return None
    lines = html_to_lines(_message_body(msg))
    kv = _kv(lines)
    phones = _phones(lines)
    email_addr = _buyer_email(lines)
    product = (m_enq or m_bl).group("product").strip()
    name = company = city = state = ""

    if m_bl:
        # Buyer's Contact Details: <name> / <company , City, ST> / +91-... / E-mail: ...
        block = [ln for ln in _after(lines, re.compile(r"buyer'?s contact details", re.I))
                 if not _NOISE.match(ln) and not _PHONE.search(ln)]
        if block:
            name = block[0]
        if len(block) > 1 and "," in block[1]:
            parts = [p.strip() for p in block[1].split(",") if p.strip()]
            if len(parts) >= 2:
                company, city = parts[0], parts[1]
                state = parts[2] if len(parts) > 2 else ""
            else:
                company = parts[0] if parts else ""
        enquiry_type = "Buy lead (bought)"
    else:
        name = _clean_buyer_name(from_name) or _clean_buyer_name(m_enq.group("buyer"))
        # Signature after "Regards": <name> / [company] / [phone line] / <address or City, State, India>
        sig = [ln for ln in _after(lines, re.compile(r"^regards,?$", re.I)) if ln]
        stop = re.compile(r"additional details|need help|unsubscribe|interested products", re.I)
        body = []
        for ln in sig:
            if stop.search(ln):
                break
            body.append(ln)
        if body and not name:
            name = body[0]
        rest = [ln for ln in body[1:] if not _PHONE.search(ln) and not _NOISE.match(ln) and "@" not in ln]
        place = next((ln for ln in rest if _PIN_CITY.search(ln) or ln.lower().endswith("india")), "")
        if place:
            city, state = _city_from(place)
        comp = [ln for ln in rest if ln != place]
        if comp:
            company = comp[0]
        enquiry_type = "Direct enquiry (email)"

    quantity = kv.get("Quantity", "") or ml.extract_quantity(" ".join(lines))
    notes = [f"{k}: {kv[k]}" for k in _KEEP_KEYS if k in kv and k != "Quantity"]

    when = None
    try:
        d = parsedate_to_datetime(msg.get("Date", ""))
        when = d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        when = None
    mid = (msg.get("Message-ID") or "").strip().strip("<>")
    if not mid:
        mid = f"{mailbox}:{subject}:{msg.get('Date', '')}"
    return {
        "external_id": f"indiamart-email:{mid}"[:300],
        "legacy_external_id": "",
        "source": "indiamart",
        "name": name or "IndiaMART buyer",
        "company": company,
        "phone": phones[0] if phones else "",
        "alt_phones": phones[1:3],
        "email": email_addr,
        "city": city,
        "state": state,
        "country": "India",
        "product": product,
        "quantity": quantity,
        "message": "\n".join(notes),
        "enquiry_type": enquiry_type,
        "enquiry_at": when.astimezone(timezone.utc).isoformat() if when else "",
    }


def imap_since(d: datetime) -> str:
    """IMAP SINCE wants 18-Dec-2026."""
    return d.strftime("%d-%b-%Y")
