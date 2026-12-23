"""Turn customer enquiry emails into leads.

IndiaMART and TradeIndia enquiries already come in through marketplace_leads.py and
indiamart_email.py. This module handles the rest: a buyer who writes straight to a Denplex mailbox
("Enquiry for CNC machined housing", "RFQ - fixture for brake caliper", "Please quote, drawing
attached").

Most mail in a business inbox is not an enquiry, so the rules lean towards leaving a mail out:
  - automated mail is skipped on its headers (List-Unsubscribe, List-Id, Precedence: bulk,
    Auto-Submitted, noreply senders, mailer daemons);
  - mail from banks, marketplaces, tender alert services, social networks, our own mailboxes and
    our own domain is skipped;
  - purchase orders, payment advices, invoices, delivery notes, OTPs, job applications, supplier
    sales pitches and quotations a supplier sends us are skipped;
  - replies ("Re:") are skipped, since they belong to a conversation already under way;
  - what is left must actually ask for something: an enquiry word in the subject, or a request
    for a price or quote in the body, scored together with the kind of work Denplex does and
    drawing attachments.

No database or network here: every function takes bytes or text and returns plain values, so
the rules can be tested on their own. server.py reads the mailboxes (read-only) and stores leads.
"""

from __future__ import annotations

import email as emaillib
import hashlib
import html
import re
from datetime import datetime, timezone
from email.header import decode_header
from email.message import Message
from email.utils import getaddresses, parseaddr, parsedate_to_datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

FIRST_LOOKBACK_DAYS = 7
MAX_PER_CHECK = 60

FREE_MAIL = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "yahoo.in", "outlook.com", "hotmail.com",
    "live.com", "rediffmail.com", "icloud.com", "me.com", "aol.com", "zoho.com", "zohomail.in",
    "protonmail.com", "proton.me", "msn.com", "ymail.com",
}

# Senders whose mail is never a direct enquiry: marketplaces (they have their own readers), banks,
# tender alert services, social networks, payment and shopping platforms, big SaaS senders.
SKIP_SENDER_DOMAINS = (
    "indiamart.com", "tradeindia.com", "exportersindia.com", "justdial.com",
    "bidsnrfp.com", "tender247.com", "tender24x7.com", "tenderapproach.com", "tapproach24.com",
    "facebookmail.com", "facebook.com", "instagram.com", "linkedin.com", "twitter.com", "x.com",
    "google.com", "googlemail.com.invalid", "youtube.com", "accounts.google.com", "meta.com",
    "whatsapp.com", "amazon.in", "amazon.com", "flipkart.com", "paytm.com", "phonepe.com",
    "razorpay.com", "zerodha.com", "icicisecurities.com", "motilaloswal.com", "nsdl.co.in",
    "cdslindia.com", "gst.gov.in", "incometax.gov.in", "epfindia.gov.in", "mca.gov.in",
    "railway.app", "github.com", "vercel.com", "mongodb.com", "aisensy.com", "zapier.com",
    "canva.com", "elevenlabs.io", "windsor.ai", "apollo.io", "coresignal.com", "mfg.com",
    "xometry.com", "hubspot.com", "mailchimp.com", "sendgrid.net", "amazonses.com",
    "airtel.in", "airtel.com", "jio.com", "myvi.in", "bsnl.co.in", "volza.com", "icicilombard.com",
    "policybazaar.com", "naukri.com", "indeed.com", "foundit.in", "tofler.in", "zaubacorp.com",
    "bidassist.com", "tendertiger.com", "tendersontime.com", "tenderdetail.com", "govtprocurement.com",
    "gem.gov.in", "eprocure.gov.in", "nprocure.com", "swiggy.in", "zomato.com", "uber.com", "olacabs.com",
    "makemytrip.com", "goibibo.com", "irctc.co.in", "indigo.in", "goindigo.in", "airindia.com",
    "microsoft.com", "office.com", "apple.com", "adobe.com", "notion.so", "slack.com", "zoom.us",
    "indusind.com", "hdfcbank.bank.in", "hdfcbank.net", "hdfcbank.com", "icicibank.com", "sbi.co.in",
    "axisbank.com", "kotak.com", "kotak.bank.in", "idfcfirstbank.com", "idfcfirst.bank.in",
    "yesbank.in", "bankofbaroda.com", "bankofbaroda.co.in", "pnb.co.in", "hsbc.co.in", "hsbc.com",
)

