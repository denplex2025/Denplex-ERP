"""Parse a Denplex quotation .docx into structured data.

Why this is a separate module: it is pure (no DB, no network, no FastAPI), so it can be
unit-tested against real document shapes. The whole value of the Drive sync is that the
numbers it reads are right, and that is only true if the parser is tested.

Design rule that matters most: THIS MODULE NEVER SILENTLY CORRECTS A DOCUMENT.
Where the quotation's own stated total disagrees with the sum of its lines, both figures
are returned and a warning is raised. A parser that quietly "fixes" a total would have
hidden the two real errors found in the 26-27 folder:

  * 086-2627 Bosch: footer said "Total Fixtures 47" while the qty column summed to 55.
  * 083-2627 Bosch R01: footer said 17,37,280 while the line totals summed to 17,88,580.

Observed variation across the real folder, all of which is handled here:

  columns      6-col (Sr | Description | Photo | Fixture | Rate | Total)
               5-col (Sr | Description | Qty | Rate | Total)          <- no Photo column
  qty header   "Fixture" | "Qty" | "Qty." | "Nos"
  count row    "Total Fixtures" | "Total Gauges"
  subtotal row "Total Value" | "Sub Total" | "Subtotal"
  amounts      "16,85,080/-"  Indian lakh grouping + trailing /-
               "Rs 62,500/-"  currency prefix
               "6,200"        bare, no /-
               "28.650/-"     dot typed where a comma belongs (real typo in 087)
  zero rows    qty 0 with "N/A - Part of the assembly of item no. 11368344" in the
               rate/total cells. These carry no money but ARE real scope lines.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------- number parsing

# Marks a Quotation record the Drive sync owns. A re-sync may update these; it must never
# touch a quotation someone typed into the ERP (source "").
QUOTE_SOURCE_DRIVE = "drive"

_CUR_NOISE = re.compile(r"(?:₹|rs\.?|inr)", re.I)
_TRAILING = re.compile(r"/\s*-\s*$")


def inr(n: float) -> str:
    """Indian digit grouping: 1788580 -> '17,88,580'.

    Every figure in a warning is read by someone comparing it against a Word document
    that uses lakh grouping. Python's own ',' format gives '1,788,580', which forces the
    reader to re-count digits to see whether it matches -- so it is not used here.
    """
    neg = n < 0
    whole = int(round(abs(n)))
    s = str(whole)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts + [tail])
    return ("-" if neg else "") + s


def inr_signed(n: float) -> str:
    """'+51,300' / '-51,300' -- for stating the size and direction of a gap."""
    return ("+" if n >= 0 else "-") + inr(abs(n))


def parse_amount(raw: Any) -> Tuple[Optional[float], Optional[str]]:
    """Return (value, warning). value is None when the cell holds no figure.

    Indian grouping ("16,85,080") is irregular — 2,2,...,3 — so commas are simply
    stripped rather than validated as thousands separators.
    """
    if raw is None:
        return None, None
    s = str(raw).strip()
    if not s:
        return None, None
    s = _CUR_NOISE.sub("", s).strip()
    s = _TRAILING.sub("", s).strip()
    s = s.replace(" ", " ").strip()
    if not s:
        return None, None

    # A rate/total cell that opens with "N/A" carries no figure, however much prose
    # follows it. In the real documents these read:
    #     "N/APart of the assembly of Item No. 11368344"
    #     "N/AMight be a part of the 11368359/11368361"
    # Note there is no space after "N/A" -- Word's cell line break is lost on extract.
    # A \b-anchored guard does NOT fire there ("A" to "P" is not a word boundary), and
    # the fallthrough then matched the ITEM CODE as a rupee value, inventing a rate of
    # 1,13,68,344. So the test is a prefix test on the whitespace-stripped cell, which
    # is safe because a genuine figure cell never begins with these letters.
    compact = re.sub(r"\s+", "", s).lower()
    if compact.startswith("n/a") or compact.startswith("na/") or compact in ("na", "nil", "-", "--"):
        return None, None

    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()").strip()

    warn = None
    has_comma = "," in s
    s_nc = s.replace(",", "")

    # A dot followed by exactly three digits, with no comma anywhere, is a comma typed
    # as a full stop ("28.650" meaning 28,650). Every figure in these quotations is whole
    # rupees, so a real 3-decimal paisa value does not occur. Flag it rather than guess
    # silently -- a human has to confirm which was meant.
    if not has_comma and re.fullmatch(r"\d{1,3}\.\d{3}", s_nc):
        warn = (f"'{str(raw).strip()}' reads as a decimal but looks like a comma typed as "
                f"a full stop; taken as {s_nc.replace('.', ',')}")
        s_nc = s_nc.replace(".", "")

    m = re.search(r"-?\d+(?:\.\d+)?", s_nc)
    if not m:
        return None, None
    try:
        val = float(m.group(0))
    except ValueError:
        return None, None
    return (-val if neg else val), warn


def parse_qty(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    m = re.search(r"\d+(?:\.\d+)?", s.replace(",", ""))
    return float(m.group(0)) if m else None


# ---------------------------------------------------------------- header fields

# "Qtn. No. : 083/2627", "Qtn No: 083/2627", "Quotation No. 086/2627"
_QTN = re.compile(r"q(?:uo)?t(?:n|ation)?\.?\s*n[o0]\.?\s*[:\-]?\s*([0-9]{1,4}\s*[a-z]?\s*/\s*[0-9]{3,4})", re.I)
# "Date: 25-11-2026"  /  "Date : 25/11/2026"
_DATE = re.compile(r"date\s*[:\-]?\s*([0-3]?\d[-/][01]?\d[-/](?:20)?\d{2})", re.I)
_SCOPE = re.compile(r"^\s*(?:scope of supply|quotation for|subject)\s*[–\-:]?\s+(.+)$", re.I)
_CONTACT = re.compile(r"^\s*(m/?s\.?|mr\.?|mrs\.?|ms\.?|shri)\s*(.+)$", re.I)

_PART_NO = re.compile(r"part\s*(?:no|number)\.?\s*[:\-]?\s*([A-Za-z0-9][A-Za-z0-9\-/ ]{2,30}?)(?=\s*(?:item|$|\n))", re.I)
_ITEM_CODE = re.compile(r"item\s*code\.?\s*[:\-]?\s*([A-Za-z0-9][A-Za-z0-9\-/]{2,30})", re.I)


def normalise_qtn_no(raw: str) -> str:
    """'083 / 2627' -> '083/2627';  '86/2627' -> '086/2627' (3-digit serial)."""
    s = re.sub(r"\s+", "", raw or "")
    m = re.fullmatch(r"(\d{1,4})([a-zA-Z]?)/(\d{3,4})", s)
    if not m:
        return s.upper()
    serial, rev, fy = m.group(1), m.group(2), m.group(3)
    return f"{serial.zfill(3)}{rev.upper()}/{fy}"


def iso_date(raw: str) -> str:
    """dd-mm-yyyy (the format every Denplex quotation uses) -> yyyy-mm-dd."""
    s = (raw or "").strip().replace("/", "-")
    m = re.fullmatch(r"([0-3]?\d)-([01]?\d)-((?:20)?\d{2})", s)
    if not m:
        return ""
    d, mo, y = m.groups()
    if len(y) == 2:
        y = "20" + y
    return f"{y}-{int(mo):02d}-{int(d):02d}"


def split_description(cell: str) -> Dict[str, str]:
    """Pull Part No / Item Code out of the description cell.

    These are what let a quotation line be matched to an invoice line later, so they are
    worth extracting rather than leaving buried in free text.
    """
    txt = re.sub(r"[ \t]*\n[ \t]*", "\n", (cell or "").strip())
    part = _PART_NO.search(txt)
    item = _ITEM_CODE.search(txt)
    desc = txt
    for m in (part, item):
        if m:
            desc = desc.replace(m.group(0), " ")
    desc = re.sub(r"\s*\n\s*", " ", desc)
    desc = re.sub(r"\s{2,}", " ", desc).strip(" -–:,")
    return {
        "description": desc,
        "part_no": (part.group(1).strip() if part else ""),
        "item_code": (item.group(1).strip() if item else ""),
    }


# ---------------------------------------------------------------- table reading

_QTY_HEADERS = ("fixture", "fixtures", "qty", "qty.", "quantity", "nos", "no's", "set")
_RATE_HEADERS = ("rate",)
_TOTAL_HEADERS = ("total", "amount", "value")
_DESC_HEADERS = ("description", "engineering description", "particulars", "item")

_COUNT_ROW = re.compile(r"^total\s+(fixtures?|gauges?|items?|jigs?|nos)\b", re.I)
_SUBTOTAL_ROW = re.compile(r"^(total\s+value|sub\s*-?\s*total|subtotal|basic\s+value|taxable\s+value)\b", re.I)
_GST_ROW = re.compile(r"^(gst|igst|cgst|sgst|tax)\b", re.I)
_GRAND_ROW = re.compile(r"^grand\s*total\b", re.I)


def _find_columns(header_cells: List[str]) -> Optional[Dict[str, int]]:
    """Map a header row to column indices. Returns None if it is not a line-item header."""
    low = [re.sub(r"\s+", " ", (c or "").strip().lower()) for c in header_cells]
    col: Dict[str, int] = {}
    for i, h in enumerate(low):
        base = re.sub(r"\(.*?\)", "", h).strip()  # "Rate (INR)" -> "rate"
        if "desc" in base or base in _DESC_HEADERS:
            col.setdefault("desc", i)
        elif base in _QTY_HEADERS:
            col.setdefault("qty", i)
        elif base in _RATE_HEADERS or base.startswith("rate"):
            col.setdefault("rate", i)
        elif base in _TOTAL_HEADERS or base.startswith("total"):
            col.setdefault("total", i)
    # A line-item table needs at least a rate and a total; qty may be implied as 1.
    if "rate" in col and "total" in col:
        return col
    return None


def parse_quote_tables(tables: List[List[List[str]]]) -> Dict[str, Any]:
    """tables: list of tables, each a list of rows, each a list of cell strings."""
    lines: List[Dict[str, Any]] = []
    warnings: List[str] = []
    stated: Dict[str, Optional[float]] = {
        "count": None, "subtotal": None, "gst": None, "grand": None}
    gst_rate_pct: Optional[float] = None

    for tbl in tables:
        col = None
        for row in tbl:
            cells = [(c or "").strip() for c in row]
            if not any(cells):
                continue
            joined = re.sub(r"\s+", " ", " ".join(cells)).strip()

            # Footer rows carry a label in the first non-empty cell and the figure in
            # whichever later cell is populated.
            label = next((c for c in cells if c), "")
            tail = [c for c in cells[1:] if c]
            figure = tail[-1] if tail else ""

            if _COUNT_ROW.match(label):
                v = parse_qty(figure)
                if v is not None:
                    stated["count"] = v
                continue
            if _GRAND_ROW.match(label):
                v, w = parse_amount(figure)
                if v is not None:
                    stated["grand"] = v
                if w:
                    warnings.append(f"Grand total: {w}")
                continue
            if _SUBTOTAL_ROW.match(label):
                v, w = parse_amount(figure)
                if v is not None:
                    stated["subtotal"] = v
                if w:
                    warnings.append(f"Subtotal: {w}")
                continue
            if _GST_ROW.match(label):
                v, w = parse_amount(figure)
                if v is not None:
                    stated["gst"] = v
                if w:
                    warnings.append(f"GST: {w}")
                pct = re.search(r"@\s*([\d.]+)\s*%", label)
                if pct:
                    try:
                        gst_rate_pct = float(pct.group(1))
                    except ValueError:
                        pass
                continue

            maybe = _find_columns(cells)
            if maybe:
                col = maybe
                continue
            if not col:
                continue

            def cell(key: str) -> str:
                i = col.get(key, -1)
                return cells[i] if 0 <= i < len(cells) else ""

            rate, rw = parse_amount(cell("rate"))
            total, tw = parse_amount(cell("total"))
            qty = parse_qty(cell("qty")) if "qty" in col else None
            desc_raw = cell("desc")

            # A row with no money and no description is a layout artefact, not a line.
            if rate is None and total is None and not desc_raw.strip():
                continue
            # Skip a row that is only a stray serial number.
            if rate is None and total is None and re.fullmatch(r"\d{1,3}\)?", desc_raw.strip()):
                continue

            parts = split_description(desc_raw)
            if not parts["description"] and rate is None and total is None:
                continue

            for w in (rw, tw):
                if w:
                    warnings.append(f"{parts['description'][:40] or 'line'}: {w}")

            line = {
                "description": parts["description"],
                "part_no": parts["part_no"],
                "item_code": parts["item_code"],
                "qty": qty if qty is not None else (1.0 if rate is not None else 0.0),
                "rate": rate or 0.0,
                "line_total": total if total is not None else 0.0,
                "priced": rate is not None and (rate or 0) > 0,
            }
            # Extension check, per line. A mismatch here is a different and worse fault
            # than a wrong footer, so it is reported per line.
            if line["priced"]:
                expect = round(line["qty"] * line["rate"], 2)
                if total is not None and abs(expect - total) > 1.0:
                    warnings.append(
                        f"{line['description'][:40]}: {line['qty']:g} x {inr(line['rate'])} "
                        f"= {inr(expect)} but line shows {inr(total)}")
            lines.append(line)

    priced = [l for l in lines if l["priced"]]
    computed_subtotal = round(sum(l["line_total"] for l in priced), 2)
    computed_count = sum(l["qty"] for l in priced)

    # The checks that catch what Word cannot.
    if stated["subtotal"] is not None and abs(stated["subtotal"] - computed_subtotal) > 1.0:
        warnings.append(
            f"stated subtotal {inr(stated['subtotal'])} but lines sum to "
            f"{inr(computed_subtotal)} (off by {inr_signed(computed_subtotal - stated['subtotal'])})")
    if stated["count"] is not None and abs(stated["count"] - computed_count) > 0.01:
        warnings.append(
            f"stated count {stated['count']:g} but qty column sums to {computed_count:g}")
    if stated["subtotal"] is not None and stated["gst"] is not None and stated["grand"] is not None:
        if abs((stated["subtotal"] + stated["gst"]) - stated["grand"]) > 1.0:
            warnings.append(
                f"subtotal {inr(stated['subtotal'])} + GST {inr(stated['gst'])} "
                f"does not equal grand total {inr(stated['grand'])}")

    return {
        "lines": lines,
        "stated_count": stated["count"],
        "stated_subtotal": stated["subtotal"],
        "stated_gst": stated["gst"],
        "stated_grand_total": stated["grand"],
        "computed_subtotal": computed_subtotal,
        "computed_count": computed_count,
        "gst_rate_pct": gst_rate_pct,
        "warnings": warnings,
    }


# ---------------------------------------------------------------- Drive filenames

# "086-2627 Bosch Quotation", "086a-2627 Bosch Quotation", "083-2627 Bosch Quotation R01"
_FNAME = re.compile(
    r"^(?P<serial>\d{1,4})(?P<rev>[a-z])?\s*-\s*(?P<fy>\d{4})\s+"
    r"(?P<customer>.+?)\s+quotation"
    r"(?:\s*[-_]?\s*(?:r|rev)\.?\s*(?P<r>\d{1,2}))?\s*$", re.I)


def parse_quote_filename(name: str) -> Optional[Dict[str, Any]]:
    """Pull the quote key out of a Drive filename, or None if it is not a quotation.

    Returns revision ordering so the newest file for a quote can be chosen:
      "083-2627 Bosch Quotation"      -> serial 083, rev "",  r 0   (rev_rank 0)
      "083-2627 Bosch Quotation R01"  -> serial 083, rev "",  r 1   (rev_rank 1)
      "086a-2627 Bosch Quotation"     -> serial 086, rev "a", r 0   (rev_rank 100)

    A letter suffix on the serial ("086a") and an "R01" suffix are two different habits
    in the same folder for the same thing -- a later version. Letter revisions rank above
    R-numbers because in this folder they were used for the later reissue.
    """
    stem = re.sub(r"\.(docx?|pdf)$", "", (name or "").strip(), flags=re.I)

    # Word writes a lock file alongside an open document: "~$9-2627 Powerstatic
    # Quotation.docx", 162 bytes. It parses as a plausible quote name and must not.
    if stem.startswith("~$") or stem.startswith("."):
        return None

    m = _FNAME.match(stem)
    if not m:
        return None
    serial = m.group("serial").zfill(3)
    rev = (m.group("rev") or "").lower()
    rnum = int(m.group("r") or 0)
    customer = re.sub(r"\s{2,}", " ", m.group("customer")).strip(" -–_")
    if not customer:
        return None
    return {
        "serial": serial,
        "fy": m.group("fy"),
        "rev": rev,
        "r_num": rnum,
        "customer_hint": customer,
        "file_qtn_no": f"{serial}{rev.upper()}/{m.group('fy')}",
        # Sort key for "which file is the latest for this quote number".
        "rev_rank": (100 + (ord(rev) - 96)) if rev else rnum,
    }


def group_quote_files(files: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Group Drive files into one entry per quote serial.

    Each quote normally exists twice -- a .docx (the editable source, reliable to parse)
    and a .pdf (what the customer received). The .docx is parsed; the .pdf is kept for
    viewing. Revisions collapse onto the same serial, newest wins, and every file seen is
    retained so the UI can show the history.

    `files` items need: id, name, mimeType (or an extension in name), modifiedTime.
    """
    out: Dict[str, Dict[str, Any]] = {}
    for f in files:
        meta = parse_quote_filename(f.get("name", ""))
        if not meta:
            continue
        key = f"{meta['serial']}/{meta['fy']}"
        ext = (re.search(r"\.(docx?|pdf)$", f.get("name", ""), re.I) or [None, ""])[1].lower()
        rec = out.setdefault(key, {
            "serial": meta["serial"], "fy": meta["fy"],
            "customer_hint": meta["customer_hint"],
            "docx": None, "pdf": None, "all_files": [], "max_rev_rank": -1,
        })
        entry = {**f, **meta, "ext": ext}
        rec["all_files"].append(entry)
        # Keep the highest-ranked revision per extension.
        slot = "docx" if ext in ("docx", "doc") else ("pdf" if ext == "pdf" else None)
        if slot:
            cur = rec[slot]
            if cur is None or meta["rev_rank"] > cur["rev_rank"] or (
                    meta["rev_rank"] == cur["rev_rank"]
                    and (f.get("modifiedTime") or "") > (cur.get("modifiedTime") or "")):
                rec[slot] = entry
        if meta["rev_rank"] > rec["max_rev_rank"]:
            rec["max_rev_rank"] = meta["rev_rank"]
            rec["customer_hint"] = meta["customer_hint"]
    for rec in out.values():
        rec["all_files"].sort(key=lambda e: (e["rev_rank"], e.get("modifiedTime") or ""))
    return out


