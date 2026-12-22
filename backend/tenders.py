"""Tenders from the alert emails of Tender247 and TenderApproach, and which ones suit Denplex.

Neel subscribes to both services. Neither offers an API, feed or export for subscribers (Dec 2026),
but both email a daily alert to denplexengineering@gmail.com (Tender247 also to contact@denplex.co),
so the ERP reads those mails the way it already reads IndiaMART enquiries: read-only IMAP, with the
mailbox's app password from Settings > Email Accounts. Nobody's login to either site is used.

What each alert holds (as received in Nov/Dec 2026):
  - Tender247 ("62  New Tender/s, 23-Dec-26 - Tender247", from admin@bidsnrfp.com): the first 5
    tenders only, each with its T247 ID, the work, the buyer, the place, the value ("2.13 Cr",
    "90.45 Lacs") and the closing date (13-01-2027). The rest are only on their site. Their
    "Tender Results" and "Competitor Bids" mails are skipped.
  - TenderApproach ("Fresh Tender of Your Category (39) - 2026-11-17 || Denplex Engineering", from
    tapproach24@gmail.com): every tender of the day, with its TAID, the same fields, the value as
    "2000000.00 (approx.)" ("0.00" when not given) and the date as 2026-11-25.

Neither alert carries the tender's own terms (EMD, turnover, experience). So match() is a first
screen on the work, the value, the place and the date, against the company profile Neel fills in
Settings > Tenders; the reasons it gives say what still has to be read in the tender document.

No database or network here, so the rules can be tested on their own.
"""

from __future__ import annotations

import csv
import email as emaillib
import html
import io
import re
from datetime import date, datetime, timezone
from email.header import decode_header
from email.message import Message
from email.utils import parseaddr, parsedate_to_datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

SOURCES = ("tender247", "tenderapproach", "upload")
SOURCE_LABEL = {"tender247": "Tender247", "tenderapproach": "TenderApproach", "upload": "Imported file"}

# IMAP SEARCH FROM terms that find both services' alert mail.
IMAP_FROM_TERMS = ("bidsnrfp.com", "tender247", "tender24x7", "tenderapproach", "tapproach24")

_SUBJ_T247 = re.compile(r"(\d+)\s+New\s+Tender", re.I)
_SUBJ_TA = re.compile(r"Fresh\s+Tender.*?\((\d+)\)", re.I)
_ID_LINE = re.compile(r"\b(T247\s*ID|TAID)\s*:\s*(\d{5,})", re.I)
_DATE = re.compile(r"^\s*(\d{4}-\d{2}-\d{2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4}|\d{1,2}[- ][A-Za-z]{3}[- ]\d{2,4})\s*$")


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


def html_to_lines(body: str) -> List[str]:
    t = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", body or "")
    t = re.sub(r"(?is)<!--.*?-->", " ", t)
    t = re.sub(r"[\r\n]+", " ", t)  # the source's own line breaks mean nothing in HTML
    t = re.sub(r"(?i)</t[dh]\s*>", " \t ", t)
    t = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d|table|label)\s*>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t).replace("\xa0", " ")
    lines = []
    for raw in t.splitlines():
        cells = [re.sub(r"\s+", " ", c).strip() for c in raw.split("\t")]
        line = " ".join(c for c in cells if c).strip()
        if line:
            lines.append(line)
    return lines


def _html_body(msg: Message) -> str:
    html_part, text_part = "", ""
    for part in (msg.walk() if msg.is_multipart() else [msg]):
        if part.get_content_maintype() == "multipart" or part.get_filename():
            continue
        try:
            payload = part.get_payload(decode=True) or b""
            text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        except Exception:
            continue
        if part.get_content_type() == "text/html" and not html_part:
            html_part = text
        elif part.get_content_type() == "text/plain" and not text_part:
            text_part = text
    return html_part or text_part


