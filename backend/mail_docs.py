"""Read customer purchase orders and payment receipts out of a mailbox.

Two kinds of mail matter here, both as they actually reach Denplex's Gmail (Dec 2026):

Customer purchase orders
  - SAP-style PDFs mailed by the customer's purchase team or by their SAP system, for example
    "po---4000015853" with 4000015853.pdf, or "Purchase order no 4500220247" with
    "Purchase Order.pdf". The PDF is read for the PO number and date, the buyer's GSTIN, the
    lines (code, description, HSN, qty, unit, rate, GST) and the PO's own total.
  - A PO mail with no readable PDF (a PO pasted into the mail as a picture) is still reported,
    with nothing filled in, so it can be handled by hand.

Payments received
  - Bank credit alerts: "Your IndusInd Account XXXXXXXX8999 has been credited for INR 21240
    towards N/HSBCN35219104482/HSBC0380002/ASTRAL LIMITED", and HDFC's "Rs.15000.00 has been
    successfully credited to your HDFC Bank account ending in 0104 ... Sender: ..." Debits,
    "credited to the beneficiary" (money WE sent) and transfers between own accounts are skipped.
  - Payment advices a customer's bank sends: HSBC's "Payment Advice - Advice Ref:[...]" with a
    PDF naming the remitter (masked, "AS***L LIM***D"), the amount, the value date and the
    invoices paid ("Inv-2627/168"). Advices where Denplex is the remitter (IndusInd's "Indus
    Direct - Payment Advice" for our own supplier payments) are skipped.

No database or network here: everything takes bytes or text and returns plain dicts, so the rules
can be tested on their own. server.py does the storing, the matching to customers and invoices,
and the IMAP reading (read-only; nothing is marked as read).
"""

from __future__ import annotations

import email as emaillib
import hashlib
import html
import io
import re
from datetime import datetime, timezone
from email.header import decode_header
from email.message import Message
from email.utils import parseaddr, parsedate_to_datetime
from typing import Any, Dict, List, Optional, Tuple

MAX_PDF_BYTES = 6 * 1024 * 1024

_GSTIN = re.compile(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z])\b")
_NUM = r"\d[\d,]*(?:\.\d+)?"
_DATE_DMY = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b")
_DATE_DMONY = re.compile(r"\b(\d{1,2})[\s-]([A-Za-z]{3,9})[\s,-]+(\d{4})\b")
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

# A PO subject: "po---4000015853", "PO#4000014602", "Purchase order no 4500220247", "Po copy",
# "Find Po", "P.O. 123". Replies ("Re:", "RE:", "Fwd:") count too: a revised PO comes back that way.
_SUBJ_PO = re.compile(r"(?:\bp\.?\s?o\b|purchase\s*order)", re.I)
_PDF_NAME_PO = re.compile(r"(?:\bp\.?\s?o\b|purchase|order|\d{6,})", re.I)

BANK_DOMAINS = (
    "indusind.com", "hdfcbank.bank.in", "hdfcbank.net", "hdfcbank.com", "icicibank.com",
    "sbi.co.in", "axisbank.com", "kotak.com", "kotak.bank.in", "idfcfirstbank.com",
    "idfcfirst.bank.in", "yesbank.in", "bankofbaroda.com", "bankofbaroda.co.in", "pnb.co.in",
    "unionbankofindia.co.in", "canarabank.com", "aubank.in", "federalbank.co.in",
)
# Payment-advice mail from banks and treasury systems (HSBC, Citi, Deutsche, J.P. Morgan, SAP).
_SUBJ_ADVICE = re.compile(r"payment\s+advice|remittance\s+advice|payment\s+intimation|payment\s+notification|"
                          r"advice\s+of\s+payment|payment\s+details|remittance\s+details", re.I)


# --------------------------------------------------------------------------- mail plumbing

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


def html_to_text(body: str) -> str:
    t = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", body or "")
    t = re.sub(r"(?i)</t[dh]\s*>", " | ", t)
    t = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d|table)\s*>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t).replace("\xa0", " ")
    return "\n".join(re.sub(r"[ \t]+", " ", ln).strip() for ln in t.splitlines() if ln.strip())


def _body_text(msg: Message) -> str:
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
        if ctype == "text/plain" and not text_part:
            text_part = text
        elif ctype == "text/html" and not html_part:
            html_part = text
    # Bank alerts send a thin plain part and the details in the HTML, so read both.
    out = text_part.strip()
    if html_part:
        h = html_to_text(html_part)
        if len(h) > len(out):
            out = h
    return out.replace("\ufeff", "").replace("ï»¿", "")