_AUTO_LOCAL = re.compile(
    r"^(no[-_.]?reply|do[-_.]?not[-_.]?reply|mailer[-_.]?daemon|postmaster|bounce[s]?|notifications?|"
    r"notify|alerts?|newsletter|news|updates?|marketing|promo(tions)?|digest|info[-_.]?mailer|"
    r"donotreply|automated|system|support[-_.]?noreply)([+.-].*)?$", re.I)

# Subjects that are something else (POs, money, logistics, accounts, security, jobs).
_SUBJ_OTHER = re.compile(
    r"\b(purchase\s*order|p\.?\s?o\.?\s*(no|number|#|copy)|payment|remittance|invoice|tax\s+invoice|"
    r"statement|ledger|credit(ed)?|debit(ed)?|receipt|e-?way\s*bill|dispatch(ed)?|shipment|delivered|"
    r"delivery\s+(note|challan|status)|order\s+(confirm|confirmation|shipped|placed)|otp|one[-\s]time\s+password|"
    r"verification\s+code|password|sign[-\s]?in|login|security\s+alert|account\s+(alert|update)|"
    r"resume|curriculum\s+vitae|\bcv\b|job\s+application|application\s+for\s+(the\s+)?(post|job|position)|"
    r"internship|vacancy|walk[-\s]?in|tender\s+alert|newsletter|webinar|unsubscribe|"
    r"gst\s*(return|r-?\d)|tds|itr|out\s+of\s+office|automatic\s+reply|auto[-\s]?reply|undeliverable|"
    r"delivery\s+status\s+notification|mail\s+delivery|"
    # bills, accounts and services we use
    r"bill|e-?bill|recharge|due\s+date|amount\s+due|renewal|subscription|your\s+plan|policy|premium|"
    # product sign-ups, trials and marketing
    r"free\s+trial|trial|demo|webinar|welcome|getting\s+started|onboard(ing)?|thank(s|\s+you)\s+for|verify|"
    r"confirm\s+your|activate|invitation|invite|survey|feedback|reminder|alerts?|notification|digest|"
    r"report|tenders?|bids?|results?|%\s*off|sale|discount|cashback|free|upgrade|offer\s+(ends|valid)|"
    r"save\s+this\s+search|new\s+contacts|is\s+better)\b", re.I)

_SUBJ_REPLY = re.compile(r"^\s*(re|aw|sv|ans)\s*(\[\d+\])?\s*:", re.I)
_SUBJ_FWD = re.compile(r"^\s*(fwd?|fw)\s*:", re.I)

# Words in the subject that ask for something.
_SUBJ_ASK = re.compile(
    r"\b(enquiry|inquiry|enq\b|rfq|r\.f\.q|request\s+for\s+(quote|quotation|price|proposal|offer)|"
    r"quotation\s+(request|required|needed|for\s+(the\s+)?(attached|below|following|our))|"
    r"quote\s+(request|required|needed|for)|need\s+(a\s+)?(quote|quotation|price|supplier|vendor)|"
    r"price\s+(request|enquiry|inquiry|required)|requirement(s)?|required|looking\s+for|sourcing|"
    r"vendor\s+(development|for)|supplier\s+for|job\s*work|development\s+of|prototype|samples?\s+required|"
    r"budgetary\s+(offer|quote)|feasibility|can\s+you\s+(make|manufacture|machine|supply))", re.I)