def message_meta(msg: Message) -> Dict[str, Any]:
    mid = decode_str(msg.get("Message-ID", "")).strip().strip("<>")
    try:
        rec = parsedate_to_datetime(msg.get("Date")).astimezone(timezone.utc).isoformat()
    except Exception:
        rec = ""
    return {"message_id": mid, "received_at": rec, "subject": decode_str(msg.get("Subject", "")),
            "from": parseaddr(decode_str(msg.get("From", "")))[1].lower()}


def alert_source(from_addr: str, subject: str, body_text: str = "") -> Optional[str]:
    """'tender247' / 'tenderapproach' for a tender alert, None for anything else (their results
    reports, offers and newsletters included)."""
    f = (from_addr or "").lower()
    s = subject or ""
    if re.search(r"result|competitor|participation|did you know|offer|renew", s, re.I):
        return None
    if (f.endswith("@bidsnrfp.com") or "tender247" in f or "tender24x7" in f) and _SUBJ_T247.search(s) and "tender247" in s.lower():
        return "tender247"
    if (f.endswith("@tenderapproach.com") or f == "tapproach24@gmail.com") and _SUBJ_TA.search(s):
        if f.endswith("@tenderapproach.com") or "tenderapproach" in (body_text or "").lower():
            return "tenderapproach"
    return None


# --------------------------------------------------------------------------- values, dates, places

def parse_value(text: str) -> Optional[float]:
    """Rupees from '2.13 Cr', '90.45 Lacs', '2000000.00 (approx.)', 'Rs. 4,50,000'. None for
    '0.00 (approx.)', 'Refer Document' and the like."""
    t = (text or "").lower().replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)", t)
    if not m:
        return None
    n = float(m.group(1))
    if re.search(r"\bcr(ore)?s?\b", t):
        n *= 1e7
    elif re.search(r"\b(lacs?|lakhs?|lkh|l)\b", t):
        n *= 1e5
    return n if n > 0 else None


def parse_date(text: str) -> str:
    """'2027-01-13' from '13-01-2027', '2027-01-13', '13/01/2027', '13-Jan-2027', '' if none."""
    t = (text or "").strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%b-%Y", "%d %b %Y", "%d-%b-%y", "%d %b %y"):
        try:
            return datetime.strptime(t[:11].strip(), fmt).date().isoformat()
        except Exception:
            continue
    m = re.search(r"(\d{4}-\d{2}-\d{2})|(\d{1,2}[-/.]\d{1,2}[-/.]\d{4})", t)
    return parse_date(m.group(0)) if m and m.group(0) != t else ""


_STATE_FIX = {"orissa": "Odisha", "pondicherry": "Puducherry", "uttaranchal": "Uttarakhand"}


def split_place(text: str) -> Tuple[str, str]:
    """('Rourkela', 'Odisha') from 'Rourkela, Orissa, India' or 'Kolkata, West Bengal'."""
    parts = [p.strip() for p in (text or "").split(",") if p.strip()]
    if parts and parts[-1].lower() == "india":
        parts = parts[:-1]
    if not parts:
        return "", ""
    state = parts[-1] if len(parts) >= 2 else ""
    city = parts[0] if len(parts) >= 2 else parts[0]
    state = _STATE_FIX.get(state.lower(), state)
    return city, state


def clean_title(t: str) -> str:
    t = re.sub(r"\s+", " ", t or "").strip()
    t = re.sub(r"\s*\[\s*warranty period:[^\]]*\]+\s*\]*", "", t, flags=re.I).strip(" ]")
    return t


# --------------------------------------------------------------------------- reading an alert

def parse_alert_html(body: str) -> List[Dict[str, Any]]:
    """Every tender row in a Tender247 or TenderApproach alert body."""
    lines = html_to_lines(body)
    starts = [i for i, ln in enumerate(lines) if _ID_LINE.search(ln)]
    out: List[Dict[str, Any]] = []
    for n, s in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(lines)
        chunk = lines[s:end]
        sid = _ID_LINE.search(chunk[0]).group(2)
        rest = chunk[1:]
        d_at = next((i for i, ln in enumerate(rest) if _DATE.match(ln) and i >= 3), None)
        if d_at is None:
            continue
        deadline = parse_date(rest[d_at])
        value_text = rest[d_at - 1]
        place = rest[d_at - 2]
        org = rest[d_at - 3]
        title = clean_title(" ".join(rest[:d_at - 3]))
        if not title:
            continue
        city, state = split_place(place)
        out.append({"source_id": sid, "title": title, "org": org.strip(), "location": place.strip(),
                    "city": city, "state": state, "value_text": value_text.strip(),
                    "value_inr": parse_value(value_text), "deadline": deadline,
                    "corrigendum": bool(re.match(r"\s*corrigendum", title, re.I))})
    # Each row's link (the work's title is the link in both alerts).
    links = _links_by_id(body)
    for t in out:
        t["link"] = links.get(t["source_id"], "")
    return out