def _pdf_parts(msg: Message) -> List[Tuple[str, bytes]]:
    out = []
    for part in msg.walk():
        fn = decode_str(part.get_filename() or "")
        ctype = part.get_content_type()
        if not fn and ctype != "application/pdf":
            continue
        if not (fn.lower().endswith(".pdf") or ctype == "application/pdf"):
            continue
        try:
            data = part.get_payload(decode=True) or b""
        except Exception:
            continue
        if data[:5] == b"%PDF-" and len(data) <= MAX_PDF_BYTES:
            out.append((fn or "attachment.pdf", data))
    return out


def pdf_text(data: bytes, max_pages: int = 4) -> str:
    """Text of a PDF's first pages, '' if it can't be read (scanned, encrypted, broken)."""
    try:
        import pdfplumber  # already in requirements for the quotation import
    except Exception:
        return ""
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return "\n".join((pg.extract_text() or "") for pg in pdf.pages[:max_pages])
    except Exception:
        return ""


def message_meta(msg: Message) -> Dict[str, Any]:
    from_name, from_addr = parseaddr(decode_str(msg.get("From", "")))
    received = ""
    try:
        d = parsedate_to_datetime(msg.get("Date", ""))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        received = d.astimezone(timezone.utc).isoformat()
    except Exception:
        pass
    mid = (msg.get("Message-ID") or "").strip().strip("<>")
    subject = decode_str(msg.get("Subject", ""))
    if not mid:  # rare, but dedupe still needs something stable
        mid = hashlib.sha1(f"{from_addr}|{subject}|{msg.get('Date', '')}".encode()).hexdigest()
    return {"message_id": mid, "from_email": from_addr.lower(), "from_name": from_name,
            "subject": subject, "received_at": received}


# --------------------------------------------------------------------------- small helpers