# ---------------------------------------------------------------- docx extraction

def extract_docx(data: bytes) -> Tuple[List[str], List[List[List[str]]]]:
    """(paragraphs, tables) from .docx bytes, in document order within each kind.

    Denplex quotations put the header fields (Qtn No, date, customer) in BOTH loose
    paragraphs and, in some revisions, inside a layout table at the top. So table cell
    text is appended to the paragraph list too -- otherwise the header parse misses
    whichever variant the document used.
    """
    import io
    from docx import Document  # python-docx, already in requirements

    doc = Document(io.BytesIO(data))

    tables: List[List[List[str]]] = []
    for t in doc.tables:
        rows: List[List[str]] = []
        for row in t.rows:
            cells = []
            for c in row.cells:
                # Join a cell's paragraphs with \n: Part No / Item Code sit on separate
                # lines inside one description cell and split_description needs them apart.
                cells.append("\n".join(p.text for p in c.paragraphs).strip())
            rows.append(cells)
        tables.append(rows)

    paras = [p.text for p in doc.paragraphs]
    for rows in tables[:2]:          # header/letterhead tables only
        for row in rows:
            for cell in row:
                if cell and len(cell) < 200:
                    paras.extend(cell.split("\n"))
    return paras, tables


def parse_quote_header(paragraphs: List[str]) -> Dict[str, str]:
    """Qtn No, date, customer, contact person and scope line from the body paragraphs.

    The customer name is the tricky one: it has no label. In every Denplex quotation it is
    the line that follows the "Mr./Ms. <contact>" line, so it is taken positionally and
    sanity-checked rather than pattern-matched.
    """
    out = {"qtn_no": "", "date": "", "customer_name": "", "contact_person": "", "scope": ""}
    contact_at = -1
    for i, p in enumerate(paragraphs[:40]):
        txt = re.sub(r"\s+", " ", (p or "").strip())
        if not txt:
            continue
        if not out["qtn_no"]:
            m = _QTN.search(txt)
            if m:
                out["qtn_no"] = normalise_qtn_no(m.group(1))
        if not out["date"]:
            m = _DATE.search(txt)
            if m:
                out["date"] = iso_date(m.group(1))
        if not out["scope"]:
            m = _SCOPE.match(txt)
            if m:
                out["scope"] = m.group(1).strip()
        if contact_at < 0:
            # The contact line often shares a paragraph with "Qtn. No. : ...".
            head = _QTN.sub("", txt).strip(" \t|")
            m = _CONTACT.match(head)
            if m and len(head) < 60:
                out["contact_person"] = re.sub(r"\s+", " ", f"{m.group(1).rstrip('.')} {m.group(2)}").strip()
                contact_at = i

    # Customer name: first substantive line after the contact, skipping the "To," label.
    if contact_at >= 0:
        for p in paragraphs[contact_at + 1: contact_at + 5]:
            cand = re.sub(r"\s+", " ", (p or "").strip())
            cand = _QTN.sub("", cand).strip(" \t|,")
            if not cand or re.fullmatch(r"to,?|date.*", cand, re.I):
                continue
            if _SCOPE.match(cand) or _DATE.search(cand):
                break
            if 3 < len(cand) < 120:
                out["customer_name"] = cand
                break
    return out