def _links_by_id(body: str) -> Dict[str, str]:
    """The first https link after each ID in the HTML, if it comes before the next ID."""
    out: Dict[str, str] = {}
    ids = list(re.finditer(r"(?:T247\s*ID|TAID)\s*:\s*(?:<[^>]+>\s*)*(\d{5,})", body or "", re.I))
    for n, m in enumerate(ids):
        stop = ids[n + 1].start() if n + 1 < len(ids) else len(body)
        seg = body[m.end():stop]
        a = re.search(r'<a\s[^>]*href="(https://[^"]+)"', seg, re.I)
        if a:
            out[m.group(1)] = html.unescape(a.group(1))
    return out


def parse_alert(raw: bytes) -> Optional[Dict[str, Any]]:
    """{source, message_id, received_at, subject, total, tenders: [...]} or None for other mail."""
    msg = emaillib.message_from_bytes(raw)
    meta = message_meta(msg)
    body = _html_body(msg)
    src = alert_source(meta["from"], meta["subject"], body[:4000])
    if not src:
        return None
    tenders = parse_alert_html(body)
    m = (_SUBJ_T247 if src == "tender247" else _SUBJ_TA).search(meta["subject"])
    total = int(m.group(1)) if m else len(tenders)
    for t in tenders:
        t["source"] = src
    return {**meta, "source": src, "total": total, "tenders": tenders}


# --------------------------------------------------------------------------- an exported sheet

_COLS = {
    "source_id": ("t247 id", "taid", "tender id", "tender no", "tender number", "ref no", "reference no", "id"),
    "title": ("tender brief", "tender details", "work description", "description", "title", "work", "item", "brief"),
    "org": ("organization", "organisation", "authority", "department", "buyer", "org"),
    "location": ("location", "place", "city"),
    "state": ("state",),
    "value_text": ("tender value", "estimated cost", "estimated value", "value", "amount", "cost"),
    "emd_text": ("emd", "earnest money"),
    "deadline": ("due date", "closing date", "bid end date", "bid submission end date", "last date", "deadline", "end date"),
    "link": ("link", "url"),
}


def _match_cols(header: List[str]) -> Dict[str, int]:
    h = [re.sub(r"\s+", " ", str(x or "")).strip().lower() for x in header]
    got: Dict[str, int] = {}
    for key, names in _COLS.items():
        for name in names:
            idx = next((i for i, x in enumerate(h) if x == name), None)
            if idx is None:
                idx = next((i for i, x in enumerate(h) if name in x and i not in got.values()), None)
            if idx is not None and idx not in got.values():
                got[key] = idx
                break
    return got