# Sentences in the body that ask Denplex for a price, a quote or to make something.
_BODY_ASK = re.compile(
    r"(please|pls|kindly|request\s+you\s+to|could\s+you|can\s+you|would\s+you)\s+(\w+\s+){0,4}?"
    r"(quote|quotation|price|pricing|rates?|offer|cost|estimate|lead\s*time|delivery\s+time|feasibility|"
    r"make|manufacture|machine|develop|supply)\b"
    r"|\b(we|i)\s+(are\s+|am\s+)?(looking\s+for|in\s+need\s+of|need|require|want)\b"
    r"|\bour\s+requirement\b|\brequirement\s+(is|of|for)\b|\brequired\s+(qty|quantity)\b"
    r"|\b(find|see)\s+(the\s+)?attached\s+(\w+\s+){0,2}?(drawing|drg|model|step|rfq|enquiry|inquiry)\b"
    r"|\bsend\s+(us\s+)?your\s+(best\s+)?(quote|quotation|offer|price|rates?)\b"
    r"|\bbest\s+(price|rate|offer)\b", re.I)

# What Denplex does. Not enough on its own, but it lifts a mail that also asks.
_WORK = re.compile(
    r"\b(cnc|vmc|hmc|machin(ed|ing)|fixture|jig|5[-\s]?axis|4[-\s]?axis|3[-\s]?axis|milling|turning|"
    r"precision|component|parts?|mould|mold|die|tooling|tool\s*room|gauge|laser\s+cut(ting)?|3d\s+print(ing)?|"
    r"drawing|drg|prototype|aluminium|aluminum|ss\s*304|ss\s*316|en\s*\d+|ms\b|brass|casting|forging|"
    r"welding|assembly|brazing|hydraulic|pneumatic)\b", re.I)

# A supplier selling to us, or a supplier's own quotation reaching us.
_PITCH = re.compile(
    r"\b(we\s+are\s+(a|an|one\s+of\s+the)\s+(leading\s+|reputed\s+|well[-\s]known\s+)?"
    r"(manufacturer|supplier|dealer|distributor|exporter|stockist|service\s+provider|agency|company\s+offering)|"
    r"we\s+offer|our\s+services\s+include|introduce\s+(ourselves|our\s+company)|"
    r"(please\s+)?find\s+(the\s+)?attached\s+our\s+(quotation|quote|offer|price\s*list|catalogue|catalog|brochure)|"
    r"our\s+(best\s+)?(quotation|offer)\s+(is|for)|as\s+per\s+your\s+(enquiry|inquiry|requirement)|"
    r"against\s+your\s+(enquiry|inquiry|rfq)|thank\s+you\s+for\s+your\s+(enquiry|inquiry)|"
    r"seo|search\s+engine|digital\s+marketing|website\s+(design|development)|guest\s+post|backlinks?|"
    r"business\s+loan|personal\s+loan|credit\s+card|insurance\s+(plan|policy)|lakh\s+leads|"
    r"email\s+list|database\s+of|"
    r"(book|schedule)\s+a\s+(call|meeting|demo|slot)|free\s+(trial|demo|consultation)|(\d+|few)\s+minutes\s+of\s+your\s+time|"
    r"would\s+you\s+be\s+open\s+to|are\s+you\s+the\s+right\s+person|click\s+here|learn\s+more|sign\s+up|"
    r"view\s+(this\s+email\s+)?in\s+(your\s+)?browser|unsubscribe|opt[-\s]?out|privacy\s+policy|all\s+rights\s+reserved|"
    r"our\s+(solution|software|platform|product)s?\s+(helps?|can|lets?)|reduce\s+\w+\s+time|improve\s+\w+\s+accuracy)\b", re.I)

_CAD_EXT = (".step", ".stp", ".igs", ".iges", ".dwg", ".dxf", ".x_t", ".x_b", ".sldprt", ".sldasm",
            ".prt", ".ipt", ".catpart", ".stl", ".3mf", ".sat", ".parasolid")
_DOC_EXT = (".pdf", ".xlsx", ".xls", ".zip", ".rar", ".7z", ".jpg", ".jpeg", ".png")

_PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?|0)?([6-9]\d{4}[\s-]?\d{5})(?!\d)|(\+\d{1,3}[\s-]?\d[\d\s-]{7,14}\d)")
_QTY = re.compile(r"\b(?:qty|quantity|quantities|required\s+qty)\s*[:=\-]?\s*(\d[\d,]*\s*(?:nos?\.?|pcs|pieces|units|sets|kgs?)?)"
                  r"|\b(\d[\d,]*\s*(?:nos\.?|pcs|pieces|units|sets))\b", re.I)