def quote_doc_from_parse(header: Dict[str, str], parsed: Dict[str, Any],
                          grp: Dict[str, Any], gst_default: float = 18.0) -> Dict[str, Any]:
    """Shape one parsed document into a Quotation dict. Pure — no DB, no network."""
    gst_rate = parsed.get("gst_rate_pct") or gst_default
    lines = [{
        "description": l["description"],
        "qty": l["qty"],
        "rate": l["rate"],
        "gst_rate": gst_rate,
        "part_no": l["part_no"],
        "item_code": l["item_code"],
        "priced": l["priced"],
    } for l in parsed["lines"]]

    subtotal = parsed["stated_subtotal"]
    if subtotal is None:
        subtotal = parsed["computed_subtotal"]
    gst_total = parsed["stated_gst"]
    if gst_total is None:
        gst_total = round(subtotal * gst_rate / 100.0, 2)
    total = parsed["stated_grand_total"]
    if total is None:
        total = round(subtotal + gst_total, 2)

    docx = grp.get("docx") or {}
    pdf = grp.get("pdf") or {}
    return {
        "code": header["qtn_no"],
        "date": header["date"],
        "customer_name": header["customer_name"] or grp.get("customer_hint", ""),
        "contact_person": header["contact_person"],
        "scope": header["scope"],
        "lines": lines,
        "subtotal": round(float(subtotal or 0), 2),
        "gst_total": round(float(gst_total or 0), 2),
        # The document's own grand total, deliberately: it is the figure the customer holds
        # and will raise a purchase order against, even when it disagrees with the lines.
        "total": round(float(total or 0), 2),
        "stated_subtotal": parsed["stated_subtotal"],
        "stated_count": parsed["stated_count"],
        "computed_subtotal": parsed["computed_subtotal"],
        "computed_count": parsed["computed_count"],
        "import_warnings": list(parsed["warnings"]),
        "source": QUOTE_SOURCE_DRIVE,
        "drive_file_id": docx.get("id", ""),
        "drive_pdf_id": pdf.get("id", ""),
        "drive_view_url": pdf.get("webViewLink") or docx.get("webViewLink") or "",
        "drive_file_name": docx.get("name") or pdf.get("name") or "",
        "drive_modified": docx.get("modifiedTime") or pdf.get("modifiedTime") or "",
    }