def parse_sheet(filename: str, data: bytes) -> Tuple[List[Dict[str, Any]], str]:
    """Tender rows from an Excel or CSV file the user downloaded from either site. Returns
    (rows, message). Columns are found by their headings, so the order doesn't matter."""
    name = (filename or "").lower()
    rows: List[List[Any]] = []
    if name.endswith((".xlsx", ".xlsm")):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
    elif name.endswith(".csv"):
        text = data.decode("utf-8-sig", errors="replace")
        rows = [r for r in csv.reader(io.StringIO(text))]
    else:
        return [], "Send an Excel (.xlsx) or CSV file."
    # The heading row is the first row with a title-like column in it.
    head_at, cols = None, {}
    for i, r in enumerate(rows[:15]):
        c = _match_cols([str(x) if x is not None else "" for x in r])
        if "title" in c:
            head_at, cols = i, c
            break
    if head_at is None:
        return [], "Couldn't find a column with the tender's work or description in the first rows."
    head_text = " ".join(str(x or "").lower() for x in rows[head_at])
    src = "tender247" if "t247" in head_text else ("tenderapproach" if "taid" in head_text else "upload")
    out = []
    for r in rows[head_at + 1:]:
        get = lambda k: (str(r[cols[k]]).strip() if k in cols and cols[k] < len(r) and r[cols[k]] is not None else "")
        title = clean_title(get("title"))
        if not title:
            continue
        place = get("location")
        city, state = split_place(place)
        if get("state"):
            state = _STATE_FIX.get(get("state").lower(), get("state"))
        dl = r[cols["deadline"]] if "deadline" in cols and cols["deadline"] < len(r) else ""
        deadline = dl.date().isoformat() if isinstance(dl, datetime) else (dl.isoformat() if isinstance(dl, date) else parse_date(str(dl or "")))
        val_raw = r[cols["value_text"]] if "value_text" in cols and cols["value_text"] < len(r) else ""
        value = float(val_raw) if isinstance(val_raw, (int, float)) and val_raw > 0 else parse_value(str(val_raw or ""))
        emd_raw = r[cols["emd_text"]] if "emd_text" in cols and cols["emd_text"] < len(r) else ""
        emd = float(emd_raw) if isinstance(emd_raw, (int, float)) and emd_raw > 0 else parse_value(str(emd_raw or ""))
        sid = get("source_id") or re.sub(r"\W+", "", title.lower())[:40]
        out.append({"source": src if get("source_id") else "upload", "source_id": sid, "title": title, "org": get("org"), "location": place or state,
                    "city": city, "state": state, "value_text": str(val_raw or ""), "value_inr": value,
                    "emd_inr": emd, "deadline": deadline, "link": get("link") if get("link").startswith("https://") else "",
                    "corrigendum": bool(re.match(r"\s*corrigendum", title, re.I))})
    return out, f"{len(out)} tenders read from the file."


# --------------------------------------------------------------------------- does it suit Denplex?

# Work Denplex does: machining and making parts, jigs, fixtures and gauges to drawing,
# laser cutting, fabrication, 3D printed parts (from the machine list and Neel's own description).
_MAKE = [
    (r"\bmachining\b|\bmachined\b", "machining"),
    (r"manufactur(e|ing)\s+(and|&)\s+supply|\bmanufactur(e|ing) of\b", "manufacture and supply"),
    (r"as per (the )?(attached )?(drawing|drg)|\bdrg\.?\s*no|drawing no", "made to drawing"),
    (r"\bjigs?\b|\bfixtures?\b", "jigs and fixtures"),
    (r"inspection gauges?|\bgauges? as per\b|\bgauges? for\b", "gauges"),
    (r"\bfabricat(ion|ed|e)\b", "fabrication"),
    (r"job ?work", "job work"),
    (r"laser cut", "laser cutting"),
    (r"\bcnc\b|\bvmc\b|5[- ]axis|4[- ]axis", "CNC work"),
    (r"\bmoulds?\b|\bmolds?\b|press tools?|\bdies?\b(?! complete)|\btooling\b", "tooling"),
    (r"3d print(ed|ing)? (parts?|components?|prototypes?)|rapid prototyp", "3D printed parts"),
]
_PART_WORDS = r"\b(brackets?|housings?|bush(es)?|shafts?|flanges?|plates?|pins?|couplings?|gears?|spacers?|rollers?|pads?|components?|spare parts)\b"