_COMPANY = re.compile(
    r"^[A-Z0-9][\w&.,'()/ -]{1,70}\b(pvt\.?\s*ltd\.?|private\s+limited|limited|ltd\.?|llp|inc\.?|gmbh|"
    r"s\.?r\.?l\.?|industries|engineering|engineers|enterprises?|technologies|technology|tech|"
    r"automation|systems|solutions|works|manufacturing|motors|auto(motive)?|components)\b\.?$", re.I)
_QUOTE_START = re.compile(
    r"^(on\s.+wrote:|-{2,}\s*original\s+message\s*-{2,}|_{5,}|from:\s.+|sent\s+from\s+my\s+\w+)", re.I)
_FWD_BLOCK = re.compile(r"-{3,}\s*forwarded\s+message\s*-{3,}", re.I)
_FWD_FROM = re.compile(r"^\s*from:\s*(.+)$", re.I | re.M)


# --------------------------------------------------------------------------- plumbing

def decode_str(value: Optional[str]) -> str:
    if not value:
        return ""
    out = []
    try:
        for part, enc in decode_header(value):
            if isinstance(part, bytes):
                out.append(part.decode(enc or "utf-8", errors="replace"))
            else:
                out.append(part)
    except Exception:
        return str(value).strip()
    return re.sub(r"\s+", " ", "".join(out)).strip()


def domain_of(addr: str) -> str:
    return (addr or "").rsplit("@", 1)[-1].strip().lower().rstrip(">")


def _domain_in(d: str, domains: Iterable[str]) -> bool:
    return any(d == x or d.endswith("." + x) for x in domains if x)


def html_to_text(body: str) -> str:
    t = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", body or "")
    t = re.sub(r"(?is)<blockquote\b.*?</blockquote>", "\n", t)   # quoted earlier mail
    t = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d|table)\s*>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t).replace("\xa0", " ")
    return "\n".join(re.sub(r"[ \t]+", " ", ln).strip() for ln in t.splitlines() if ln.strip())


def body_text(msg: Message) -> str:
    text_part, html_part = "", ""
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
    out = text_part.strip() or html_to_text(html_part)
    return out.replace("\ufeff", "").replace("\r", "")


def attachment_names(msg: Message) -> List[str]:
    names = []
    for part in msg.walk():
        fn = decode_str(part.get_filename() or "")
        if fn and fn not in names:
            names.append(fn)
    return names[:15]


def strip_quoted(text: str) -> str:
    """The new part of a mail: drops '>' lines and everything from 'On ... wrote:' down."""
    out = []
    for ln in (text or "").splitlines():
        s = ln.strip()
        if s.startswith(">"):
            continue
        if _QUOTE_START.match(s) and out:
            break
        out.append(ln.rstrip())
    return "\n".join(out).strip()


# --------------------------------------------------------------------------- header filter

def header_skip_reason(hdr: Dict[str, str], mailbox: str, own_domains: Iterable[str] = ()) -> str:
    """Why a mail is not worth fetching, from its headers alone; '' when it may be an enquiry.
    hdr has lower-case keys: from, subject, list-unsubscribe, list-id, precedence, auto-submitted,
    x-autoreply, reply-to."""
    frm = decode_str(hdr.get("from", ""))
    addr = parseaddr(frm)[1].lower()
    subject = decode_str(hdr.get("subject", ""))
    if not addr or "@" not in addr:
        return "no_sender"
    if addr == (mailbox or "").lower():
        return "own_mailbox"
    d = domain_of(addr)
    own = [x.lower() for x in own_domains if x]
    is_fwd = bool(_SUBJ_FWD.match(subject))
    if _domain_in(d, own) and not is_fwd:
        return "own_domain"
    if _domain_in(d, SKIP_SENDER_DOMAINS):
        return "platform"
    if _AUTO_LOCAL.match(addr.split("@")[0]):
        return "automated"
    if hdr.get("list-unsubscribe") or hdr.get("list-id"):
        return "bulk"
    if (hdr.get("precedence") or "").strip().lower() in ("bulk", "list", "junk"):
        return "bulk"
    auto = (hdr.get("auto-submitted") or "").strip().lower()
    if auto and auto != "no":
        return "automated"
    if hdr.get("x-autoreply") or hdr.get("x-autorespond"):
        return "automated"
    if _SUBJ_REPLY.match(subject):
        return "reply"
    if _SUBJ_OTHER.search(subject) and not _SUBJ_ASK.search(subject):
        return "other_subject"
    return ""