def to_float(s: Any) -> Optional[float]:
    if s is None:
        return None
    s = str(s).replace(",", "").replace("INR", "").replace("Rs.", "").replace("Rs", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def to_iso_date(s: str) -> str:
    """'18.12.2026', '18-12-26', '18 Dec 2026', '2026-12-18' -> '2026-12-18'; '' if none."""
    if not s:
        return ""
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", s)
    if m:
        return m.group(0)
    m = _DATE_DMY.search(s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}"
    m = _DATE_DMONY.search(s)
    if m:
        mo = _MONTHS.get(m.group(2)[:3].lower())
        if mo:
            return f"{int(m.group(3)):04d}-{mo:02d}-{int(m.group(1)):02d}"
    return ""


def gstins(text: str) -> List[str]:
    seen: List[str] = []
    for g in _GSTIN.findall((text or "").upper()):
        if g not in seen:
            seen.append(g)
    return seen


def domain_of(addr: str) -> str:
    return (addr or "").rsplit("@", 1)[-1].lower()


def is_bank_sender(addr: str) -> bool:
    d = domain_of(addr)
    return any(d == b or d.endswith("." + b) for b in BANK_DOMAINS)


def name_key(n: str) -> str:
    """Upper-case letters and digits only, with company suffixes and bracketed branch names
    dropped. Banks truncate names ("ASTRAL LIMITE", "ERHARDTLEIMERINDIAP"), so compare keys by
    prefix, not equality."""
    n = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", (n or "").upper())
    n = re.sub(r"\b(PVT|PRIVATE|LTD|LIMITED|LIMITE|LLP|INC|CO|COMPANY|AND|THE|M/S|MS)\b", " ", n)
    return re.sub(r"[^A-Z0-9]", "", n)


def names_match(a: str, b: str) -> bool:
    ka, kb = name_key(a), name_key(b)
    if len(ka) < 4 or len(kb) < 4:
        return False
    return ka.startswith(kb) or kb.startswith(ka)


def masked_name_matches(masked: str, name: str) -> bool:
    """HSBC masks names in its advices: 'AS***L LIM***D' for 'ASTRAL LIMITED'. True when the
    visible letters line up with the name."""
    masked = re.sub(r"\s+", " ", (masked or "").upper()).strip()
    name = re.sub(r"\s+", " ", (name or "").upper()).strip()
    if not masked or not name or "*" not in masked:
        return bool(masked) and names_match(masked, name)
    name = re.sub(r"\([^)]*\)", "", name).strip()
    pat = "^" + "".join(".+?" if ch == "*" else re.escape(ch) for ch in re.sub(r"\*+", "*", masked)) + "$"
    try:
        if re.match(pat, name) is not None:
            return True
    except re.error:
        return False
    # The bank may have cut the name short ("ASTRAL LIMITE"): then every word the name still has
    # must start with that masked word's visible letters.
    mw, nw = masked.split(" "), name.split(" ")
    if len(nw) > len(mw) or not nw:
        return False
    for m_word, n_word in zip(mw, nw):
        vis = m_word.split("*")[0]
        if not vis or not n_word.startswith(vis):
            return False
    return len(re.sub(r"[^A-Z]", "", name)) >= 6


def invoice_key(ref: str) -> Tuple[int, ...]:
    """Numbers in an invoice reference, leading zeros dropped: 'Inv-2627/168' and '2627/0168'
    both give (2627, 168), 'INV-26-0042' gives (26, 42)."""
    return tuple(int(x) for x in re.findall(r"\d+", ref or ""))


def invoice_refs_in(text: str) -> List[str]:
    """Invoice numbers a customer quotes in a payment advice: 'Inv-2627/168, Inv-2627/171'."""
    out: List[str] = []
    for m in re.finditer(r"\b(?:inv(?:oice)?\.?\s*(?:no\.?|#)?\s*[-:]?\s*)([A-Z0-9][A-Z0-9/\-]{0,20}\d)", text or "", re.I):
        ref = m.group(1).strip("-/ ")
        if ref and ref not in out and re.search(r"\d", ref):
            out.append(ref)
    return out


# --------------------------------------------------------------------------- purchase orders

_UNITS = {"KG": "Kg", "KGS": "Kg", "M": "Mtr", "MTR": "Mtr", "MTRS": "Mtr", "EA": "Nos", "NO": "Nos",
          "NOS": "Nos", "PC": "Nos", "PCS": "Nos", "SET": "Set", "SETS": "Set", "L": "Ltr", "LTR": "Ltr",
          "MM": "mm", "SQM": "Sq.m", "SQFT": "Sq.ft", "FT": "Ft", "PAC": "Pack", "BOX": "Box"}


def _unit(u: str) -> str:
    return _UNITS.get((u or "").upper().strip("."), (u or "Nos").title())


def _po_number(text: str) -> str:
    pats = (
        r"P\.?\s?O\.?\s*(?:No|Number|#)\.?\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-]{3,30})",
        r"Purchase\s+Order\s+(?:No|Number)\.?\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-]{3,30})",
        r"Order\s+(?:No|Number)\.?\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-]{3,30})",
    )
    for p in pats:
        m = re.search(p, text, re.I)
        if m and re.search(r"\d", m.group(1)):
            return m.group(1).strip("-/")
    return ""


def _po_date(text: str) -> str:
    for p in (r"P\.?\s?O\.?\s*Date\s*[:\-]?\s*([0-9A-Za-z./\- ]{6,12})",
              r"Order\s+Date\s*[:\-]?\s*([0-9A-Za-z./\- ]{6,12})",
              r"P\.?\s?O\.?\s*No\.?\s*[:\-]?\s*\S+\s+Date\s*[:\-]?\s*([0-9A-Za-z./\- ]{6,12})",
              r"\bDate\s*[:\-]\s*([0-9A-Za-z./\- ]{6,12})"):
        m = re.search(p, text, re.I)
        if m:
            d = to_iso_date(m.group(1))
            if d:
                return d
    return ""


def _po_total(text: str) -> Optional[float]:
    for p in (r"GRAND\s+TOTAL\s*[:\-]*\s*(" + _NUM + ")",
              r"Total\s+PO\s+Value\s*[:\-]?\s*(" + _NUM + ")",
              r"(?:Net|Total)\s+(?:Order\s+)?Amount\s*[:\-]?\s*(?:INR|Rs\.?)?\s*(" + _NUM + ")",
              r"(?<!Sub )(?<!Sub)(?<!Item )\bTotal\s*:\s*(" + _NUM + ")"):
        m = re.search(p, text, re.I | re.M)
        if m:
            v = to_float(m.group(1))
            if v:
                return v
    return None


def _po_subtotal(text: str) -> Optional[float]:
    for p in (r"Total\s+(?:Basic|Taxable)\s+PO\s+Value\s*(" + _NUM + ")",
              r"Sub\s*Total\s*:?\s*(" + _NUM + ")",
              r"Taxable\s+(?:Value|Amount)\s*:?\s*(" + _NUM + ")"):
        m = re.search(p, text, re.I)
        if m:
            v = to_float(m.group(1))
            if v:
                return v
    return None


def _tax_rate(text: str) -> Optional[float]:
    """Total GST rate the PO charges: 9% SGST + 9% CGST -> 18, IGST 18% -> 18."""
    m = re.search(r"IGST\s*[:@]?\s*(\d{1,2}(?:\.\d+)?)\s*%", text, re.I) or \
        re.search(r"(\d{1,2}(?:\.\d+)?)\s*%\s*IGST", text, re.I)
    if m:
        return float(m.group(1))
    m = re.search(r"(?:CGST|SGST)\s*[:@]?\s*(\d{1,2}(?:\.\d+)?)\s*%", text, re.I) or \
        re.search(r"(\d{1,2}(?:\.\d+)?)\s*%\s*(?:CGST|SGST)", text, re.I)
    if m:
        return float(m.group(1)) * 2
    return None


def _charge(text: str, label: str) -> float:
    m = re.search(label + r"\s*[:\-]?\s*(" + _NUM + r")\s*$", text, re.I | re.M)
    return to_float(m.group(1)) or 0.0 if m else 0.0


# Astral-style SAP lines:
#   "40 3000026509 7222 967.440 KG 26.11.2026 66 63,851.040 0 63,851.04 9.000 % SGST 11,493.19"
#   "ANGLE MS 50X50X5MM THK 9.000 % CGST"
_LINE_SAP_A = re.compile(
    r"^(?P<item>\d{1,5})\s+(?P<code>[A-Z0-9][A-Z0-9-]{3,20})\s+(?P<hsn>\d{4,8})\s+(?P<qty>" + _NUM + r")\s+"
    r"(?P<unit>[A-Za-z]{1,5})\s+(?P<deliv>\d{2}\.\d{2}\.\d{4})\s+(?P<rate>" + _NUM + r")\s+(?P<gross>" + _NUM + r")\s+"
    r"(?P<disc>" + _NUM + r")\s+(?P<taxable>" + _NUM + r")\s+(?P<tax>\d{1,2}(?:\.\d+)?)\s*%\s*(?P<kind>SGST|CGST|IGST)",
    re.I)
# Bectochem-style SAP lines:
#   "1 BRMG0600XXX99772X1 201.01434.07.01 10.12.2026 EA 1 55,000.00 55,000.00"
#   "Description : B-RMG0600-99772X1-CHOPPER ASSY HSN Code: 84798200 Item Total: 55,000.00"
_LINE_SAP_B = re.compile(
    r"^(?P<item>\d{1,4})\s+(?P<code>[A-Z0-9][A-Z0-9-]{3,30})\s+(?:(?P<project>[\d.]{6,20})\s+)?"
    r"(?P<deliv>\d{2}\.\d{2}\.\d{4})\s+(?P<unit>[A-Za-z]{1,5})\s+(?P<qty>" + _NUM + r")\s+"
    r"(?P<rate>" + _NUM + r")\s+(?P<amount>" + _NUM + r")\s*$", re.I)
_DESC_B = re.compile(r"^Description\s*:\s*(?P<desc>.+?)(?:\s+HSN\s*Code\s*:\s*(?P<hsn>\d{4,8}))?(?:\s+Item\s+Total.*)?$", re.I)
_TRAIL_TAX = re.compile(r"\s+\d{1,2}(?:\.\d+)?\s*%\s*(?:SGST|CGST|IGST)\s*$", re.I)


def po_lines(text: str) -> List[Dict[str, Any]]:
    lines = [ln.strip() for ln in (text or "").splitlines()]
    out: List[Dict[str, Any]] = []
    po_rate = _tax_rate(text)
    for i, ln in enumerate(lines):
        m = _LINE_SAP_A.match(ln)
        if m:
            desc = _TRAIL_TAX.sub("", lines[i + 1]).strip() if i + 1 < len(lines) else ""
            if not desc or _LINE_SAP_A.match(desc):
                desc = m.group("code")
            tax = float(m.group("tax"))
            rate = to_float(m.group("rate")) or 0.0
            qty = to_float(m.group("qty")) or 0.0
            taxable = to_float(m.group("taxable")) or 0.0
            gross = to_float(m.group("gross")) or qty * rate
            out.append({
                "description": desc, "item_code": m.group("code"), "hsn": m.group("hsn"),
                "qty": qty, "unit": _unit(m.group("unit")), "rate": rate,
                "discount_amount": round(max(gross - taxable, 0), 2), "discount_pct": 0.0,
                "gst_rate": tax if m.group("kind").upper() == "IGST" else tax * 2,
                "delivery_date": to_iso_date(m.group("deliv")),
            })
            continue
        m = _LINE_SAP_B.match(ln)
        if m:
            desc, hsn = m.group("code"), ""
            for j in range(i + 1, min(i + 5, len(lines))):
                d = _DESC_B.match(lines[j])
                if d:
                    desc, hsn = d.group("desc").strip(), d.group("hsn") or ""
                    break
                if _LINE_SAP_B.match(lines[j]):
                    break
            out.append({
                "description": desc, "item_code": m.group("code"), "hsn": hsn,
                "qty": to_float(m.group("qty")) or 0.0, "unit": _unit(m.group("unit")),
                "rate": to_float(m.group("rate")) or 0.0, "discount_amount": 0.0, "discount_pct": 0.0,
                "gst_rate": po_rate if po_rate is not None else 18.0,
                "delivery_date": to_iso_date(m.group("deliv")),
            })
    return out


def _buyer_name(text: str, own_names: List[str]) -> str:
    own = [name_key(n) for n in own_names if n]
    for ln in (text or "").splitlines()[:25]:
        s = ln.strip()
        m = re.search(r"\b([A-Z][A-Z0-9&.,' -]{2,60}?\b(?:LIMITED|LTD\.?|PVT\.?\s*LTD\.?|PRIVATE LIMITED|LLP|INDUSTRIES|ENTERPRISES?|CORPORATION))\b", s.upper())
        if m:
            cand = m.group(1).strip(" ,.")
            if not any(k and name_key(cand).startswith(k[:8]) for k in own):
                return cand.title() if cand.isupper() else cand
    return ""


def parse_po_text(text: str, own_gstin: str = "", own_names: Optional[List[str]] = None) -> Dict[str, Any]:
    """Everything the ERP needs for a draft sale order, read from a PO's text."""
    own_gstin = (own_gstin or "").upper().strip()
    own_names = own_names or ["Denplex Engineering"]
    gs = gstins(text)
    buyer_gstins = [g for g in gs if g != own_gstin]
    lines = po_lines(text)
    freight = _charge(text, r"Freight") or _charge(text, r"Freight\s+Charges")
    pf = _charge(text, r"Packing\s*(?:&|and)\s*Forwarding")
    ship_to = ""
    m = re.search(r"Ship\s*To\s*/?\s*(?:Bill\s*To)?\s*:\s*([A-Z0-9 ,.&-]{3,40}?)(?:\s+P\.?O\.?\s|$)", text, re.I | re.M)
    if m:
        ship_to = m.group(1).strip(" ,")
    terms = ""
    m = re.search(r"PAYMENT\s+TERMS\s*:\s*(.+)", text, re.I) or \
        re.search(r"\n(\d{1,3}\s+Days\s+From\s+The\s+Date[^\n]{0,80})", text, re.I)
    if m:
        terms = m.group(1).strip()
    return {
        "po_number": _po_number(text),
        "po_date": _po_date(text),
        "buyer_gstin": buyer_gstins[0] if buyer_gstins else "",
        "buyer_gstins": buyer_gstins,
        "mentions_own_gstin": bool(own_gstin and own_gstin in gs),
        "buyer_name": _buyer_name(text, own_names),
        "ship_to": ship_to,
        "lines": lines,
        "subtotal": _po_subtotal(text),
        "total": _po_total(text),
        "gst_rate": _tax_rate(text),
        "freight": freight,
        "packing_forwarding": pf,
        "payment_terms": terms[:160],
        "is_revision": bool(re.search(r"Rev(?:ision)?\.?\s*No\.?\s*:\s*[1-9]", text, re.I)),
    }


def looks_like_customer_po(text: str, own_gstin: str = "", own_names: Optional[List[str]] = None) -> bool:
    """A PO addressed TO us: says purchase order and names us as the vendor/supplier. Our own POs
    to suppliers name us too, so a PO where we are the buyer (our name first, 'Supplier:' someone
    else) is not one."""
    t = text or ""
    if not re.search(r"purchase\s+order|\bP\.?\s?O\.?\s*(?:No|Number)", t, re.I):
        return False
    names = own_names or ["Denplex"]
    mentions_us = bool(own_gstin and own_gstin.upper() in t.upper()) or any(
        n and n.split()[0].lower() in t.lower() for n in names)
    if not mentions_us:
        return False
    # Our own PO to a supplier opens with our letterhead; a customer's PO opens with theirs.
    first = (names[0].split()[0].lower() if names and names[0] else "denplex")
    head = "\n".join(ln for ln in t.splitlines()[:3]).lower()
    if first in head and not re.search(r"vendor|supplier|\bto\s*:", head):
        return False
    return True


# --------------------------------------------------------------------------- payments

# IndusInd: "...has been credited for INR 21240 towards N/HSBCN35219104482/HSBC0380002/ASTRAL LIMITED."
_IND_CREDIT = re.compile(
    r"Account\s+(?:No\.?\s*)?\*?(?P<acct>[X\d*]{4,})\*?\s+has\s+been\s+credited\s+for\s+INR\s*\*?(?P<amt>" + _NUM + r")\*?"
    r"\s+towards\s+\*?(?P<narr>[^\n*]+?)\*?(?:\s*\.\s|\.\s*The\s|\.\s*Call\s|\s+Call\s|\.?\s*$)", re.I)
# HDFC: "Rs.15000.00 has been successfully credited to your HDFC Bank account ending in 0104.
#        Transaction Details: a. Date: 15-12-26 b. Sender: NAME (VPA: ...) c. UPI Reference No.: 671592657976"
_HDFC_CREDIT = re.compile(
    r"Rs\.?\s*(?P<amt>" + _NUM + r")\s+has\s+been\s+successfully\s+credited\s+to\s+your\s+HDFC\s+Bank\s+account\s+"
    r"ending\s+in\s+(?P<acct>\d{4})", re.I)
# A generic "credited" alert most banks send: "INR 5,000.00 credited to A/c XX1234 on 12-10-26 by NEFT/... Ref ..."
_GENERIC_CREDIT = re.compile(
    r"(?:INR|Rs\.?)\s*(?P<amt>" + _NUM + r")\s+(?:has\s+been\s+|is\s+)?credited\s+to\s+(?:your\s+)?(?:a/?c|account)\s*"
    r"(?:no\.?\s*)?(?:ending\s+(?:in|with)\s+)?[X*]*(?P<acct>\d{3,6})", re.I)


def _last4(acct: str) -> str:
    d = re.sub(r"\D", "", acct or "")
    return d[-4:] if d else ""


def split_narration(narr: str) -> Dict[str, str]:
    """'N/HSBCN35219104482/HSBC0380002/ASTRAL LIMITED' -> mode NEFT, ref, IFSC, payer."""
    narr = re.sub(r"\s+", " ", (narr or "").strip().strip(".* "))
    parts = [p.strip() for p in narr.split("/")]
    mode = {"N": "NEFT", "R": "RTGS", "I": "IMPS", "U": "UPI"}.get(parts[0].upper(), "") if parts else ""
    out = {"mode": mode, "ref": "", "ifsc": "", "payer": "", "narration": narr}
    if mode and len(parts) >= 4:
        out["ref"], out["ifsc"], out["payer"] = parts[1], parts[2], "/".join(parts[3:]).strip(" .,")
    elif re.match(r"^(NEFT|RTGS|IMPS|UPI)\b", narr, re.I):
        p = re.split(r"[/\-:]", narr)
        out["mode"] = p[0].upper()
        refs = [x for x in p[1:] if re.fullmatch(r"[A-Z0-9]{8,24}", x.strip(), re.I) and re.search(r"\d", x)]
        names = [x for x in p[1:] if re.search(r"[A-Za-z]{3}", x) and x not in refs and not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", x.strip())]
        out["ref"] = refs[0].strip() if refs else ""
        out["payer"] = names[-1].strip() if names else ""
    return out


def _is_own_transfer(narr: str) -> bool:
    return bool(re.search(r"\bTRF\s+FRM\b|\bINTERNAL\b|\bSELF\b|\bOWN\s+A/?C", narr or "", re.I))


def parse_bank_credit(body: str, sender: str) -> Optional[Dict[str, Any]]:
    """A credit alert: money that came INTO one of our accounts. None for anything else."""
    text = re.sub(r"[ \t]+", " ", (body or "").replace("*", ""))  # alerts bold figures with *...*
    flat = re.sub(r"\s*\n\s*", " ", text)
    if re.search(r"credited\s+to\s+the\s+beneficiary", flat, re.I):
        return None  # IndusInd's "your NEFT ... credited to the beneficiary": money we sent
    if re.search(r"has\s+been\s+debited|debited\s+(?:for|from|with)", flat, re.I) and not re.search(r"credited", flat, re.I):
        return None
    m = _IND_CREDIT.search(flat)
    if m:
        narr = m.group("narr").strip()
        if _is_own_transfer(narr):
            return None
        n = split_narration(narr)
        return {"source": "bank_alert", "bank": "IndusInd Bank", "account_last4": _last4(m.group("acct")),
                "amount": to_float(m.group("amt")), "mode": n["mode"] or "Bank Transfer", "ref": n["ref"],
                "ifsc": n["ifsc"], "payer": n["payer"], "narration": n["narration"], "date": ""}
    m = _HDFC_CREDIT.search(flat)
    if m:
        payer = re.search(r"Sender\s*:\s*(.+?)(?:\s*\(|\s+c\.\s|\s+Need\s+Help)", flat, re.I)
        ref = re.search(r"(?:UPI\s+)?Reference\s+No\.?\s*:\s*([A-Z0-9]+)", flat, re.I)
        date = re.search(r"Date\s*:\s*([0-9]{1,2}-[0-9]{1,2}-[0-9]{2,4})", flat, re.I)
        mode = "UPI" if re.search(r"\bUPI\b|VPA", flat) else "Bank Transfer"
        return {"source": "bank_alert", "bank": "HDFC Bank", "account_last4": m.group("acct"),
                "amount": to_float(m.group("amt")), "mode": mode, "ref": ref.group(1) if ref else "",
                "ifsc": "", "payer": payer.group(1).strip() if payer else "", "narration": "",
                "date": to_iso_date(date.group(1)) if date else ""}
    m = _GENERIC_CREDIT.search(flat)
    if m and is_bank_sender(sender):
        tail = flat[m.end():m.end() + 220]
        by = re.search(r"\b(?:by|from|towards)\s+(.+?)(?:\.\s|\s+Avl|\s+Avail|\s+Ref|\s+Info|$)", tail, re.I)
        narr = by.group(1).strip() if by else ""
        if _is_own_transfer(narr):
            return None
        n = split_narration(narr)
        ref = re.search(r"(?:Ref(?:erence)?\.?\s*(?:No\.?)?|UTR)\s*[:\-]?\s*([A-Z0-9]{8,24})", tail, re.I)
        date = re.search(r"\bon\s+(\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{1,2}[\s-][A-Za-z]{3}[\s-]\d{2,4})", tail, re.I)
        return {"source": "bank_alert", "bank": domain_of(sender).split(".")[0].upper(),
                "account_last4": m.group("acct")[-4:], "amount": to_float(m.group("amt")),
                "mode": n["mode"] or "Bank Transfer", "ref": n["ref"] or (ref.group(1) if ref else ""),
                "ifsc": n["ifsc"], "payer": n["payer"] or narr[:60], "narration": narr[:160],
                "date": to_iso_date(date.group(1)) if date else ""}
    return None


def parse_payment_advice(text: str, own_names: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
    """A payment advice where someone else pays us. None if we are the remitter or it can't be read."""
    if not text:
        return None
    own = own_names or ["Denplex Engineering"]
    flat = re.sub(r"[ \t]+", " ", text)
    # IndusInd Direct's table: "Remitter Name | DENPLEX ENGINEERING COMPANY | Beneficiary Name | SHONAJ..."
    rem = re.search(r"Remitter(?:'s)?\s+Name\**\s*[:|]+\s*([^|\n]+?)\s*(?:\||\n|Remitting\s+bank|$)", flat, re.I)
    remitter = rem.group(1).strip().strip("*").strip() if rem else ""  # HSBC masks: "AS***L LIM***D"
    if remitter and "*" not in remitter and any(names_match(remitter, n) for n in own):
        return None
    if remitter and "*" in remitter and any(masked_name_matches(remitter, n) for n in own):
        return None
    amt = None
    for p in (r"Remittance\s+amount\s*[:|]*\s*(?:INR|Rs\.?)?\s*(" + _NUM + ")",
              r"Amount\s*\(Rs\.?\)\s*[:|*]*\s*(" + _NUM + ")",
              r"(?:Payment|Transfer|Credit|Net)\s+Amount\s*[:|]*\s*(?:INR|Rs\.?)?\s*(" + _NUM + ")",
              r"Debit\s+amount\s*[:|]*\s*(?:INR|Rs\.?)?\s*(" + _NUM + ")",
              r"\bAmount\s*[:|]*\s*(?:INR|Rs\.?)\s*(" + _NUM + ")"):
        m = re.search(p, flat, re.I)
        if m:
            amt = to_float(m.group(1))
            if amt:
                break
    if not amt:
        return None
    date = ""
    for p in (r"Value\s+date\s*[:|]*\s*([0-9A-Za-z/\-. ]{6,12})", r"Payment\s+Date\s*[:|*]*\s*([0-9A-Za-z/\-. ]{6,12})",
              r"Advice\s+sending\s+date\s*[:|]*\s*([0-9A-Za-z/\-. ]{6,12})"):
        m = re.search(p, flat, re.I)
        if m and to_iso_date(m.group(1)):
            date = to_iso_date(m.group(1))
            break
    ref = ""
    for p in (r"Other\s+reference\s*[:|]*\s*([A-Z0-9]{8,30})", r"(?:UTR|Bank\s+Ref/UTR)\s*(?:No\.?)?\s*[:|*]*\s*([A-Z0-9]{8,30})",
              r"Instruction\s+reference\s*[:|]*\s*([A-Z0-9]{6,30})"):
        m = re.search(p, flat, re.I)
        if m:
            ref = m.group(1)
            break
    adv = re.search(r"Advice\s+ref(?:erence)?\s*(?:no\.?)?\s*[:|\[]*\s*([A-Za-z0-9\-]{6,30})", flat, re.I)
    bank = ""
    m = re.search(r"(?<!of )Remitting\s+bank\s*:\s*([^\n|]+)", flat)
    if m:
        bank = m.group(1).strip()
    elif re.search(r"Hongkong\s+and\s+Shanghai|HSBC", flat, re.I):
        bank = "HSBC"
    return {"source": "advice", "bank": bank, "account_last4": "", "amount": amt, "mode": "Bank Transfer",
            "ref": ref, "ifsc": "", "payer": remitter, "narration": "", "date": date,
            "advice_ref": adv.group(1) if adv else "", "invoice_refs": invoice_refs_in(flat)}


# --------------------------------------------------------------------------- one message

def classify(raw: bytes, mailbox: str = "", own_gstin: str = "",
             own_names: Optional[List[str]] = None, want: Tuple[str, ...] = ("po", "payment")) -> Optional[Dict[str, Any]]:
    """Read one email. Returns None for mail that is neither, else a dict with
    kind 'customer_po' or 'payment', the message meta, and what was read."""
    msg = emaillib.message_from_bytes(raw)
    meta = message_meta(msg)
    own_names = own_names or ["Denplex Engineering"]
    sender = meta["from_email"]
    if mailbox and sender == mailbox.lower():
        return None  # our own sent mail
    subject = meta["subject"]

    if "payment" in want:
        if is_bank_sender(sender) and re.search(r"credit", subject + " " + _body_text(msg)[:3000], re.I):
            p = parse_bank_credit(_body_text(msg), sender)
            if p and p.get("amount"):
                if not p.get("date") and meta["received_at"]:
                    p["date"] = meta["received_at"][:10]
                return {"kind": "payment", **meta, "payment": p}
        if _SUBJ_ADVICE.search(subject):
            body = _body_text(msg)
            texts = [body] + [pdf_text(b) for _, b in _pdf_parts(msg)]
            for t in texts:
                p = parse_payment_advice(t, own_names)
                if p:
                    if not p.get("date") and meta["received_at"]:
                        p["date"] = meta["received_at"][:10]
                    pdfs = _pdf_parts(msg)
                    out = {"kind": "payment", **meta, "payment": p}
                    if pdfs:
                        out["pdf_name"], out["pdf_bytes"] = pdfs[0]
                    return out
            return None

    if "po" in want and (_SUBJ_PO.search(subject) or any(_PDF_NAME_PO.search(fn) for fn, _ in _pdf_parts(msg))):
        if is_bank_sender(sender):
            return None
        pdfs = _pdf_parts(msg)
        for fn, data in pdfs:
            t = pdf_text(data)
            if t and looks_like_customer_po(t, own_gstin, own_names):
                po = parse_po_text(t, own_gstin, own_names)
                if not po["po_number"]:
                    m = re.search(r"(\d{6,})", subject) or re.search(r"(\d{6,})", fn)
                    po["po_number"] = m.group(1) if m else ""
                return {"kind": "customer_po", **meta, "po": po, "pdf_name": fn, "pdf_bytes": data,
                        "readable": bool(po["lines"])}
        if _SUBJ_PO.search(subject) and not re.match(r"^\s*(?:re|fw|fwd)\s*:", subject, re.I) and \
                not re.search(r"quot", subject, re.I):
            # A PO mail we couldn't read (pasted as a picture, scanned): list it for a person.
            m = re.search(r"(\d{6,})", subject)
            return {"kind": "customer_po", **meta, "readable": False,
                    "po": {"po_number": m.group(1) if m else "", "po_date": "", "buyer_gstin": "", "buyer_gstins": [],
                           "buyer_name": "", "lines": [], "subtotal": None, "total": None, "ship_to": "",
                           "payment_terms": "", "freight": 0.0, "packing_forwarding": 0.0, "gst_rate": None,
                           "is_revision": False, "mentions_own_gstin": False},
                    "pdf_name": pdfs[0][0] if pdfs else "", "pdf_bytes": pdfs[0][1] if pdfs else b""}
    return None


def imap_since(d: datetime) -> str:
    return d.strftime("%d-%b-%Y")