# Work that isn't Denplex's line even when it mentions machines or CNC.
_NOT = [
    (r"\bamc\b|\bcmc\b|annual maintenance|maintenance (of|contract)|service visit|servicing|\brepair|overhaul|recondition|calibration (of|services)", "maintenance or repair service"),
    (r"supply,?\s*(installation|erection)|installation,?\s*(testing|commissioning)|commissioning of|\bsitc\b|equipments? for|lab(oratory)? equipment|"
     r"(cnc|3d printing) (lathe|milling|turning|printing)?\s*machines?\b|\bmachine (polyjet|fdm)|machinery equipment|purchase of .{0,30}machine", "buying a machine or equipment"),
    (r"\binserts?\b|end ?mills?|\bdrill(s|ing tool)?\b(?! jig)|tool holders?|filament|gloves|grinding wheels?|cutting wheels?|taps and dies|"
     r"saw blades?|carbide tip|\bhss\b|consumable items|\bspares? for m/?s\b|\bmake (individual |original |genuine )?spares?\b|\boem spares?\b|plumb bob|chisel|pla material", "buying tools, spares or consumables"),
    (r"\blab(oratory)?\b|for training", "equipment for a lab or training"),
    (r"\bcivil\b|construction of|road work|building work|painting work|manpower|hiring of|security services|housekeeping|catering|software|computers?|laptops?|furniture",
     "not engineering work"),
]


def classify(title: str, fit_words: Iterable[str] = (), skip_words: Iterable[str] = ()) -> Dict[str, Any]:
    t = (title or "").lower()
    score = 0
    good: List[str] = []
    bad: List[str] = []
    for rx, label in _MAKE:
        if re.search(rx, t):
            score += 3
            good.append(label)
    for w in fit_words:
        w = (w or "").strip().lower()
        if w and w in t:
            score += 3
            good.append(f"your word \"{w}\"")
    if re.search(_PART_WORDS, t):
        score += 1
    strong = {"jigs and fixtures", "gauges", "made to drawing", "manufacture and supply", "job work", "fabrication"}
    parts = bool(re.search(_PART_WORDS, t))
    for rx, label in _NOT:
        if re.search(rx, t):
            # "Supply, installation and commissioning of MS spacers" is still a part to make.
            score -= 2 if (label == "buying a machine or equipment" and parts) else 4
            bad.append(label)
    if re.search(r"\bcastings?\b", t) and not re.search(r"fabricat", t):
        score -= 2
        bad.append("supplying castings")
    for w in skip_words:
        w = (w or "").strip().lower()
        if w and w in t:
            score -= 4
            bad.append(f"your skip word \"{w}\"")
    # Buying inserts "for CNC machining" or gloves "for machining" is not machining work: only the
    # strong signs (a drawing, a fixture, a gauge) count when the buy is tools or consumables.
    if "buying tools, spares or consumables" in bad:
        weak = [g for g in good if g not in strong]
        score -= 3 * len(weak)
        good = [g for g in good if g in strong]
    # A fixture or gauge made to drawing stays ours even when the buyer also wants it installed.
    if strong & set(good) and "buying a machine or equipment" in bad and "buying tools, spares or consumables" not in bad:
        score += 4
    good = list(dict.fromkeys(good))[:4]
    bad = list(dict.fromkeys(bad))[:2]
    return {"score": score, "good": good, "bad": bad}


def _lakh(n: float) -> str:
    if n >= 1e7:
        return f"Rs {n / 1e7:.2f} cr"
    return f"Rs {n / 1e5:.1f} lakh" if n >= 1e5 else f"Rs {n:,.0f}"


DEFAULT_PROFILE: Dict[str, Any] = {
    "turnover_lakh": None,        # average yearly turnover, last 3 years (Neel fills it in)
    "turnover_pct": 30,           # buyers often ask turnover of about 30% of the tender's value
    "max_value_lakh": None,       # don't show bigger jobs as good fits
    "min_value_lakh": None,       # hide jobs smaller than this
    "max_emd_lakh": None,         # the most EMD Denplex will deposit (checked on imported sheets)
    "msme": None,                 # Udyam registered (MSEs are usually exempt from EMD in central tenders)
    "gem_seller": None, "ireps_vendor": None,
    "home_state": "Gujarat",
    "preferred_states": [],       # empty = all of India
    "min_days_left": 3,
    "fit_words": [], "skip_words": [],
}