# --------------------------------------------------------------------------- classification

def _phone(text: str) -> str:
    for m in _PHONE.finditer(text or ""):
        if m.group(1):
            return "+91" + re.sub(r"\D", "", m.group(1))
        if m.group(2):
            digits = re.sub(r"[^\d+]", "", m.group(2))
            if 10 <= len(re.sub(r"\D", "", digits)) <= 15:
                return digits
    return ""


def _company(lines: List[str], name: str, sender_domain: str) -> str:
    for ln in reversed(lines[-25:]):
        s = ln.strip(" -*|")
        if not s or len(s) > 80 or "denplex" in s.lower() or "@" in s or "www." in s.lower():
            continue
        if _COMPANY.match(s):
            return s.rstrip(".,")
    if sender_domain and sender_domain not in FREE_MAIL:
        base = sender_domain.split(".")[0]
        if base and not base.isdigit() and len(base) > 2:
            return base.replace("-", " ").title()
    return ""


def _qty(text: str) -> str:
    m = _QTY.search(text or "")
    if not m:
        return ""
    return re.sub(r"\s+", " ", (m.group(1) or m.group(2) or "").strip())[:40]


def _clean_subject(s: str) -> str:
    s = re.sub(r"^\s*((fwd?|fw)\s*:\s*)+", "", s or "", flags=re.I)
    s = re.sub(r"^\s*(new\s+)?(enquiry|inquiry|rfq|requirement)\s*(for\b|of\b|[:\-–])\s*", "", s, flags=re.I)
    return s.strip(" -:–")[:300]


def score(subject: str, body: str, attachments: List[str]) -> Tuple[int, bool, List[str]]:
    """(score, asks, reasons). asks is True when the subject or the body asks for something."""
    why: List[str] = []
    pts = 0
    asks = False
    if _SUBJ_ASK.search(subject or ""):
        pts += 3
        asks = True
        why.append("enquiry words in the subject")
    if _BODY_ASK.search(body or ""):
        pts += 2
        asks = True
        why.append("asks for a price, quote or a part to be made")
    if _WORK.search(subject or "") or _WORK.search((body or "")[:3000]):
        pts += 1
        why.append("about machining, fixtures or parts")
    low = [a.lower() for a in attachments]
    if any(a.endswith(_CAD_EXT) for a in low):
        pts += 2
        why.append("drawing or CAD file attached")
    elif any(a.endswith(_DOC_EXT) for a in low):
        pts += 1
    return pts, asks, why


def classify(raw: bytes, mailbox: str, own_domains: Iterable[str] = (),
             customer_domains: Iterable[str] = (), supplier_domains: Iterable[str] = (),
             customer_emails: Iterable[str] = (), supplier_emails: Iterable[str] = (),
             include_customers: bool = False) -> Tuple[Optional[Dict[str, Any]], str]:
    """(lead, '') for a customer enquiry, (None, reason) for anything else. The lead has the same
    keys marketplace_leads.lead_doc() reads, plus message_id and mailbox."""
    msg = emaillib.message_from_bytes(raw)
    hdr = {k.lower(): str(v) for k, v in msg.items()}
    why_not = header_skip_reason(hdr, mailbox, own_domains)
    if why_not:
        return None, why_not
    from_name, addr = parseaddr(decode_str(msg.get("From", "")))
    addr = addr.lower()
    subject = decode_str(msg.get("Subject", ""))
    text = body_text(msg)
    own = [x.lower() for x in own_domains if x]

    # A buyer's mail forwarded by one of us: the buyer is the one in the forwarded block.
    if _domain_in(domain_of(addr), own) or _SUBJ_FWD.match(subject):
        m = _FWD_BLOCK.search(text)
        if m:
            fm = _FWD_FROM.search(text[m.end():m.end() + 800])
            if fm:
                n2, a2 = parseaddr(fm.group(1).strip())
                if a2 and "@" in a2 and not _domain_in(domain_of(a2), own):
                    from_name, addr = n2 or "", a2.lower()
                    text = text[m.end():]
        if _domain_in(domain_of(addr), own):
            return None, "own_domain"
    d = domain_of(addr)
    if _domain_in(d, SKIP_SENDER_DOMAINS):
        return None, "platform"

    sup_e = {x.lower() for x in supplier_emails if x}
    sup_d = {x.lower() for x in supplier_domains if x and x.lower() not in FREE_MAIL}
    if addr in sup_e or (d not in FREE_MAIL and d in sup_d):
        return None, "supplier"
    cus_e = {x.lower() for x in customer_emails if x}
    cus_d = {x.lower() for x in customer_domains if x and x.lower() not in FREE_MAIL}
    is_customer = addr in cus_e or (d not in FREE_MAIL and d in cus_d)
    if is_customer and not include_customers:
        return None, "existing_customer"

    new_part = strip_quoted(text)
    head = new_part[:4000]
    if _PITCH.search(subject) or _PITCH.search(head[:2500]):
        return None, "pitch_or_supplier_quote"
    if _SUBJ_OTHER.search(subject) and not _SUBJ_ASK.search(subject):
        return None, "other_subject"
    if _PITCH.search(text):              # an unsubscribe line or a demo offer anywhere in the mail
        return None, "pitch_or_supplier_quote"
    if len(re.findall(r"https?://", text)) > 8:   # newsletters and promotions are mostly links
        return None, "bulk"
    atts = attachment_names(msg)
    pts, asks, why = score(subject, head, atts)
    subj_ask = bool(_SUBJ_ASK.search(subject))
    body_ask = bool(_BODY_ASK.search(head))
    cad = any(a.lower().endswith(_CAD_EXT) for a in atts)
    work = bool(_WORK.search(subject) or _WORK.search(head[:3000]))
    # A lead: the subject and the body both ask, or a request comes with a drawing.
    sure = (subj_ask and (body_ask or cad)) or (body_ask and cad) or (subj_ask and work and pts >= 5)
    # Asks for something but not clearly: kept as "to check" instead of a new lead.
    if not sure and not (asks and pts >= 3 and work):
        return None, "not_an_enquiry"

    mid = (msg.get("Message-ID") or "").strip().strip("<>")
    if not mid:
        mid = hashlib.sha1(f"{addr}|{subject}|{msg.get('Date', '')}".encode()).hexdigest()
    received = ""
    try:
        dt = parsedate_to_datetime(msg.get("Date", ""))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        received = dt.astimezone(timezone.utc).isoformat()
    except Exception:
        pass

    lines = [ln for ln in new_part.splitlines() if ln.strip()]
    name = (from_name or "").strip().strip('"') or addr.split("@")[0].replace(".", " ").replace("_", " ").title()
    product = _clean_subject(subject) or (lines[0][:200] if lines else "Email enquiry")
    excerpt = "\n".join(lines[:40])[:1500]
    notes = excerpt
    if atts:
        notes += ("\n\n" if notes else "") + "Attachments: " + ", ".join(atts)
    notes += ("\n\n" if notes else "") + f"Read from {mailbox}. Why it looks like an enquiry: {', '.join(why)}."
    if is_customer:
        notes += " The sender is an existing customer."
    to_cc = ", ".join(a for _, a in getaddresses(msg.get_all("To", []) + msg.get_all("Cc", [])) if a)[:300]
    return {
        "source": "email",
        "external_id": f"email:{mid}"[:300],
        "message_id": mid,
        "mailbox": mailbox,
        "name": name[:120],
        "company": _company(lines, name, d)[:120],
        "phone": _phone(head),
        "email": addr,
        "product": product,
        "quantity": _qty(head),
        "message": notes,
        "enquiry_at": received,
        "enquiry_type": "Direct email",
        "existing_customer": is_customer,
        "status": "new" if sure else "to_check",
        "sent_to": to_cc,
        "score": pts,
    }, ""