def merge_profile(p: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    out = dict(DEFAULT_PROFILE)
    for k, v in (p or {}).items():
        if k in out:
            out[k] = v
    return out


def match(t: Dict[str, Any], profile: Optional[Dict[str, Any]] = None, today: Optional[date] = None) -> Dict[str, Any]:
    """{verdict: fit|maybe|no|closed, score, reasons: [plain sentences], checks: [what to read in the
    document], days_left}"""
    p = merge_profile(profile)
    today = today or datetime.now(timezone.utc).date()
    c = classify(t.get("title", ""), p.get("fit_words") or [], p.get("skip_words") or [])
    reasons: List[str] = []
    checks: List[str] = []
    if c["good"]:
        reasons.append("Our kind of work: " + ", ".join(c["good"]) + ".")
    if c["bad"]:
        reasons.append("Looks like " + " and ".join(c["bad"]) + ".")
    score = c["score"]
    verdict = "fit" if score >= 3 else ("maybe" if score >= 1 else "no")

    def down(v: str) -> None:
        nonlocal verdict
        order = ["fit", "maybe", "no"]
        if order.index(v) > order.index(verdict):
            verdict = v

    days_left = None
    if t.get("deadline"):
        try:
            days_left = (date.fromisoformat(t["deadline"]) - today).days
        except Exception:
            days_left = None
    value = t.get("value_inr")
    if value:
        if p.get("turnover_lakh"):
            need = value * float(p.get("turnover_pct") or 30) / 100
            have = float(p["turnover_lakh"]) * 1e5
            if have < need:
                reasons.append(f"Value {_lakh(value)}. Buyers often ask turnover of about {int(p.get('turnover_pct') or 30)}% "
                               f"of the value ({_lakh(need)}), and yours is {_lakh(have)}.")
                down("maybe")
        if p.get("max_value_lakh") and value > float(p["max_value_lakh"]) * 1e5:
            reasons.append(f"Bigger than the {_lakh(float(p['max_value_lakh']) * 1e5)} limit you set.")
            down("maybe")
        if p.get("min_value_lakh") and value < float(p["min_value_lakh"]) * 1e5:
            reasons.append(f"Smaller than the {_lakh(float(p['min_value_lakh']) * 1e5)} you set as the least worth bidding.")
            down("no")
    else:
        checks.append("The alert gives no value. Read it in the tender document.")
    emd = t.get("emd_inr")
    if emd and p.get("max_emd_lakh") and emd > float(p["max_emd_lakh"]) * 1e5 and not p.get("msme"):
        reasons.append(f"EMD {_lakh(emd)} is more than the {_lakh(float(p['max_emd_lakh']) * 1e5)} you set.")
        down("maybe")
    state = (t.get("state") or "").strip()
    prefs = [s.strip().lower() for s in (p.get("preferred_states") or []) if s and s.strip()]
    if state and prefs and state.lower() not in prefs:
        reasons.append(f"In {state}, outside the states you picked.")
        down("maybe")
    elif state and p.get("home_state") and state.lower() == str(p["home_state"]).lower() and verdict != "no":
        reasons.append(f"In {state}, close to home.")
    org = (t.get("org") or "").lower()
    if "railway" in org or "rdso" in (t.get("title") or "").lower():
        checks.append("Railway tenders are on IREPS" + ("." if p.get("ireps_vendor") else ", which needs IREPS vendor registration."))
    if re.search(r"\bmake\s*:|approved make|accepted make", (t.get("title") or "").lower()):
        checks.append("The buyer names approved makes. Check whether a new maker can quote.")
    if p.get("msme") and verdict != "no":
        checks.append("As a registered MSE you're usually exempt from EMD. Confirm in the document.")
    checks.append("Read the document for turnover, past similar orders and EMD.")
    if t.get("corrigendum"):
        reasons.append("Corrigendum: the buyer changed a date or a term.")
    if days_left is not None:
        if days_left < 0:
            verdict = "closed"
        elif days_left < int(p.get("min_days_left") or 0):
            reasons.append(f"Only {days_left} day{'s' if days_left != 1 else ''} left to bid.")
            down("maybe")
    return {"verdict": verdict, "score": score, "reasons": reasons, "checks": checks, "days_left": days_left}
