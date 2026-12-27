"""Selectable layouts for every PDF the ERP makes (Settings > PDF layouts).

Two families:

* Trade documents (invoice, quotation, orders, challans, bills, credit note, proforma). They all
  arrive as the same arguments server._build_doc_pdf takes, are turned into one plain structure by
  prepare(), and are then drawn by one of six layouts. The structure is the contract: a layout only
  arranges it, so every layout prints the same fields and the same figures.
* Reports (statements, P&L, balance sheet, QC report, NCR, CAPA, ISO documents, registers, fixture
  brief). Each has a small *_model() function that turns its data into blocks, drawn in one of five
  page styles.

"classic" is today's output. It is NOT drawn here: server.py keeps its original builders for it, so
choosing nothing changes nothing.

Pure module: no database, no network, no settings lookups. server.py passes everything in.
"""
import base64
import html
import io
from datetime import datetime
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional, Tuple

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Flowable, Frame, Image, KeepTogether,
                                PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle)

# ---------------------------------------------------------------- catalogue
CLASSIC = "classic"
LAYOUTS: Dict[str, Dict[str, str]] = {
    CLASSIC: {"name": "Current", "about": "What the ERP prints today. Nothing changes."},
    "ledger": {"name": "Ruled ledger", "about": "Every field in its own ruled box, no colour. Reads well as a photocopy or on a mono printer."},
    "letterhead": {"name": "Denplex letterhead", "about": "Your 2026 letterhead at the top and foot of every page."},
    "clean": {"name": "Open", "about": "White space and thin lines. Address for a window envelope, details on the right, company facts at the foot."},
    "summary": {"name": "Amount first", "about": "Total, due date and number in a strip at the top, payment details beside the total."},
    "sidepanel": {"name": "Side panel", "about": "Company, party and bank details in a tinted panel on the left, items on the right."},
    "compact": {"name": "Long list", "about": "Small rows and tight margins, so 40 or more items fit on the first page."},
}
_TRADE = [CLASSIC, "ledger", "letterhead", "clean", "summary", "sidepanel", "compact"]
_MONEY = [CLASSIC, "letterhead", "clean", "ledger", "summary"]
_FORM = [CLASSIC, "letterhead", "clean", "ledger"]

DOC_TYPES: List[Dict[str, Any]] = [
    {"key": "invoice", "label": "Tax invoice", "group": "Sales", "layouts": _TRADE, "also": "Also used for bills of supply and export invoices."},
    {"key": "quotation", "label": "Quotation", "group": "Sales", "layouts": _TRADE},
    {"key": "proforma", "label": "Proforma invoice", "group": "Sales", "layouts": _TRADE},
    {"key": "sale_order", "label": "Sale order", "group": "Sales", "layouts": _TRADE},
    {"key": "delivery_challan", "label": "Delivery challan", "group": "Sales", "layouts": _TRADE},
    {"key": "credit_note", "label": "Credit note", "group": "Sales", "layouts": _TRADE},
    {"key": "purchase_order", "label": "Purchase order", "group": "Purchase", "layouts": _TRADE},
    {"key": "vendor_bill", "label": "Purchase bill", "group": "Purchase", "layouts": _TRADE},
    {"key": "job_work_out", "label": "Job work challan", "group": "Purchase", "layouts": _TRADE},
    {"key": "party_statement", "label": "Party statement", "group": "Accounts", "layouts": _MONEY},
    {"key": "pnl", "label": "Profit and loss", "group": "Accounts", "layouts": _MONEY},
    {"key": "balance_sheet", "label": "Balance sheet", "group": "Accounts", "layouts": _MONEY},
    {"key": "qc_report", "label": "QC inspection report", "group": "Quality", "layouts": _FORM},
    {"key": "ncr", "label": "Non-conformance report", "group": "Quality", "layouts": _FORM},
    {"key": "capa", "label": "Corrective action (CAPA)", "group": "Quality", "layouts": _FORM},
    {"key": "iso_document", "label": "ISO document", "group": "Quality", "layouts": _FORM},
    {"key": "register", "label": "Register export", "group": "Quality", "layouts": _FORM},
    {"key": "fixture_brief", "label": "Fixture concept brief", "group": "Design", "layouts": _FORM},
]
_BY_KEY = {d["key"]: d for d in DOC_TYPES}
TRADE_KEYS = [d["key"] for d in DOC_TYPES if d["layouts"] is _TRADE]


def valid_layout(doc_type: str, layout: Optional[str]) -> str:
    """The layout to use, falling back to today's whenever the stored value isn't one we know."""
    d = _BY_KEY.get(doc_type)
    return layout if d and layout in d["layouts"] else CLASSIC


# ---------------------------------------------------------------- small helpers
RED = colors.HexColor("#CC0000")          # the letterhead's red
INK = colors.HexColor("#0A0A0A")
CHAR = colors.HexColor("#1A1A1A")         # the letterhead's black
SOFT = colors.HexColor("#3F4754")         # small labels only, never data
RULE = colors.HexColor("#C9CED6")
PW, PH = A4


def _esc(s: Any) -> str:
    return html.escape("" if s is None else str(s), quote=False).replace("\r", "").replace("\n", "<br/>")


def _f(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _money(v: float) -> str:
    return f"{v:,.2f}"


def _rs(v: float) -> str:
    return f"₹ {v:,.2f}"


def _short(s: str, n=60) -> str:
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + "…"


def _tint(c, amount: float):
    """Mix a colour with white. amount 0 = the colour, 1 = white."""
    return colors.Color(*[x + (1 - x) * amount for x in (c.red, c.green, c.blue)])


def _on(c):
    """Black or white text, whichever reads on this fill."""
    return colors.white if 0.299 * c.red + 0.587 * c.green + 0.114 * c.blue < 0.6 else INK


def _hex(v: Any, default):
    try:
        if isinstance(v, str) and v.strip().startswith("#") and len(v.strip()) in (4, 7):
            return colors.HexColor(v.strip())
    except Exception:
        pass
    return default


def fmt_date(s: Any) -> str:
    raw = str(s or "").strip()
    for cand in dict.fromkeys([raw, raw[:10]]):
        for f in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d %b %Y", "%d-%b-%Y", "%d %B %Y"):
            try:
                return datetime.strptime(cand, f).strftime("%d-%m-%Y")
            except ValueError:
                continue
    return raw


def _clamp(v, lo, hi, default):
    v = _f(v)
    return max(lo, min(hi, v)) if v > 0 else default


def _b64img(data: Any, w: float, h: float) -> Optional[Image]:
    """A flowable from a base64/data-URI picture, kept in proportion inside w x h. None if unusable."""
    if not data:
        return None
    try:
        s = data.split(",", 1)[1] if isinstance(data, str) and data.startswith("data:") else data
        return Image(io.BytesIO(base64.b64decode(s)), width=w, height=h, kind="proportional")
    except Exception:
        return None


class Kit:
    """Fonts, colours and text styles for one document."""

    def __init__(self, fonts: Tuple[str, str], ink=INK, head=INK, accent=RED):
        self.r, self.b = fonts
        self.ink, self.head, self.accent = ink, head, accent
        self._styles: Dict[tuple, ParagraphStyle] = {}

    def style(self, size=8.0, bold=False, color=None, align=0, lead=None, before=0, after=0, left=0) -> ParagraphStyle:
        color = color or self.ink
        key = (size, bold, color.rgb() if hasattr(color, "rgb") else str(color), align, lead, before, after, left)
        if key not in self._styles:
            self._styles[key] = ParagraphStyle(
                f"k{len(self._styles)}", fontName=self.b if bold else self.r, fontSize=size,
                leading=lead or size * 1.28, textColor=color, alignment=align,
                spaceBefore=before, spaceAfter=after, leftIndent=left)
        return self._styles[key]

    def p(self, text: Any, size=8.0, **kw) -> Paragraph:
        """A paragraph of plain text: anything that looks like markup is printed, not obeyed."""
        return Paragraph(_esc(text), self.style(size, **kw))

    def raw(self, markup: str, size=8.0, **kw) -> Paragraph:
        """A paragraph whose markup is ours (or already sanitised)."""
        return Paragraph(markup, self.style(size, **kw))

    def w(self, text: str, size: float, bold=False) -> float:
        return stringWidth(text, self.b if bold else self.r, size)

    def B(self, text: Any) -> str:
        return f'<font name="{self.b}">{_esc(text)}</font>'


def _tbl(rows, widths, style=(), **kw) -> Table:
    t = Table(rows, colWidths=widths, **kw)
    t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                           ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                           ("VALIGN", (0, 0), (-1, -1), "TOP")] + list(style)))
    return t


def _pad(l, t, r=None, b=None, rng=((0, 0), (-1, -1))):
    r = l if r is None else r
    b = t if b is None else b
    return [("LEFTPADDING", *rng, l), ("RIGHTPADDING", *rng, r), ("TOPPADDING", *rng, t), ("BOTTOMPADDING", *rng, b)]


def _height(flows: List[Flowable], width: float) -> float:
    """Height a list of flowables takes, spacing between paragraphs included."""
    h = 0.0
    prev = 0.0
    for i, f in enumerate(flows):
        _, fh = f.wrap(width, 10_000)
        h += fh + (max(prev, f.getSpaceBefore()) if i else 0)
        prev = f.getSpaceAfter()
    return h


class _Fill(Flowable):
    """Takes whatever is left of the page above a block of known height, carrying the item table's
    column rules down to it, the way a ruled invoice book does."""

    def __init__(self, widths: List[float], reserve: float, rule, lw=0.5, finish_page=False):
        super().__init__()
        self.widths, self.reserve, self.rule, self.lw, self.finish_page = widths, reserve, rule, lw, finish_page

    def wrap(self, aw, ah):
        self.width = aw
        fits = ah >= self.reserve + 0.5
        if self.finish_page:            # the block won't fit below: rule this page to its end first
            self.height = 0.0 if fits else max(0.0, ah - 0.5)
        else:                           # asking for more than there is moves this to the next page
            self.height = max(0.0, ah - self.reserve - 0.5) if fits else ah + 1
        return aw, self.height

    def draw(self):
        c = self.canv
        c.setStrokeColor(self.rule); c.setLineWidth(self.lw)
        x = 0.0
        for w in self.widths[:-1]:
            x += w
            c.line(x, 0, x, self.height)


def _pages(buf, story, templates, title, author, page_text: Callable[[Canvas, int, int], None], pagesize=A4):
    """Build with a 'page x of y' callback, which needs the page count and so a second look."""
    class NumCanvas(Canvas):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._kept: List[dict] = []

        def showPage(self):
            self._kept.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._kept)
            for i, st in enumerate(self._kept, 1):
                self.__dict__.update(st)
                self.saveState()
                page_text(self, i, total)
                self.restoreState()
                Canvas.showPage(self)
            Canvas.save(self)

    doc = BaseDocTemplate(buf, pagesize=pagesize, title=title, author=author, creator="Denplex ERP", subject=title,
                          leftMargin=0, rightMargin=0, topMargin=0, bottomMargin=0)
    doc.addPageTemplates(templates)
    doc.build(story, canvasmaker=NumCanvas)


def _frame(x, y, w, h, name="f") -> Frame:
    return Frame(x, y, w, h, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id=name)


# ---------------------------------------------------------------- one structure for every trade document
_NOUN = {"Tax Invoice": "Invoice", "Export Invoice": "Invoice", "Bill of Supply": "Invoice", "Proforma Invoice": "Proforma",
         "Purchase Order": "Order", "Purchase Bill": "Bill", "Sale Order": "Order", "Delivery Challan": "Challan",
         "Job Work Out Challan": "Challan", "Credit Note": "Credit note", "Quotation": "Quotation"}


def prepare(title: str, code: str, party_label: str, party_name: str, date_s: str, lines, totals,
            gst_breakup=None, company=None, notes: str = "", tpl=None, party_extra=None, ship_to=None,
            doc_meta=None, copy_label: str = "", bill_from=None, ship_from=None, record=None,
            words: Optional[Callable[[float, str], str]] = None,
            upi_qr: Optional[Callable[..., Optional[bytes]]] = None,
            data_qr: Optional[Callable[[str], Optional[bytes]]] = None) -> SimpleNamespace:
    """Everything a layout prints, already worded and formatted. Same rules as _build_doc_pdf for what
    is shown (Settings > Invoice Template), and the same arithmetic, with these differences where
    today's print leaves something out:
      - the tax table is worked out on the value after discount, which is what the invoice total uses;
      - tax on freight and packing appears in the tax figures instead of only inside the total;
      - `record` adds fields the document holds but today's print skips (delivery date, reference...).
    """
    tpl, company, totals = tpl or {}, company or {}, dict(totals or {})
    party_extra, meta, record = party_extra or {}, doc_meta or {}, record or {}
    lines = list(lines or [])

    def show(k, default=True):
        v = tpl.get(k)
        return default if v is None else bool(v)

    interstate = bool(meta.get("is_interstate") or record.get("is_interstate")) or bool((gst_breakup or {}).get("igst"))
    taxable_doc = bool(meta.get("taxed", meta.get("invoice_type", "gst") == "gst"))
    reverse = bool(meta.get("reverse_charge"))      # the tax is shown but the recipient pays it, so it's not in the total
    noun = _NOUN.get(title, title.split()[-1] if title.split() else title)
    D = SimpleNamespace(title=title, code=str(code or ""), noun=noun, interstate=interstate, taxable=taxable_doc,
                        copy=copy_label if (copy_label and show("print_original_duplicate")) else "")

    # ---- our company
    units = []
    if show("show_company_address"):
        for u in company.get("company_units") or []:
            if isinstance(u, dict) and ((u.get("name") or "").strip() or (u.get("address") or "").strip()):
                units.append(((u.get("name") or "").strip(), (u.get("address") or "").strip()))
        if not units and company.get("company_address"):
            units.append(("", company["company_address"]))
    D.us = SimpleNamespace(
        name=company.get("company_name") or "Denplex Engineering Company", units=units,
        phone=company.get("company_phone") if show("show_company_phone") else "",
        email=company.get("company_email") if show("show_company_email") else "",
        gstin=company.get("company_gstin") if show("show_company_gstin") else "",
        udyam=company.get("company_udyam") if show("show_company_udyam") else "",
        state=company.get("company_state") or "", logo=show("show_company_logo"),
        iso=company.get("iso_logo_b64") if show("show_iso_logo") else "",
        logo_w=_clamp(company.get("denplex_logo_width_mm"), 10, 35, 22) * mm,
        logo_h=_clamp(company.get("denplex_logo_height_mm"), 10, 35, 18.9) * mm)

    # ---- parties
    def party(label, name, address="", gstin="", phone="", state="", contact=""):
        return SimpleNamespace(label=label, name=str(name or ""), address=str(address or ""), gstin=str(gstin or ""),
                               phone=str(phone or ""), state=str(state or ""), contact=str(contact or ""))
    D.to = party(party_label, party_name, party_extra.get("address"),
                 party_extra.get("gstin") or record.get("customer_gstin") or record.get("supplier_gstin"),
                 party_extra.get("phone"), party_extra.get("state"), record.get("contact_person"))
    D.others = []
    if show("show_ship_to") and ship_to and (ship_to.get("name") or ship_to.get("address")):
        D.others.append(party("Ship To", ship_to.get("name"), ship_to.get("address"), ship_to.get("gstin")))
    for on, label, src in (("show_bill_from", "Bill From", bill_from), ("show_ship_from", "Ship From", ship_from)):
        if show(on, False) and src and (src.get("name") or src.get("address")):
            D.others.append(party(label, src.get("name"), src.get("address")))

    # ---- document facts
    facts: List[Tuple[str, str]] = [(f"{noun} No.", D.code), (f"{noun} Date", fmt_date(date_s))]
    due = meta.get("due_date")
    due_label = "Valid until" if noun == "Proforma" else "Due Date"
    if not due and record.get("valid_until"):
        due, due_label = record["valid_until"], "Valid until"
    D.due = (due_label, fmt_date(due)) if due and show("show_due_date") else None
    if D.due:
        facts.append(D.due)
    pos = meta.get("place_of_supply") or record.get("place_of_supply")
    if show("show_place_of_supply") and pos:
        facts.append(("Place of Supply", str(pos)))
    facts += [(str(a), str(b)) for a, b in meta.get("gst_facts") or []]
    if meta.get("eway_bill_no"):
        facts.append(("E-Way Bill No.", str(meta["eway_bill_no"])))
    for lab, key in (("Delivery Date", "delivery_date"), ("Expected Return", "expected_return_date")):
        if record.get(key):
            facts.append((lab, fmt_date(record[key])))
    for lab, key in (("Reference", "reference"), ("Payment Terms", "payment_terms"), ("Process", "process"),
                     ("Against Invoice", "original_invoice_code"), ("Subject", "scope")):
        if record.get(key):
            facts.append((lab, str(record[key])))
    if record.get("original_invoice_date"):
        facts.append(("Invoice Date", fmt_date(record["original_invoice_date"])))
    if show("show_po_meta"):
        po = meta.get("po_number") or meta.get("po_no") or record.get("po_number")
        for lab, v in (("PO No.", po), ("PO Date", fmt_date(meta.get("po_date") or "")),
                       ("Purchaser", meta.get("purchaser_name")), ("Purchaser Phone", meta.get("purchaser_phone"))):
            if v:
                facts.append((lab, str(v)))
    for k, v in (meta.get("custom_fields") or {}).items():
        if str(v or "").strip():
            facts.append((str(k), str(v)))
    if show("show_payment_mode") and meta.get("payment_mode"):
        facts.append(("Payment Mode", str(meta["payment_mode"])))
    D.facts = facts
    D.notices = [str(x) for x in meta.get("gst_notices") or []]
    D.irn = None
    if meta.get("irn"):
        D.irn = SimpleNamespace(irn=str(meta["irn"]), ack=str(meta.get("ack_no") or ""), ack_date=str(meta.get("ack_date") or ""),
                                qr=data_qr(meta.get("signed_qr") or meta["irn"]) if data_qr else None)

    # ---- items
    jobwork = title == "Job Work Out Challan"
    D.rate_head = "Unit value" if jobwork else "Rate"
    rows = []
    gross_sum = disc_sum = gst_sum = amt_sum = qty_sum = 0.0
    inline_gst = bool(tpl.get("show_inline_gst_column"))
    buckets: Dict[tuple, Dict[str, float]] = {}
    for i, l in enumerate(lines, 1):
        qty = _f(l.get("qty") if l.get("qty") is not None else l.get("qty_sent"))
        # A job work challan prints the value of our material: that is what rule 55 asks for.
        rate = _f(l.get("material_value") if jobwork else l.get("rate"))
        gross = qty * rate
        disc, pct = _f(l.get("discount_amount")), _f(l.get("discount_pct"))
        if disc == 0 and pct:
            disc = gross * pct / 100
        net = max(gross - disc, 0)
        gr = _f(l.get("gst_rate"))
        gst = net * gr / 100
        amt = net + gst if inline_gst else net
        gross_sum += gross; disc_sum += disc; gst_sum += gst; amt_sum += amt; qty_sum += qty
        b = buckets.setdefault((str(l.get("hsn") or ""), gr), {"taxable": 0.0, "tax": 0.0})
        b["taxable"] += net; b["tax"] += gst
        extra = []
        if jobwork:
            if l.get("process"):
                extra.append(str(l["process"]))
            if _f(l.get("rate")):
                extra.append(f"Labour {_rs(_f(l['rate']))} each")
            if l.get("remarks"):
                extra.append(str(l["remarks"]))
        rows.append(SimpleNamespace(n=str(i), desc=str(l.get("description") or ""), extra=extra,
                                    code=str(l.get("item_code") or l.get("code") or l.get("part_no") or ""),
                                    hsn=str(l.get("hsn") or ""), qty=f"{qty:g}", unit=str(l.get("unit") or "Nos"),
                                    rate=_money(rate), disc=f"{_money(disc)} ({pct:g}%)" if disc and pct else (_money(disc) if disc else "—"),
                                    gst=f"{_money(gst)} ({gr:g}%)" if gst else "—", amount=_money(amt)))
    has = lambda f: any(f(l) for l in lines)
    D.rows = rows
    D.show = SimpleNamespace(
        code=show("show_item_code_column") and any(r.code for r in rows), hsn=show("show_hsn_column"),
        unit=show("show_unit_column"), gst=inline_gst,
        disc=show("show_discount_column") and has(lambda l: _f(l.get("discount_amount")) > 0 or _f(l.get("discount_pct")) > 0))
    D.sum = SimpleNamespace(qty=f"{qty_sum:g}", disc=_money(disc_sum) if disc_sum else "", gst=_money(gst_sum), amount=_money(amt_sum))

    # ---- charges, taxed ones included in the tax figures the way the invoice total has them
    charges = []
    charge_gst = charges_total = 0.0
    for c in totals.get("extra_charges") or []:
        a = _f(c.get("amount"))
        if not a:
            continue
        cp, cg = _f(c.get("pct")), _f(c.get("gst_rate"))
        bits = ([f"{cp:g}%"] if cp else []) + ([f"+{cg:g}% GST"] if cg else [])
        charges.append((str(c.get("name") or "Charges") + (f" ({', '.join(bits)})" if bits else ""), a))
        charges_total += a
        if cg and taxable_doc:
            charge_gst += a * cg / 100
            b = buckets.setdefault(("Charges", cg), {"taxable": 0.0, "tax": 0.0})
            b["taxable"] += a; b["tax"] += a * cg / 100
    if not charges and _f(totals.get("charges_total")):
        charges_total = _f(totals["charges_total"])
        charges.append(("Additional charges", charges_total))

    net_sum = gross_sum - disc_sum
    tax_total = (gst_sum + charge_gst) if taxable_doc and not reverse else 0.0

    # ---- tax table
    D.tax = None
    if show("show_tax_summary") and lines and taxable_doc and not jobwork:
        body, t1, t2 = [], 0.0, 0.0
        for (hsn, gr), v in buckets.items():
            t1 += v["taxable"]; t2 += v["tax"]
            if interstate:
                body.append([hsn or "—", _money(v["taxable"]), f"{gr:g}%", _money(v["tax"]), _money(v["tax"])])
            else:
                body.append([hsn or "—", _money(v["taxable"]), f"{gr / 2:g}%", _money(v["tax"] / 2), f"{gr / 2:g}%", _money(v["tax"] / 2), _money(v["tax"])])
        head = ["HSN/SAC", "Taxable value", "IGST", "Amount", "Total tax"] if interstate else \
               ["HSN/SAC", "Taxable value", "CGST", "Amount", "SGST", "Amount", "Total tax"]
        foot = ["Total", _money(t1), "", _money(t2), _money(t2)] if interstate else \
               ["Total", _money(t1), "", _money(t2 / 2), "", _money(t2 / 2), _money(t2)]
        D.tax = SimpleNamespace(head=head, body=body, foot=foot)

    # ---- totals
    T: List[Tuple[str, str]] = []
    if disc_sum:
        T += [("Gross amount", _rs(gross_sum)), ("Discount", f"- {_rs(disc_sum)}"), ("Sub Total", _rs(net_sum))]
    else:
        T.append(("Sub Total", _rs(net_sum)))
    T += [(n, _rs(a)) for n, a in charges]
    if taxable_doc and not reverse and not jobwork:
        rates = {gr for (_h, gr), v in buckets.items() if v["tax"]}
        one = f"{next(iter(rates)):g}" if len(rates) == 1 else ""
        half = f"{next(iter(rates)) / 2:g}" if len(rates) == 1 else ""
        if tpl.get("show_split_tax_in_sidebar") or D.tax is None:
            if interstate:
                T.append((f"IGST ({one}%)" if one else "IGST", _rs(tax_total)))
            else:
                T += [(f"CGST ({half}%)" if half else "CGST", _rs(tax_total / 2)), (f"SGST ({half}%)" if half else "SGST", _rs(tax_total / 2))]
        else:
            T.append((f"Tax ({one}%)" if one else "Tax", _rs(tax_total)))
    tds, tcs = _f(totals.get("tds")), _f(totals.get("tcs"))
    if tds:
        r = _f(totals.get("tds_rate")); T.append((f"TDS ({r:g}%)" if r else "TDS", f"- {_rs(tds)}"))
    if tcs:
        r = _f(totals.get("tcs_rate")); T.append((f"TCS ({r:g}%)" if r else "TCS", f"+ {_rs(tcs)}"))
    worked = net_sum + charges_total + tax_total - tds + tcs
    raw_total = (0 if jobwork else _f(totals.get("total"))) or worked
    total = round(raw_total)
    # The stored total may already hold a round-off typed on the invoice. Show the whole step to the
    # printed total when it is one (under a rupee); a bigger gap is a document whose own total
    # disagrees with its lines (some imported ones do), and is left as today's print leaves it.
    ro = total - worked if abs(total - worked) < 1 else total - raw_total
    if abs(ro) > 0.005:
        T.append(("Round Off", f"{'+' if ro > 0 else '-'} {_rs(abs(ro))}"))
    D.total = _rs(total)
    D.total_label = "Value of goods" if jobwork else "Total"
    D.totals = T if show("show_totals_sidebar") else []
    D.show_total = show("show_totals_sidebar")
    D.words = ""
    if show("show_amount_in_words") and words:
        D.words = words(total, tpl.get("amount_in_words_locale", "en_IN")) or ""

    # ---- foot of the document
    desc = company.get("invoice_description", "") if show("show_description") else ""
    if notes and (show("show_description") or show("show_terms")):
        desc = f"{desc}\n{notes}".strip() if desc else str(notes)
    own_terms = str(record.get("terms_text") or "").strip()
    if own_terms and own_terms != str(notes or "").strip():
        desc = f"{desc}\n{own_terms}".strip()
    D.desc = desc
    D.terms = company.get("invoice_terms", "") if show("show_terms") else ""
    D.bank, D.upi_qr = [], None
    if show("show_bank_details") and any(company.get(k) for k in ("bank_name", "bank_account_no", "bank_ifsc", "upi_id")):
        D.bank = [(lab, str(company[k])) for lab, k in (("Bank", "bank_name"), ("Account No.", "bank_account_no"), ("IFSC", "bank_ifsc"),
                                                        ("Branch", "bank_branch"), ("UPI", "upi_id")) if company.get(k)]
        if show("show_upi_qr") and company.get("upi_id") and upi_qr:
            D.upi_qr = upi_qr(company["upi_id"], company.get("company_name", "Denplex"), amount=_f(totals.get("total")), note=D.code)
    D.sign = SimpleNamespace(on=show("show_signatory_image"), img=company.get("signatory_image_b64") or "",
                             label=company.get("signatory_label") or "Authorised Signatory")
    D.accent = _hex(tpl.get("color_accent"), None)
    D.ink = _hex(tpl.get("color_body"), INK)
    D.head = _hex(tpl.get("color_heading"), INK)
    return D


# ---------------------------------------------------------------- parts shared by the trade layouts
def _items(D, K: Kit, width: float, *, size=8.0, look="hair", stack=(), sym_head=True, vpad=3.0, hfill=None, min_desc=58 * mm):
    """The item table, sized to its own contents so figures never wrap or run into each other.

    Number columns get exactly what their widest figure needs; the description takes the rest. When
    that leaves it too narrow, item code, HSN and unit move under the description, then the type
    steps down. Returns (table, column widths)."""
    S = D.show
    hp = 3.2 if size < 7.5 else 4.0
    for tight in (0, 1, 2, 3, 4):
        under = set(stack)
        if tight >= 1: under.add("code")
        if tight >= 2: under.add("hsn")
        if tight >= 3: under.add("unit")
        fs = size - (0.9 if tight >= 4 else 0)
        cols = [("#", "n", "C", D.rows and max(len(r.n) for r in D.rows) or 1)]
        spec: List[Tuple[str, str, str]] = [("#", "n", "CENTER"), ("Item", "desc", "LEFT")]
        if S.code and "code" not in under: spec.append(("Item code", "code", "LEFT"))
        if S.hsn and "hsn" not in under: spec.append(("HSN/SAC", "hsn", "LEFT"))
        spec.append(("Qty", "qty", "RIGHT"))
        if S.unit and "unit" not in under: spec.append(("Unit", "unit", "LEFT"))
        spec.append((f"{D.rate_head} (₹)" if sym_head else D.rate_head, "rate", "RIGHT"))
        if S.disc: spec.append(("Discount (₹)", "disc", "RIGHT"))
        if S.gst: spec.append(("GST (₹)", "gst", "RIGHT"))
        spec.append(("Amount (₹)" if sym_head else "Amount", "amount", "RIGHT"))
        foot = {"qty": D.sum.qty, "disc": D.sum.disc if S.disc else "", "gst": D.sum.gst, "amount": D.sum.amount}
        widths = []
        for head, key, _a in spec:
            if key == "desc":
                widths.append(0.0); continue
            def cell(r):
                if key == "qty" and "unit" in under and S.unit:
                    return f"{r.qty} {r.unit}"
                return getattr(r, key)
            need = max([K.w(h, fs, True) for h in head.split(" ")] +
                       [K.w(x, fs) for r in D.rows for x in ([cell(r)] if key not in ("disc", "gst") else cell(r).split(" "))] +
                       [K.w(foot.get(key, ""), fs, True)])
            if key in ("code", "hsn", "unit"):
                need = min(need, 27 * mm)
            widths.append(need + 2 * hp + 0.6)
        desc_w = width - sum(widths)
        if desc_w >= min_desc or tight == 4:
            break
    widths[1] = desc_w

    def P(t, a="LEFT", bold=False, color=None):
        return K.p(t, fs, align={"LEFT": 0, "CENTER": 1, "RIGHT": 2}[a], bold=bold, color=color)
    dark = hfill is not None and _on(hfill) == colors.white
    data = [[P(h, a, True, colors.white if dark else K.head) for h, _k, a in spec]]
    for r in D.rows:
        row = []
        for _h, k, a in spec:
            if k == "desc":
                sub = []
                if S.code and "code" in under and r.code: sub.append(f"Code {r.code}")
                if S.hsn and "hsn" in under and r.hsn: sub.append(f"HSN/SAC {r.hsn}")
                sub += r.extra
                txt = _esc(r.desc) + (f'<br/><font size="{fs - 1:g}">{_esc("  ·  ".join(sub))}</font>' if sub else "")
                row.append(K.raw(txt, fs))
            elif k == "qty" and "unit" in under and S.unit:
                row.append(P(f"{r.qty} {r.unit}", a))
            else:
                row.append(P(getattr(r, k), a))
        data.append(row)
    frow = []
    for _h, k, a in spec:
        frow.append(P("Total" if k == "desc" else foot.get(k, ""), a, True))
    data.append(frow)
    st = _pad(hp, vpad) + [("VALIGN", (0, 0), (-1, 0), "MIDDLE")]
    if hfill is not None:
        st.append(("BACKGROUND", (0, 0), (-1, 0), hfill))
    if look == "hair":
        st += [("LINEBELOW", (0, 1), (-1, -2), 0.35, RULE), ("LINEBELOW", (0, 0), (-1, 0), 0.8, K.head),
               ("LINEABOVE", (0, -1), (-1, -1), 0.8, K.head)]
    elif look == "zebra":
        st += [("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#F5F6F8")]),
               ("LINEABOVE", (0, -1), (-1, -1), 0.8, K.head)]
    elif look == "grid":
        st += [("INNERGRID", (0, 0), (-1, -1), 0.35, RULE), ("BOX", (0, 0), (-1, -1), 0.6, K.head),
               ("LINEABOVE", (0, -1), (-1, -1), 0.8, K.head)]
    elif look == "rules":     # column rules only: the ledger's body
        st += [("LINEAFTER", (0, 0), (-2, -1), 0.5, K.ink), ("LINEBELOW", (0, 0), (-1, 0), 0.5, K.ink)]
        return data, widths, st
    return _tbl(data, widths, st, repeatRows=1, splitInRow=1), widths


def _tax(D, K: Kit, width: float, size=7.4, look="hair") -> Optional[Table]:
    """HSN-wise tax. Columns are shared out by what each needs."""
    if not D.tax:
        return None
    t = D.tax
    rows = [t.head] + t.body + [t.foot]
    n = len(t.head)
    need = [max(K.w(str(r[i]), size, True) for r in rows) + 7 for i in range(n)]
    while sum(need) > width and size > 5.4:
        size -= 0.2
        need = [max(K.w(str(r[i]), size, True) for r in rows) + 7 for i in range(n)]
    slack = (width - sum(need)) / n
    data = [[K.p(c, size, bold=(ri in (0, len(rows) - 1)), align=0 if i == 0 else 2) for i, c in enumerate(r)] for ri, r in enumerate(rows)]
    st = _pad(3, 2.2)
    if look == "grid":
        st += [("INNERGRID", (0, 0), (-1, -1), 0.4, K.ink)]
    else:
        st += [("LINEBELOW", (0, 0), (-1, 0), 0.6, K.head), ("LINEABOVE", (0, -1), (-1, -1), 0.6, K.head),
               ("LINEBELOW", (0, 1), (-1, -2), 0.3, RULE)]
    return _tbl(data, [w + slack for w in need], st, repeatRows=1)


def _totals(D, K: Kit, width: float, size=8.6, fill=None, rule="hair") -> Optional[Table]:
    """The right-hand column of figures, ending in the total."""
    if not D.show_total:
        return None
    rows = [[K.p(a, size), K.p(b, size, align=2)] for a, b in D.totals]
    tc = _on(fill) if fill is not None else K.head
    rows.append([K.p(D.total_label, size + 1.4, bold=True, color=tc), K.p(D.total, size + 1.4, bold=True, align=2, color=tc)])
    vw = max([K.w(b, size) for _a, b in D.totals] + [K.w(D.total, size + 1.4, True)]) + 11
    st = _pad(5, 2.6) + [("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, -1), (-1, -1), 4.5), ("BOTTOMPADDING", (0, -1), (-1, -1), 5)]
    if rule == "hair":
        st.append(("LINEBELOW", (0, 0), (-1, -2), 0.3, RULE))
    elif rule == "grid":
        st += [("LINEBELOW", (0, 0), (-1, -2), 0.4, K.ink)]
    if fill is not None:
        st.append(("BACKGROUND", (0, -1), (-1, -1), fill))
    elif rule == "hair":
        st += [("LINEABOVE", (0, -1), (-1, -1), 1.0, K.head), ("LINEBELOW", (0, -1), (-1, -1), 1.0, K.head)]
    return _tbl(rows, [width - vw, vw], st)


def _words(D, K: Kit, size=7.8, label=True) -> List[Flowable]:
    if not D.words:
        return []
    out = []
    if label:
        out.append(K.p(f"{'Invoice amount' if D.noun == 'Invoice' else 'Amount'} in words", size - 0.8, color=SOFT))
    out.append(K.p(D.words, size, bold=True))
    return out


def _party(P, K: Kit, size=8.0, label=True, name_size=None) -> List[Flowable]:
    """A party's block. Every line it prints is one today's document prints, plus a ship-to GSTIN."""
    out: List[Flowable] = []
    if label:
        out.append(K.p(P.label, size - 0.8, color=SOFT, after=1))
    out.append(K.p(P.name, name_size or size + 1.4, bold=True, after=1))
    if P.address:
        out.append(K.p(P.address, size))
    for lab, v in (("GSTIN", P.gstin), ("State", P.state), ("Contact No.", P.phone), ("Attn.", P.contact)):
        if v:
            out.append(K.raw(f"{lab}: {K.B(v)}", size))
    return out


def _facts_rows(D, K: Kit, size=8.0, skip=()) -> List[List[Flowable]]:
    return [[K.p(a, size, color=SOFT), K.p(b, size, bold=True)] for a, b in D.facts if a not in skip]


def _bank(D, K: Kit, size=7.8, qr=22 * mm, width=90 * mm, title=True) -> List[Flowable]:
    if not D.bank:
        return []
    lines = ([K.p("Bank details", size, bold=True, after=1.5)] if title else []) + \
            [K.raw(f"{lab}: {K.B(v)}", size) for lab, v in D.bank]
    if D.upi_qr:
        img = Image(io.BytesIO(D.upi_qr), width=qr, height=qr); img.hAlign = "LEFT"
        side = [img, K.p("Scan to pay by UPI", size - 1.4, color=SOFT)]
        lw = min(width - qr - 14, max(K.w(f"{lab}:  {v}", size, True) for lab, v in D.bank) + 14)
        t = _tbl([[lines, side]], [lw, width - lw])
        t.hAlign = "LEFT"
        return [t]
    return lines


def _sign(D, K: Kit, size=8.0, align=0, gap=13 * mm) -> List[Flowable]:
    out: List[Flowable] = [K.p(f"For {D.us.name}", size, bold=True, align=align)]
    img = _b64img(D.sign.img, 40 * mm, 16 * mm) if D.sign.on else None
    if img is not None:
        img.hAlign = {0: "LEFT", 1: "CENTER", 2: "RIGHT"}[align]
        out += [Spacer(1, 1 * mm), img]
    else:
        out.append(Spacer(1, gap))
    out.append(K.p(D.sign.label, size - 0.6, align=align))
    return out


def _text(D, K: Kit, size=7.4) -> List[List[Flowable]]:
    """Notes and terms, each as its own block."""
    out = []
    if D.desc:
        out.append([K.p("Description", size, bold=True, after=1), K.p(D.desc, size)])
    if D.terms:
        out.append([K.p("Terms & Conditions", size, bold=True, after=1), K.p(D.terms, size)])
    return out


def _irn(D, K: Kit, width: float, size=7.4) -> List[Flowable]:
    if not D.irn:
        return []
    I = D.irn
    left = [K.p("e-Invoice", size + 0.6, bold=True, after=1), K.raw(f"IRN: {K.B(I.irn)}", size)]
    if I.ack:
        left.append(K.raw(f"Ack No.: {K.B(I.ack)} &nbsp;&nbsp; Ack Date: {K.B(I.ack_date)}", size))
    if I.qr:
        return [_tbl([[left, Image(io.BytesIO(I.qr), width=24 * mm, height=24 * mm)]], [width - 25 * mm, 25 * mm],
                     [("ALIGN", (1, 0), (1, 0), "RIGHT"), ("VALIGN", (0, 0), (0, 0), "MIDDLE")])]
    return left


def _notes(D, K: Kit, width: float, size=7.4) -> List[Flowable]:
    """What has to be read before the items: export or reverse charge wording, then the e-invoice."""
    out: List[Flowable] = [K.p(x, size, bold=True, after=1.5) for x in D.notices]
    if out and D.irn:
        out.append(Spacer(1, 1.2 * mm))
    return out + _irn(D, K, width, size)


def _us_lines(D, K: Kit, size=7.4, align=0, name=True, name_size=12, units=True, skip=()) -> List[Flowable]:
    U = D.us
    out: List[Flowable] = [K.p(U.name, name_size, bold=True, align=align, color=K.head, after=1.5)] if name else []
    if units:
        for n, a in U.units:
            out.append(K.raw((K.B(n + ": ") if n else "") + _esc(a), size, align=align))
    bits = [(l, v) for l, v in (("GSTIN", U.gstin), ("State", U.state), ("Phone", U.phone), ("Email", U.email), ("UDYAM", U.udyam))
            if v and l not in skip]
    nb = "\u00a0"
    line = " &nbsp; ".join(f"{l}:{nb}{K.B(str(v).replace(' ', nb))}" for l, v in bits)
    if line:
        out.append(K.raw(line, size, align=align))
    return out


def _logo(path: str, w: float, h: float):
    try:
        return Image(path, width=w, height=h, kind="proportional")
    except Exception:
        return Spacer(1, 1)


def _stack(cell_blocks: List[List[Flowable]], gap=2.2 * mm) -> List[Flowable]:
    out: List[Flowable] = []
    for b in cell_blocks:
        if not b:
            continue
        if out:
            out.append(Spacer(1, gap))
        out += b
    return out


# ---------------------------------------------------------------- the letterhead, from the 2026 Word file
def letterhead_height() -> Tuple[float, float]:
    return 34 * mm, 21 * mm


def draw_letterhead(c: Canvas, us, K: Kit, logo: str, page: int, total: int, W=PW, H=PH):
    """Header and footer of "Denplex letter head new 2026.docx", redrawn as vector so it stays sharp:
    red and black top bar, logo, DENPLEX in black and red, service line, contact column, the
    EST. 2015 strip, and the four-column black foot. Company facts come from Settings."""
    c.saveState()
    c.setFillColor(RED); c.rect(0, H - 3.2 * mm, W * 0.385, 3.2 * mm, stroke=0, fill=1)
    c.setFillColor(CHAR); c.rect(W * 0.385, H - 3.2 * mm, W * 0.615, 3.2 * mm, stroke=0, fill=1)
    top, bot = H - 4.4 * mm, H - 27.6 * mm
    if us.logo:
        try:
            im = ImageReader(logo); iw, ih = im.getSize()
            lh = 20.5 * mm; lw = lh * iw / ih
            c.drawImage(im, 13 * mm, bot + 1.4 * mm, width=lw, height=lh, mask="auto")
        except Exception:
            pass
    xr = W - 62 * mm
    c.setFillColor(colors.HexColor("#BBBBBB"))
    c.rect(43 * mm, bot, 0.6 * mm, top - bot, stroke=0, fill=1); c.rect(xr - 4 * mm, bot, 0.6 * mm, top - bot, stroke=0, fill=1)
    # wordmark: first word split black/red the way the letterhead has it, the rest beneath
    words = (us.name or "").split(" ", 1)
    first, rest = words[0].upper(), (words[1].upper() if len(words) > 1 else "")
    a, b = (first[:3], first[3:]) if first == "DENPLEX" else (first, "")
    x = 47 * mm; y = top - 8.6 * mm
    c.setFont(K.b, 21); c.setFillColor(CHAR); c.drawString(x, y, a)
    c.setFillColor(RED); c.drawString(x + K.w(a, 21, True), y, b)
    c.setFillColor(CHAR); c.setFont(K.r, 10); c.drawString(x, y - 4.7 * mm, rest)
    c.setFillColor(colors.HexColor("#666666")); c.setFont(K.r, 7); c.drawString(x, y - 8.3 * mm, "Complete Engineering Solutions  —  Since 2015")
    c.setStrokeColor(RED); c.setLineWidth(0.9); c.line(x, y - 9.7 * mm, xr - 7 * mm, y - 9.7 * mm)
    serv = "JIGS & FIXTURES   |   3D PRINTING   |   CAD/CAM   |   PRECISION MACHINING"
    fs = 6.4
    while K.w(serv, fs, True) > xr - 7 * mm - x and fs > 4.5:
        fs -= 0.1
    c.setFillColor(CHAR); c.setFont(K.b, fs); c.drawString(x, y - 12.6 * mm, serv)
    c.setFillColor(RED); c.drawString(x, y - 12.6 * mm, "JIGS & FIXTURES")
    # contact column: the shop address on the letterhead (Vatva), or the first one in Settings
    head_unit = next((u for u in us.units if "vatva" in (u[0] + u[1]).lower()), us.units[0] if us.units else None)
    others = [u for u in us.units if u is not head_unit]
    blk = []
    if head_unit:
        blk += [K.raw(K.B("ADDRESS"), 6.4, lead=7.6), K.p(f"{head_unit[0]}: {head_unit[1]}" if head_unit[0] else head_unit[1], 6.4, lead=7.4, after=1.4)]
    for lab, v in (("PHONE", us.phone), ("EMAIL", us.email), ("WEB", "www.denplex.co" if "denplex" in us.name.lower() else ""), ("GSTIN", us.gstin)):
        if v:
            blk.append(K.raw(f"{K.B(lab)} &nbsp; {_esc(v)}", 6.8 if lab != "GSTIN" else 7.2, lead=8.6, bold=(lab == "GSTIN")))
    yy = top - 0.6 * mm
    for f in blk:
        _w, fh = f.wrap(56 * mm, 100 * mm); f.drawOn(c, xr, yy - fh); yy -= fh + f.getSpaceAfter()
    c.setFillColor(CHAR); c.rect(0, H - 31.4 * mm, W, 3.8 * mm, stroke=0, fill=1)
    c.setFillColor(RED); c.rect(0, H - 31.4 * mm, W * 0.275, 3.8 * mm, stroke=0, fill=1)
    c.setFillColor(colors.white); c.setFont(K.b, 7); c.drawString(4 * mm, H - 30.3 * mm, "EST. 2015")
    c.setFont(K.r, 6.8)
    if us.udyam:
        c.drawString(W * 0.275 + 4 * mm, H - 30.3 * mm, f"UDYAM {us.udyam}")
    c.drawRightString(W - 6 * mm, H - 30.3 * mm, "Ahmedabad, Gujarat  ·  India" if "denplex" in us.name.lower() else (us.state or ""))
    # foot
    c.setFillColor(RED); c.rect(0, 0, W, 2.6 * mm, stroke=0, fill=1)
    c.setFillColor(CHAR); c.rect(0, 6 * mm, W, 10.4 * mm, stroke=0, fill=1)
    c.setFillColor(RED); c.rect(W * 0.71, 16.4 * mm, W * 0.29, 0.9 * mm, stroke=0, fill=1)
    grey = colors.HexColor("#DDDDDD")
    office = "; ".join(f"{n}: {a}" if n else a for n, a in others) or (f"{head_unit[0]}: {head_unit[1]}" if head_unit else "")
    cols = [("REGISTERED OFFICE" if others else "OFFICE", office, W * 0.40), ("CONTACT", "\n".join(x for x in (us.phone, us.email) if x), W * 0.21),
            ("GSTIN & STATE", "\n".join(x for x in (us.gstin, us.state) if x), W * 0.21), ("ESTABLISHED", "Since 2015\n600+ Clients Served", W * 0.18)]
    x = 0.0
    for i, (h, t, w) in enumerate(cols):
        if i:
            c.setStrokeColor(colors.HexColor("#555555")); c.setLineWidth(0.4); c.line(x, 6.6 * mm, x, 15.8 * mm)
        c.setFillColor(colors.white); c.setFont(K.b, 6); c.drawString(x + 4 * mm, 13.6 * mm, h)
        size = 6.4
        while True:
            para = K.p(t, size, color=grey, lead=size * 1.16)
            _w, fh = para.wrap(w - 6 * mm, 50 * mm)
            if fh <= 6.6 * mm or size <= 4.6:
                break
            size -= 0.2
        para.drawOn(c, x + 4 * mm, 13.0 * mm - fh)
        x += w
    c.setFillColor(CHAR); c.setFont(K.r, 6.6); c.drawCentredString(W / 2, 3.6 * mm, f"Page {page} of {total}")
    c.restoreState()


# ---------------------------------------------------------------- the six trade layouts
def _later_head(c, D, K, x0, x1, y):
    """What continuation pages carry: who it is from, which document, who it is for."""
    c.setFillColor(K.head); c.setFont(K.b, 8.4); c.drawString(x0, y, D.us.name)
    c.setFont(K.r, 8); c.drawRightString(x1, y, f"{D.title} {D.code}   ·   {_short(D.to.name)}")
    c.setStrokeColor(K.head); c.setLineWidth(0.6); c.line(x0, y - 2 * mm, x1, y - 2 * mm)


def _page_no(K, x1, y, size=7):
    def f(c, i, n):
        c.setFillColor(CHAR); c.setFont(K.r, size); c.drawRightString(x1, y, f"Page {i} of {n}")
    return f


def _two(templates_first, templates_later):
    first, later = templates_first, templates_later
    first.autoNextPageTemplate = "later"
    return [first, later]


def _t_ledger(D, K, logo, buf):
    M = 9 * mm; W = PW - 2 * M; bottom = 11 * mm; L = 0.5
    line = K.ink
    top1 = PH - 15 * mm
    U = D.us
    box = lambda rng=((0, 0), (-1, -1)): [("BOX", *rng, L, line), ("INNERGRID", *rng, L, line)]
    lw = U.logo_w * 0.86
    us = _us_lines(D, K, 7.4, name_size=11.5)
    iso = _b64img(U.iso, 12.5 * mm, 13 * mm)
    left_w = W * 0.56
    lrow = [[_logo(logo, lw, U.logo_h * 0.86)] if U.logo else "", us] + ([iso] if iso else [])
    lws = [lw + 5, left_w - lw - 5 - (16 * mm if iso else 0)] + ([16 * mm] if iso else [])
    if not U.logo:
        lws[1] += lws[0]; lws, lrow = lws[1:], lrow[1:]
    usb = _tbl([lrow], lws, _pad(4, 5))
    # facts in ruled pairs
    cells = [[K.p(a, 6.8, color=SOFT), K.p(b, 8.2, bold=True)] for a, b in D.facts]
    if len(cells) % 2:
        cells.append("")
    fw = (W - left_w) / 2
    grid = _tbl([cells[i:i + 2] for i in range(0, len(cells), 2)], [fw, fw], _pad(4, 2.4) + [("INNERGRID", (0, 0), (-1, -1), L, line)])
    parts = [D.to] + D.others
    story: List[Flowable] = [_tbl([[usb, grid]], [left_w, W - left_w], [("LINEAFTER", (0, 0), (0, 0), L, line), ("LINEBELOW", (0, 0), (-1, 0), L, line)])]
    if D.irn or D.notices:
        story.append(_tbl([[_notes(D, K, W - 10)]], [W], _pad(5, 3) + [("LINEBELOW", (0, 0), (-1, -1), L, line)]))
    for i in range(0, len(parts), 2):
        pair = parts[i:i + 2]
        ws = [W / len(pair)] * len(pair)
        story.append(_tbl([[_party(p, K, 7.8) for p in pair]], ws, _pad(5, 4) + [("LINEAFTER", (0, 0), (-2, -1), L, line), ("LINEBELOW", (0, 0), (-1, -1), L, line)]))
    data, widths, st = _items(D, K, W, size=8, look="rules")
    body, foot = data[:-1], data[-1]
    story.append(_tbl(body, widths, st, repeatRows=1, splitInRow=1))
    # everything after the items, measured so the column rules can run down to it
    end: List[Flowable] = []
    end.append(_tbl([foot], widths, _pad(4, 3) + [("LINEAFTER", (0, 0), (-2, -1), L, line), ("LINEABOVE", (0, 0), (-1, 0), L, line), ("LINEBELOW", (0, 0), (-1, 0), L, line)]))
    tw = 76 * mm
    tot = _totals(D, K, tw, 8.2, rule="grid")
    left = _stack([_words(D, K, 8.2), _bank(D, K, 7.6, qr=20 * mm, width=W - tw - 12)])
    if tot is not None or left:
        end.append(_tbl([[left, tot or ""]], [W - tw, tw], _pad(5, 4, rng=((0, 0), (0, 0))) + [("LINEAFTER", (0, 0), (0, 0), L, line), ("LINEBELOW", (0, 0), (-1, -1), L, line)]))
    tax = _tax(D, K, W, 7.4, "grid")
    if tax is not None:
        end.append(_tbl([[tax]], [W], [("LINEBELOW", (0, 0), (-1, -1), L, line)]))
    texts = _text(D, K, 7.2)
    sig = _sign(D, K, 7.8, align=2, gap=11 * mm)
    sw = 64 * mm
    end.append(_tbl([[_stack(texts, 1.6 * mm) or "", sig]], [W - sw, sw], _pad(5, 4) + [("LINEAFTER", (0, 0), (0, 0), L, line), ("VALIGN", (1, 0), (1, 0), "BOTTOM")]))
    h_end = _height(end, W)
    room = top1 - bottom
    if h_end < room * 0.8:
        story += [_Fill(widths, h_end, line, L, finish_page=True), _Fill(widths, h_end, line, L), KeepTogether(end)]
    else:                              # very long terms: let them run on
        story += end

    def outer(c, y1):
        c.setStrokeColor(line); c.setLineWidth(0.9); c.rect(M, bottom, W, y1 - bottom)

    def first(c, _d):
        c.saveState(); outer(c, top1)
        c.setFillColor(K.head); c.setFont(K.b, 13); c.drawCentredString(PW / 2, top1 + 2.6 * mm, D.title.upper())
        if D.copy:
            c.setFont(K.r, 7); c.drawRightString(PW - M, top1 + 2.6 * mm, D.copy.upper())
        c.restoreState()
    top2 = PH - 17 * mm

    def later(c, _d):
        c.saveState(); outer(c, top2)
        c.setFillColor(K.head); c.setFont(K.b, 8.4); c.drawString(M, top2 + 2.4 * mm, D.us.name)
        c.setFont(K.r, 8); c.drawRightString(PW - M, top2 + 2.4 * mm, f"{D.title} {D.code}   ·   {_short(D.to.name)}")
        c.restoreState()
    _pages(buf, story, _two(PageTemplate("first", [_frame(M, bottom, W, top1 - bottom)], onPage=first),
                            PageTemplate("later", [_frame(M, bottom, W, top2 - bottom)], onPage=later)),
           f"{D.title} {D.code}".strip(), D.us.name, _page_no(K, PW - M, 6.4 * mm))


def _t_letterhead(D, K, logo, buf):
    M = 12 * mm; W = PW - 2 * M; hh, fh = letterhead_height()
    acc = D.accent or RED
    title = _tbl([[K.p(D.title.upper(), 15, bold=True, color=K.head), K.p(D.copy.upper(), 7.2, align=2)]], [W * 0.6, W * 0.4], [("VALIGN", (0, 0), (-1, -1), "BOTTOM")])
    story: List[Flowable] = [title, Spacer(1, 2.4 * mm)]
    if D.irn or D.notices:
        story += _notes(D, K, W) + [Spacer(1, 2 * mm)]
    pw = 0.55 if len(D.facts) <= 7 else 0.5
    facts = _tbl(_facts_rows(D, K, 8), [30 * mm, W * (1 - pw) - 30 * mm - 6], _pad(0, 1.5 if len(D.facts) <= 9 else 0.7) + [("LINEBELOW", (0, 0), (-1, -2), 0.3, RULE)])
    story.append(_tbl([[_party(D.to, K, 8), facts]], [W * pw, W * (1 - pw)],
                      _pad(0, 0) + [("LEFTPADDING", (1, 0), (1, 0), 6), ("RIGHTPADDING", (0, 0), (0, 0), 6), ("LINEBEFORE", (1, 0), (1, 0), 1.2, acc)]))
    if D.others:
        story += [Spacer(1, 2.5 * mm), _tbl([[_party(p, K, 7.8) for p in D.others]], [W / len(D.others)] * len(D.others), [("RIGHTPADDING", (0, 0), (-1, -1), 6)])]
    items, _w = _items(D, K, W, size=8, look="hair", hfill=CHAR)
    story += [Spacer(1, 3.5 * mm), items, Spacer(1, 3 * mm)]
    tw = 70 * mm
    tax = _tax(D, K, W - tw - 6 * mm)
    left = _stack([_words(D, K, 8), [tax] if tax is not None else []], 2.5 * mm)
    story.append(_tbl([[left, _totals(D, K, tw, 8.4, fill=acc) or ""]], [W - tw, tw], [("RIGHTPADDING", (0, 0), (0, 0), 6 * mm)]))
    bank = _bank(D, K, 7.6, width=W - 56 * mm - 8 * mm)
    story += _closing(D, K, W, [bank] if bank else [], _sign(D, K, 8, align=2), 7.2)
    if D.us.iso:
        im = _b64img(D.us.iso, D.us.logo_w, 15 * mm)
        if im is not None:
            im.hAlign = "LEFT"; story.append(im)
    fr = lambda n: _frame(M, fh, W, PH - hh - fh - 1 * mm, n)
    _pages(buf, story, _two(PageTemplate("first", [fr("a")]), PageTemplate("later", [fr("b")])),
           f"{D.title} {D.code}".strip(), D.us.name, lambda c, i, n: draw_letterhead(c, D.us, K, logo, i, n))


def _closing(D, K: Kit, W: float, extra: List[List[Flowable]], sign: List[Flowable], size: float, sw=56 * mm,
             beside: Optional[List[Flowable]] = None) -> List[Flowable]:
    """Notes and terms on the left, signature on the right, so a signature never sits alone on a page.
    Terms too long for that run full width first."""
    texts = _text(D, K, size)
    lw = W - sw
    if texts and beside is not None and _height(_stack(texts), lw - 32 * mm) < 60 * mm:
        return [Spacer(1, 4 * mm), KeepTogether([_tbl([[_stack(texts, 2.6 * mm), beside, sign]], [lw - 28 * mm, 28 * mm, sw], [("RIGHTPADDING", (0, 0), (1, 0), 4 * mm)])])]
    if beside is not None:
        extra = extra + [beside]
    if texts and _height(_stack(texts), lw - 6 * mm) < 70 * mm:
        blocks = texts + extra
        return [Spacer(1, 4 * mm), KeepTogether([_tbl([[_stack(blocks, 2.6 * mm), sign]], [lw, sw], [("RIGHTPADDING", (0, 0), (0, 0), 6 * mm)])])]
    out: List[Flowable] = [Spacer(1, 4 * mm)] + _stack(texts, 2.6 * mm)
    return out + [Spacer(1, 4 * mm), KeepTogether([_tbl([[_stack(extra) or "", sign]], [lw, sw])])]


def _t_clean(D, K, logo, buf):
    M = 18 * mm; W = PW - 2 * M; bottom = 31 * mm
    acc = D.accent or RED
    U = D.us
    iw = 68 * mm; aw = W - iw - 6 * mm
    sender = "  ·  ".join(x for x in [U.name] + ([U.units[0][1]] if U.units else []) if x)
    left: List[Flowable] = [K.p(sender, 6.2, color=SOFT, after=2.5)] + _party(D.to, K, 8.8, name_size=10.5)
    if D.others:                   # below the window area, one after another
        left += [Spacer(1, 3.5 * mm)] + _stack([_party(p, K, 7.6, name_size=8.2) for p in D.others])
    info = _tbl(_facts_rows(D, K, 8.2), [28 * mm, iw - 28 * mm], _pad(0, 1.9) + [("LINEBELOW", (0, 0), (-1, -1), 0.3, RULE)])
    story: List[Flowable] = [_tbl([[left, info]], [aw + 6 * mm, iw], [("RIGHTPADDING", (0, 0), (0, 0), 6 * mm)]), Spacer(1, 7 * mm)]
    story.append(_tbl([[K.p(f"{D.title} {D.code}".strip(), 15, bold=True, color=K.head), K.p(D.copy, 7.4, align=2, color=SOFT)]], [W * 0.66, W * 0.34], [("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
    if D.irn or D.notices:
        story += [Spacer(1, 3 * mm)] + _notes(D, K, W)
    items, _w = _items(D, K, W, size=8.2, look="hair", vpad=3.8)
    story += [Spacer(1, 4 * mm), items, Spacer(1, 2 * mm)]
    tw = 70 * mm; lw = W - tw - 7 * mm
    tax = _tax(D, K, lw, 7.2)
    left = _stack([_words(D, K, 8.2), [tax] if tax is not None else []], 3 * mm)
    story.append(_tbl([[left or "", _totals(D, K, tw, 8.6) or ""]], [W - tw, tw], [("RIGHTPADDING", (0, 0), (0, 0), 7 * mm), ("TOPPADDING", (0, 0), (0, 0), 4)]))
    pay: List[Flowable] = []
    if D.upi_qr:
        q = Image(io.BytesIO(D.upi_qr), width=22 * mm, height=22 * mm); q.hAlign = "LEFT"
        pay = [q, K.p("Scan to pay by UPI. Bank details below.", 6.4, color=SOFT)]
    story += _closing(D, K, W, [], _sign(D, K, 8.2, align=0), 7.4, sw=54 * mm, beside=pay or None)
    addr = [K.p(U.name, 6.8, bold=True)] + [K.raw((K.B(n + ": ") if n else "") + _esc(a), 6.4) for n, a in U.units]
    cont = [K.p(x, 6.6) for x in (U.phone, U.email) if x]
    regs = [K.raw(f"{l} {K.B(v)}", 6.6) for l, v in (("GSTIN", U.gstin), ("State", U.state), ("UDYAM", U.udyam)) if v]
    bank = [K.raw(f"{l} {K.B(v)}", 6.6) for l, v in D.bank]
    foot_cols = [(addr, 0.34), (cont, 0.17), (regs, 0.24), (bank, 0.25)]
    foot = _tbl([[c or "" for c, _x in foot_cols]], [W * x for _c, x in foot_cols], [("RIGHTPADDING", (0, 0), (-1, -1), 5)])

    def chrome(c):
        _w, h = foot.wrap(W, 60 * mm)
        y = 9 * mm
        foot.drawOn(c, M, max(y, bottom - 5 * mm - h))
        c.setStrokeColor(K.head); c.setLineWidth(0.5); c.line(M, bottom - 3.6 * mm, PW - M, bottom - 3.6 * mm)

    def first(c, _d):
        c.saveState(); chrome(c)
        c.setFillColor(K.head); c.setFont(K.b, 13); c.drawString(M, PH - 20 * mm, U.name)
        c.setFillColor(acc); c.rect(M, PH - 24 * mm, 14 * mm, 0.9 * mm, stroke=0, fill=1)
        x = PW - M
        if U.logo:
            im = _logo(logo, U.logo_w, U.logo_h); im.wrap(U.logo_w, U.logo_h); im.drawOn(c, x - im.drawWidth, PH - 11 * mm - im.drawHeight); x -= im.drawWidth + 4 * mm
        iso = _b64img(U.iso, 17 * mm, 17 * mm)
        if iso is not None:
            iso.wrap(1, 1); iso.drawOn(c, x - iso.drawWidth, PH - 11 * mm - iso.drawHeight)
        c.restoreState()

    def later(c, _d):
        c.saveState(); chrome(c); _later_head(c, D, K, M, PW - M, PH - 15 * mm); c.restoreState()
    _pages(buf, story, _two(PageTemplate("first", [_frame(M, bottom, W, PH - 37 * mm - bottom)], onPage=first),
                            PageTemplate("later", [_frame(M, bottom, W, PH - 21 * mm - bottom)], onPage=later)),
           f"{D.title} {D.code}".strip(), U.name, _page_no(K, PW - M, 5 * mm))


def _t_summary(D, K, logo, buf):
    M = 13 * mm; W = PW - 2 * M; bottom = 13 * mm
    acc = D.accent or RED
    tint = _tint(acc, 0.93); U = D.us
    iso = _b64img(U.iso, 15 * mm, 15 * mm)
    us = _us_lines(D, K, 7.2, name_size=12)
    lw = U.logo_w * 0.95 if U.logo else 0
    tw = 50 * mm
    title = [K.p(D.title, 17, bold=True, align=2, color=K.head, lead=20)] + ([K.p(D.copy, 7, align=2, color=SOFT)] if D.copy else [])
    if iso is not None:
        iso.hAlign = "RIGHT"; title += [Spacer(1, 1.2 * mm), iso]
    head = _tbl([[_logo(logo, lw, U.logo_h * 0.95) if U.logo else "", us, title]], [lw + 4 * mm if lw else 0.1, W - (lw + 4 * mm if lw else 0.1) - tw, tw])
    # the strip
    cells, taken = [], set()
    if D.show_total:
        cells.append(("Total", D.total))
    for i, (a, b) in enumerate(D.facts[:2]):
        cells.append((a, b)); taken.add(a)
    if D.due:
        cells.insert(1 if D.show_total else 0, D.due); taken.add(D.due[0])
    big = [[K.p(a, 7.2, color=SOFT), K.p(b, 13 if (i == 0 and D.show_total) else 10, bold=True, color=acc if (i == 0 and D.show_total) else K.head, lead=16)] for i, (a, b) in enumerate(cells)]
    ws = [1.35 if (i == 0 and D.show_total) else 1.0 for i in range(len(cells))]
    if len(cells) > 1 and K.w(max((b for _a, b in cells[1:]), key=len, default=""), 10, True) > W / sum(ws) - 14:
        big = [[K.p(a, 7.2, color=SOFT), K.p(b, 12 if (i == 0 and D.show_total) else 8.4, bold=True, color=acc if (i == 0 and D.show_total) else K.head)] for i, (a, b) in enumerate(cells)]
    strip = _tbl([big], [W * w / sum(ws) for w in ws], _pad(7, 5) + [("BACKGROUND", (0, 0), (-1, -1), tint), ("LINEBEFORE", (0, 0), (0, 0), 3, acc), ("LINEAFTER", (0, 0), (-2, 0), 0.5, colors.white), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")])
    story: List[Flowable] = [head, Spacer(1, 4 * mm), strip, Spacer(1, 4 * mm)]
    rest = _facts_rows(D, K, 7.8, skip=taken)
    cols: List[Any] = [_party(D.to, K, 7.8)] + [_party(p, K, 7.8) for p in D.others]
    if rest:
        cols.append(None)
    n = len(cols); cw = W / n
    if rest:
        cols[-1] = _tbl(rest, [min(26 * mm, cw * 0.45), cw - min(26 * mm, cw * 0.45)], _pad(0, 1.1))
    if n <= 3:
        story.append(_tbl([cols], [cw] * n, [("RIGHTPADDING", (0, 0), (-2, -1), 8)]))
    else:                         # four parties: two a row, then the facts three a row
        parties = cols[:-1] if rest else cols
        for i in range(0, len(parties), 2):
            story.append(_tbl([(parties[i:i + 2] + [""])[:2]], [W / 2] * 2, [("RIGHTPADDING", (0, 0), (0, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        flat = [c for r in rest for c in r]
        flat += [""] * (-len(flat) % 6)
        if flat:
            story.append(_tbl([flat[i:i + 6] for i in range(0, len(flat), 6)], [25 * mm, W / 3 - 25 * mm] * 3, _pad(0, 1.4, 4)))
    if D.irn or D.notices:
        story += [Spacer(1, 3 * mm)] + _notes(D, K, W)
    items, _w = _items(D, K, W, size=8.2, look="zebra", hfill=_tint(acc, 0.86), stack=("code",), vpad=3.6)
    story += [Spacer(1, 4 * mm), items, Spacer(1, 4 * mm)]
    rw = 74 * mm; gw = W - rw - 7 * mm
    pay = _bank(D, K, 8, qr=25 * mm, width=gw - 14, title=False)
    card = []
    if pay:
        card = [_tbl([[[K.p("How to pay" if D.noun in ("Invoice", "Proforma") else "Bank details", 8.6, bold=True, after=3)] + pay]], [gw], _pad(7, 6) + [("BOX", (0, 0), (-1, -1), 0.6, RULE)])]
    left = _stack([_words(D, K, 8.2), card], 3 * mm)
    story.append(KeepTogether([_tbl([[left or "", _totals(D, K, rw, 8.8, fill=acc) or ""]], [gw + 7 * mm, rw], [("RIGHTPADDING", (0, 0), (0, 0), 7 * mm)])]))
    tax = _tax(D, K, W, 7.4)
    if tax is not None:
        story += [Spacer(1, 4 * mm), KeepTogether([tax])]
    story += _closing(D, K, W, [], _sign(D, K, 8.2, align=2), 7.4)

    def first(c, _d):
        c.saveState(); c.setFillColor(acc); c.rect(0, PH - 2.4 * mm, PW, 2.4 * mm, stroke=0, fill=1); c.restoreState()

    def later(c, d):
        first(c, d); c.saveState(); _later_head(c, D, K, M, PW - M, PH - 12 * mm); c.restoreState()
    _pages(buf, story, _two(PageTemplate("first", [_frame(M, bottom, W, PH - 10 * mm - bottom)], onPage=first),
                            PageTemplate("later", [_frame(M, bottom, W, PH - 18 * mm - bottom)], onPage=later)),
           f"{D.title} {D.code}".strip(), U.name, _page_no(K, PW - M, 7 * mm))


def _t_sidepanel(D, K, logo, buf):
    SW = 58 * mm; pad = 6 * mm; iw = SW - 2 * pad; x0 = SW + 7 * mm; W = PW - x0 - 10 * mm; bottom = 13 * mm
    acc = D.accent or RED
    tint = colors.HexColor("#F1F2F4"); U = D.us
    P = lambda h, body: [K.p(h, 7, bold=True, color=acc, after=1.2)] + body
    blocks: List[List[Flowable]] = []
    if U.logo:
        im = _logo(logo, U.logo_w * 1.2, U.logo_h * 1.2); im.hAlign = "LEFT"; blocks.append([im])
    blocks.append(_us_lines(D, K, 6.9, name_size=10.5, skip=("GSTIN", "State", "Phone", "Email", "UDYAM")) +
                  [K.raw(f"{l}: {K.B(v)}", 6.9) for l, v in (("GSTIN", U.gstin), ("State", U.state), ("Phone", U.phone), ("Email", U.email), ("UDYAM", U.udyam)) if v])
    for p in [D.to] + D.others:
        blocks.append(P(p.label, _party(p, K, 7.2, label=False, name_size=8.4)))
    head = {D.facts[0][0], D.facts[1][0]}
    fr = [[K.p(a, 7, color=SOFT)] + [K.p(b, 7.4, bold=True)] for a, b in D.facts if a not in head]
    if fr:
        blocks.append(P("Details", [_tbl([[x] for x in fr], [iw], _pad(0, 0.8))]))
    bank = [K.raw(f"{l}: {K.B(v)}", 7.2) for l, v in D.bank]
    if D.upi_qr:
        q = Image(io.BytesIO(D.upi_qr), width=24 * mm, height=24 * mm); q.hAlign = "LEFT"
        bank += [Spacer(1, 1 * mm), q, K.p("Scan to pay by UPI", 6.4, color=SOFT)]
    if bank:
        blocks.append(P("Bank details", bank))
    iso = _b64img(U.iso, 17 * mm, 17 * mm)
    if iso is not None:
        iso.hAlign = "LEFT"; blocks.append([iso])
    # what the panel can't hold goes under the items instead of off the page
    room = PH - 20 * mm; gap = 4 * mm; used = 0.0; panel, spill = [], []
    for b in blocks:
        h = _height(b, iw) + (gap if panel else 0)
        if spill or used + h > room:
            spill.append(b)
        else:
            panel.append(b); used += h
    story: List[Flowable] = [K.p(D.title, 19, bold=True, color=K.head, lead=23)]
    story.append(_tbl([[K.raw("  &nbsp;·&nbsp;  ".join([K.B(D.code), _esc(D.facts[1][1])]), 9.4), K.p(D.copy, 6.8, align=2, color=SOFT)]], [W * 0.6, W * 0.4], [("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
    if D.irn or D.notices:
        story += [Spacer(1, 3 * mm)] + _notes(D, K, W)
    items, _w = _items(D, K, W, size=8, look="hair", stack=("code", "hsn", "unit"), vpad=3.6, min_desc=38 * mm)
    story += [Spacer(1, 5 * mm), items, Spacer(1, 3 * mm)]
    tw = 74 * mm
    tot = _totals(D, K, tw, 8.6, fill=acc)
    if tot is not None:
        tot.hAlign = "RIGHT"; story.append(tot)
    w = _words(D, K, 8)
    if w:
        story += [Spacer(1, 2.5 * mm)] + w
    tax = _tax(D, K, W, 7.2)
    if tax is not None:
        story += [Spacer(1, 4 * mm), KeepTogether([tax])]
    if spill:
        story += [Spacer(1, 4 * mm)] + _stack(spill, 3 * mm)
    story += _closing(D, K, W, [], _sign(D, K, 8, align=2), 7.2, sw=50 * mm)
    logo_h = (panel[0][0].drawHeight + 15 * mm) if U.logo and panel and isinstance(panel[0][0], Image) else 0

    def side(c, top=0):          # the logo has a white ground, so the tint starts below it
        c.setFillColor(tint); c.rect(0, 0, SW, PH - top, stroke=0, fill=1)
        c.setFillColor(acc); c.rect(0, 0, 1.6 * mm, PH, stroke=0, fill=1)

    def first(c, _d):
        c.saveState(); side(c, logo_h)
        y = PH - 11 * mm
        for b in panel:
            for f in b:
                y -= f.getSpaceBefore() if f is not b[0] else 0
                _w2, h = f.wrap(iw, PH); f.drawOn(c, pad, y - h); y -= h + f.getSpaceAfter()
            y -= gap + (1.5 * mm if b is panel[0] and logo_h else 0)
        c.restoreState()

    def later(c, _d):
        c.saveState(); side(c)
        y = PH - 13 * mm
        for f in [K.p(U.name, 9.5, bold=True, after=5), K.p(D.title, 8), K.p(D.code, 8.4, bold=True, after=5), K.p(D.to.label, 7, color=SOFT), K.p(D.to.name, 8.2, bold=True)]:
            _w2, h = f.wrap(iw, PH); f.drawOn(c, pad, y - h); y -= h + f.getSpaceAfter()
        c.restoreState()
    fr1 = _frame(x0, bottom, W, PH - 11 * mm - bottom)
    _pages(buf, story, _two(PageTemplate("first", [fr1], onPage=first), PageTemplate("later", [_frame(x0, bottom, W, PH - 13 * mm - bottom)], onPage=later)),
           f"{D.title} {D.code}".strip(), U.name, _page_no(K, PW - 10 * mm, 7 * mm))


def _t_compact(D, K, logo, buf):
    M = 8 * mm; W = PW - 2 * M; bottom = 10 * mm
    acc = D.accent or CHAR
    U = D.us
    lw = 15 * mm if U.logo else 0
    iso = _b64img(U.iso, 11 * mm, 11 * mm)
    us = _us_lines(D, K, 6.6, name_size=10)
    tw = 52 * mm
    title = [K.p(D.title.upper(), 11.5, bold=True, align=2, color=K.head)] + ([K.p(D.copy.upper(), 6.2, align=2)] if D.copy else [])
    row = [[_logo(logo, lw, 13 * mm)] if U.logo else "", us, title]; ws = [lw + 3 * mm if lw else 0.1, 0, tw]
    if iso is not None:
        row.insert(2, iso); ws.insert(2, 13 * mm)
    ws[1] = W - sum(ws)
    story: List[Flowable] = [_tbl([row], ws, [("LINEBELOW", (0, 0), (-1, -1), 0.8, K.head), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]), Spacer(1, 1.4 * mm)]
    parts = [D.to] + D.others
    # facts run in two narrow columns so a long list of them stays short
    fr = _facts_rows(D, K, 6.8); half = (len(fr) + 1) // 2
    blank = ["", ""]
    fw = W * (0.46 if len(parts) < 3 else 0.40)
    facts = _tbl([fr[i] + (fr[half + i] if half + i < len(fr) else blank) for i in range(half)], [fw * 0.22, fw * 0.28] * 2, _pad(0, 0.5, 3))
    pw = (W - fw) / len(parts)
    if len(parts) <= 3:
        story.append(_tbl([[_party(p, K, 6.8, name_size=7.8) for p in parts] + [facts]], [pw] * len(parts) + [fw], [("RIGHTPADDING", (0, 0), (-2, -1), 6)]))
    else:
        story.append(_tbl([[_party(D.to, K, 6.8, name_size=7.8), facts]], [W - fw, fw], [("RIGHTPADDING", (0, 0), (0, 0), 6)]))
        story.append(_tbl([[_party(p, K, 6.8, name_size=7.8) for p in D.others]], [W / len(D.others)] * len(D.others), [("RIGHTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 3)]))
    if D.irn or D.notices:
        story += [Spacer(1, 1.4 * mm)] + _notes(D, K, W, 6.6)
    items, _w = _items(D, K, W, size=6.8, look="zebra", hfill=acc, vpad=1.15)
    story += [Spacer(1, 2 * mm), items, Spacer(1, 1.6 * mm)]
    rw = 62 * mm
    tax = _tax(D, K, W - rw - 4 * mm, 6.6)
    left = _stack([[tax] if tax is not None else [], _words(D, K, 7)], 1.4 * mm)
    story.append(KeepTogether([_tbl([[left or "", _totals(D, K, rw, 7.4) or ""]], [W - rw, rw], [("RIGHTPADDING", (0, 0), (0, 0), 4 * mm)])]))
    sw = 50 * mm
    texts = _text(D, K, 6.3)
    bank = _bank(D, K, 6.8, qr=17 * mm, width=66 * mm)
    if texts and _height(_stack(texts, 1), W) < 60 * mm:
        tx = W - sw - (68 * mm if bank else 0)
        cells, ws2 = [_stack(texts, 1.2 * mm)], [tx]
        if bank:
            cells.append(bank); ws2.append(68 * mm)
        cells.append(_sign(D, K, 7.2, align=2, gap=9 * mm)); ws2.append(sw)
        story += [Spacer(1, 1.6 * mm), KeepTogether([_tbl([cells], ws2, [("LINEABOVE", (0, 0), (-1, 0), 0.4, RULE), ("TOPPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-2, -1), 5)])])]
    else:
        if texts:
            story += [Spacer(1, 1.6 * mm)] + _stack(texts, 1.2 * mm)
        story += [Spacer(1, 1.6 * mm), KeepTogether([_tbl([[bank or "", _sign(D, K, 7.2, align=2, gap=9 * mm)]], [W - sw, sw], [("LINEABOVE", (0, 0), (-1, 0), 0.4, RULE), ("TOPPADDING", (0, 0), (-1, -1), 3)])])]

    def later(c, _d):
        c.saveState(); _later_head(c, D, K, M, PW - M, PH - 9 * mm); c.restoreState()
    _pages(buf, story, _two(PageTemplate("first", [_frame(M, bottom, W, PH - 8 * mm - bottom)]),
                            PageTemplate("later", [_frame(M, bottom, W, PH - 13 * mm - bottom)], onPage=later)),
           f"{D.title} {D.code}".strip(), U.name, _page_no(K, PW - M, 5 * mm, 6.4))


_TRADE_DRAW = {"ledger": _t_ledger, "letterhead": _t_letterhead, "clean": _t_clean, "summary": _t_summary,
               "sidepanel": _t_sidepanel, "compact": _t_compact}


def render_trade(layout: str, D, fonts: Tuple[str, str], logo: str) -> bytes:
    K = Kit(fonts, ink=D.ink, head=D.head, accent=D.accent or RED)
    buf = io.BytesIO()
    _TRADE_DRAW[layout](D, K, logo, buf)
    return buf.getvalue()


# ================================================================ reports
# A report is a dict:
#   title, ref (its own number), facts [(label, value)], highlights [(label, value)] for the
#   amount-first look, landscape, foot (small print), blocks [...]
# Block types: kv, table, money, h, p, li, bullets, images, verdict, sign, break.

def _r_head_ledger(M_, K, us, logo, page, total, W, H, M, top):
    """The controlled-document box: logo, title, document number, page. Repeats on every page."""
    def go(c):
        h = 21 * mm; y0 = H - top - h; iw = W - 2 * M
        c.setStrokeColor(K.ink); c.setLineWidth(0.8); c.rect(M, y0, iw, h)
        a, b = 27 * mm, iw - 60 * mm
        c.setLineWidth(0.5); c.line(M + a, y0, M + a, y0 + h); c.line(M + b, y0, M + b, y0 + h)
        if us.logo:
            im = _logo(logo, 22 * mm, 17 * mm); im.wrap(1, 1)
            if isinstance(im, Image):
                im.drawOn(c, M + (a - im.drawWidth) / 2, y0 + (h - im.drawHeight) / 2)
        mid = [K.p(us.name, 9.5, bold=True, align=1, after=2), K.p(M_["title"], 12.5, bold=True, align=1)]
        th = _height(mid, b - a - 8); y = y0 + (h + th) / 2
        for f in mid:
            _w, fh = f.wrap(b - a - 8, 99 * mm); f.drawOn(c, M + a + 4, y - fh); y -= fh + f.getSpaceAfter()
        rows = ([("No.", M_["ref"])] if M_.get("ref") else []) + [(l, v) for l, v in M_["facts"] if v][:3 if M_.get("ref") else 4]
        rows = rows[:3] + [("Page", f"{page} of {total}")]
        rh = h / len(rows)
        for i, (l, v) in enumerate(rows):
            y = y0 + h - (i + 1) * rh
            if i < len(rows) - 1:
                c.line(M + b, y, M + iw, y)
            c.setFillColor(SOFT); c.setFont(K.r, 6.6); c.drawString(M + b + 4, y + rh / 2 - 2.3, l)
            c.setFillColor(K.ink)
            fs = 8
            while K.w(str(v), fs, True) > 60 * mm - 21 * mm - 6 and fs > 5:
                fs -= 0.2
            c.setFont(K.b, fs); c.drawString(M + b + 21 * mm, y + rh / 2 - 2.6, str(v))
    return go


def render_report(layout: str, R: Dict[str, Any], company: Dict[str, Any], fonts: Tuple[str, str], logo: str) -> bytes:
    us = prepare("", "", "", "", "", [], {}, company=company or {}).us
    K = Kit(fonts)
    land = bool(R.get("landscape"))
    W, H = landscape(A4) if land else A4
    acc = RED
    M = {"letterhead": 12 * mm, "clean": 18 * mm if not land else 14 * mm, "ledger": 11 * mm, "summary": 14 * mm}[layout]
    facts = [(l, str(v)) for l, v in R.get("facts", []) if str(v if v is not None else "").strip()]
    R = {**R, "facts": facts}
    ref = R.get("ref") or ""
    iw = W - 2 * M
    story: List[Flowable] = []

    # ---- page furniture
    if layout == "letterhead":
        hh, fh = letterhead_height(); top, bottom = hh + 2 * mm, fh
        chrome = lambda c, i, n: draw_letterhead(c, us, K, logo, i, n, W, H)
        first_top = top
    elif layout == "ledger":
        top, bottom = 8 * mm + 21 * mm + 4 * mm, 17 * mm
        first_top = top
        where = "   ·   ".join(f"{n}: {a}" if n else a for n, a in us.units)
        line = "   ·   ".join(x for x in (us.gstin and f"GSTIN {us.gstin}", us.phone, us.email, us.state, us.udyam and f"UDYAM {us.udyam}") if x)

        def chrome(c, i, n):
            _r_head_ledger(R, K, us, logo, i, n, W, H, M, 8 * mm)(c)
            y = 14.4 * mm
            for t in (where, line):
                f = K.p(t, 6.4); _w, fh = f.wrap(iw, 99); f.drawOn(c, M, y - fh); y -= fh + 0.6
    elif layout == "clean":
        top, bottom = 21 * mm, 23 * mm
        first_top = 34 * mm
        addr = "   ·   ".join(f"{n}: {a}" if n else a for n, a in us.units)
        line = "   ·   ".join(x for x in (us.phone, us.email, us.gstin and f"GSTIN {us.gstin}", us.state, us.udyam and f"UDYAM {us.udyam}") if x)

        def chrome(c, i, n):
            if i == 1:
                c.setFillColor(K.head); c.setFont(K.b, 13); c.drawString(M, H - 18 * mm, us.name)
                c.setFillColor(acc); c.rect(M, H - 22 * mm, 14 * mm, 0.9 * mm, stroke=0, fill=1)
                if us.logo:
                    im = _logo(logo, us.logo_w, us.logo_h); im.wrap(1, 1)
                    if isinstance(im, Image):
                        im.drawOn(c, W - M - im.drawWidth, H - 9 * mm - im.drawHeight)
            else:
                c.setFillColor(K.head); c.setFont(K.b, 8.4); c.drawString(M, H - 14 * mm, us.name)
                c.setFont(K.r, 8); c.drawRightString(W - M, H - 14 * mm, " ".join(x for x in (R["title"], ref) if x))
                c.setLineWidth(0.6); c.setStrokeColor(K.head); c.line(M, H - 16 * mm, W - M, H - 16 * mm)
            c.setStrokeColor(K.head); c.setLineWidth(0.5); c.line(M, 18.6 * mm, W - M, 18.6 * mm)
            y = 17 * mm
            for t in (addr, line):
                f = K.p(t, 6.4); _w, fh = f.wrap(iw - 22 * mm, 99); f.drawOn(c, M, y - fh); y -= fh + 1
            c.setFillColor(CHAR); c.setFont(K.r, 7); c.drawRightString(W - M, 14.6 * mm, f"Page {i} of {n}")
    else:  # summary
        top, bottom = 17 * mm, 13 * mm
        first_top = 9 * mm

        def chrome(c, i, n):
            c.setFillColor(acc); c.rect(0, H - 2.4 * mm, W, 2.4 * mm, stroke=0, fill=1)
            if i > 1:
                c.setFillColor(K.head); c.setFont(K.b, 8.4); c.drawString(M, H - 11 * mm, us.name)
                c.setFont(K.r, 8); c.drawRightString(W - M, H - 11 * mm, " ".join(x for x in (R["title"], ref) if x))
                c.setLineWidth(0.6); c.setStrokeColor(K.head); c.line(M, H - 13 * mm, W - M, H - 13 * mm)
            c.setFillColor(CHAR); c.setFont(K.r, 7); c.drawRightString(W - M, 7 * mm, f"Page {i} of {n}")

    # ---- title and facts
    def fact_grid(rows, per=2, ruled=False):
        if not rows:
            return
        cells: List[Flowable] = []
        for l, v in rows:
            cells += [K.p(l, 7.8, color=SOFT), K.p(v, 8.2, bold=True)]
        while len(cells) % (per * 2):
            cells.append("")
        lw = 30 * mm if per == 2 else 26 * mm
        g = [cells[i:i + per * 2] for i in range(0, len(cells), per * 2)]
        st = _pad(4 if ruled else 0, 2.4)
        st += ([("BOX", (0, 0), (-1, -1), 0.6, K.ink), ("INNERGRID", (0, 0), (-1, -1), 0.4, K.ink)] if ruled
               else [("LINEBELOW", (0, 0), (-1, -1), 0.3, RULE), ("RIGHTPADDING", (0, 0), (-1, -1), 5)])
        story.append(_tbl(g, [lw, iw / per - lw] * per, st)); story.append(Spacer(1, 4 * mm))
    per = 3 if land else 2
    refs = [("No.", ref)] if ref else []
    if layout == "letterhead":
        story += [K.p(R["title"].upper(), 15, bold=True, color=K.head, after=2.4 * mm)]
        fact_grid(refs + facts, per)
    elif layout == "clean":
        story += [K.p(" ".join(x for x in (R["title"], ref) if x), 16, bold=True, color=K.head, after=3 * mm)]
        fact_grid(facts, per)
    elif layout == "ledger":
        fact_grid(facts[2 if ref else 3:], per, True)
    else:
        lw = us.logo_w if us.logo else 0.1
        story += [_tbl([[_logo(logo, lw, us.logo_h) if us.logo else "", _us_lines(SimpleNamespace(us=us), K, 7.2, name_size=12),
                         [K.p(R["title"], 15, bold=True, align=2, lead=18)] + ([K.p(ref, 8, align=2)] if ref else [])]],
                       [lw + 4 * mm, iw - lw - 4 * mm - 58 * mm, 58 * mm]), Spacer(1, 4 * mm)]
        hi = R.get("highlights") or []
        if hi:
            cells = [[K.p(l, 7.2, color=SOFT), K.p(v, 11.5, bold=True, color=acc if i == 0 else K.head, lead=15)] for i, (l, v) in enumerate(hi)]
            story += [_tbl([cells], [iw / len(hi)] * len(hi), _pad(7, 5) + [("BACKGROUND", (0, 0), (-1, -1), _tint(acc, 0.93)), ("LINEBEFORE", (0, 0), (0, 0), 3, acc), ("LINEAFTER", (0, 0), (-2, 0), 0.5, colors.white)]), Spacer(1, 4 * mm)]
        shown = {l for l, _v in hi}
        fact_grid([f for f in facts if f[0] not in shown], per)

    # ---- table looks
    def look(nrows, foot=False):
        if layout == "ledger":
            st = [("GRID", (0, 0), (-1, -1), 0.45, K.ink), ("LINEBELOW", (0, 0), (-1, 0), 0.9, K.ink)]
        elif layout == "letterhead":
            st = [("BACKGROUND", (0, 0), (-1, 0), CHAR), ("LINEBELOW", (0, 1), (-1, -1), 0.3, RULE)]
        elif layout == "summary":
            st = [("BACKGROUND", (0, 0), (-1, 0), _tint(acc, 0.86)), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F5F6F8")])]
        else:
            st = [("LINEBELOW", (0, 0), (-1, 0), 0.8, K.head), ("LINEBELOW", (0, 1), (-1, -1), 0.3, RULE)]
        return st
    hcol = colors.white if layout == "letterhead" else K.head

    def heading(t, size=10):
        if layout == "ledger":
            return K.p(t, size - 0.6, bold=True, before=6, after=3)
        return K.p(t, size, bold=True, color=acc if layout in ("letterhead", "summary") else K.head, before=7, after=3)

    for b in R.get("blocks", []):
        t = b["t"]
        if t == "break":
            story.append(PageBreak()); continue
        if t == "h":
            story.append(CondPageBreak(18 * mm))
            story.append(K.raw(b["html"], {1: 12, 2: 10.6, 3: 9.8}.get(b.get("level", 2), 10.6), bold=True,
                               color=acc if (layout in ("letterhead", "summary") and b.get("level", 2) < 3) else K.head, before=7, after=3))
            continue
        if t == "p":
            story.append(K.raw(b["html"], b.get("size", 9.2), lead=b.get("size", 9.2) * 1.38, after=3)); continue
        if t == "li":
            story.append(Paragraph("•&nbsp;&nbsp;" + b["html"], K.style(9.2, lead=12.7, after=2, left=10))); continue
        if t == "bullets":
            items = [str(x) for x in (b.get("items") or []) if str(x).strip()]
            if items:
                story.append(heading(b["heading"]))
                story += [Paragraph("•&nbsp;&nbsp;" + _esc(x), K.style(9, lead=12, after=1.5, left=10)) for x in items]
            continue
        if t == "images":
            ims = []
            n = max(1, len(b["items"]))
            for png, lab in b["items"]:
                im = _b64img(png, min(b.get("maxw", 170 * mm), (iw - 6 * mm) / n), b.get("maxh", 75 * mm))
                if im is not None:
                    ims.append([im, K.p(lab, 7.6, align=1, color=SOFT)] if lab else [im])
            if ims:
                story.append(KeepTogether([heading(b["heading"]), _tbl([ims], [iw / len(ims)] * len(ims), _pad(3, 2) + [("ALIGN", (0, 0), (-1, -1), "CENTER")])]))
            continue
        if t == "verdict":
            col = {"PASS": colors.HexColor("#15803D"), "FAIL": RED}.get(b["value"], colors.HexColor("#8A6D00"))
            story += [Spacer(1, 3 * mm), K.raw(f"{_esc(b['label'])}: {_esc(b['value'])}", 11.5, bold=True, color=col)]
            continue
        if t == "sign":
            labs = b["labels"]
            story.append(KeepTogether([Spacer(1, 16 * mm), _tbl([[K.p(l, 8.4, bold=True, align=1) for l in labs]], [iw / len(labs)] * len(labs),
                                       _pad(4, 3) + ([("LINEABOVE", (0, 0), (-1, 0), 0.5, K.ink)] if layout != "ledger" else [("BOX", (0, 0), (-1, -1), 0.6, K.ink), ("INNERGRID", (0, 0), (-1, -1), 0.4, K.ink)]))]))
            continue
        if t == "kv":
            if b.get("heading"):
                story.append(CondPageBreak(20 * mm)); story.append(heading(b["heading"]))
            rows = [[K.p(k, 8.8, bold=True), K.p(v if str(v if v is not None else "").strip() else "-", 8.8)] for k, v in b["rows"]]
            st = _pad(5 if layout != "clean" else 0, 3.4)
            if layout == "ledger":
                st += [("GRID", (0, 0), (-1, -1), 0.45, K.ink)]
            else:
                st += [("LINEBELOW", (0, 0), (-1, -1), 0.3, RULE)] + ([("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F4F5F7"))] if layout != "clean" else [])
            story.append(_tbl(rows, [46 * mm, iw - 46 * mm], st, splitInRow=1))
            continue
        if t == "money":       # P&L and balance sheet lines: (label, value or None, bold)
            rows, st = [], _pad(5, 3.6)
            for i, (lab, val, bold) in enumerate(b["rows"]):
                blank = val is None or val == ""
                ind = len(lab) - len(lab.lstrip())
                rows.append([K.p(lab.strip(), 9.2, bold=bold, left=ind * 3), K.p("" if blank else _money(_f(val)), 9.2, bold=bold, align=2)])
                if not lab.strip() and blank:
                    st += [("TOPPADDING", (0, i), (-1, i), 1), ("BOTTOMPADDING", (0, i), (-1, i), 1)]
                    continue
                if bold and blank:
                    st += [("BACKGROUND", (0, i), (-1, i), CHAR if layout == "letterhead" else _tint(acc, 0.86) if layout == "summary" else colors.HexColor("#F0F1F3"))]
                    if layout == "letterhead":
                        rows[-1][0] = K.p(lab.strip(), 9.2, bold=True, color=colors.white)
                elif bold:
                    st += [("LINEABOVE", (0, i), (-1, i), 0.9, K.head)]
                if layout != "ledger":
                    st.append(("LINEBELOW", (0, i), (-1, i), 0.3, RULE))
            if layout == "ledger":
                st += [("BOX", (0, 0), (-1, -1), 0.8, K.ink), ("INNERGRID", (0, 0), (-1, -1), 0.4, K.ink)]
            story.append(_tbl(rows, [iw - 52 * mm, 52 * mm], st)); continue
        if t == "table":
            if b.get("heading"):
                story.append(CondPageBreak(24 * mm)); story.append(heading(b["heading"]))
            size = b.get("size", 7.8); al = b.get("align") or ["L"] * len(b["head"])
            am = {"L": 0, "C": 1, "R": 2}
            ws = b.get("widths") or [1] * len(b["head"]); tot = float(sum(ws)); ws = [iw * w / tot for w in ws]
            data = [[K.raw(h, size, bold=True, align=am[a], color=hcol) if b.get("head_raw") else K.p(h, size, bold=True, align=am[a], color=hcol) for h, a in zip(b["head"], al)]]
            for r in b["rows"]:
                cells = []
                for x, a in zip(r, al):
                    col = {"PASS": colors.HexColor("#15803D"), "FAIL": RED}.get(x) if b.get("verdicts") else None
                    cells.append(K.raw(x, size, align=am[a]) if b.get("raw") else K.p(x, size, align=am[a], bold=col is not None, color=col))
                data.append(cells)
            st = _pad(3.4, b.get("vpad", 2.6)) + look(len(data)) + [("VALIGN", (0, 0), (-1, -1), "MIDDLE" if b.get("middle") else "TOP")]
            if b.get("empty"):       # blank rows left for handwriting need their boxes whatever the look
                st += [("GRID", (0, 0), (-1, -1), 0.4, K.ink if layout == "ledger" else RULE)]
            story.append(_tbl(data, ws, st, repeatRows=1, rowHeights=b.get("heights"), **({} if b.get("heights") else {"splitInRow": 1})))
            story.append(Spacer(1, 2 * mm))
    if R.get("foot"):
        story += [Spacer(1, 4 * mm), K.p(R["foot"], 7.4, color=SOFT)]
    buf = io.BytesIO()
    _pages(buf, story, _two(PageTemplate("first", [_frame(M, bottom, iw, H - first_top - bottom)], pagesize=(W, H)),
                            PageTemplate("later", [_frame(M, bottom, iw, H - top - bottom)], pagesize=(W, H))),
           " ".join(x for x in (R["title"], ref) if x), us.name, chrome, (W, H))
    return buf.getvalue()


# ---------------------------------------------------------------- report models
def statement_model(stmt: Dict[str, Any], company: Dict[str, Any], date_from="", date_to="") -> Dict[str, Any]:
    party = stmt.get("party") or {}

    def bal(v):
        v = _f(v)
        return f"{abs(v):,.2f} {'Dr' if v > 0 else ('Cr' if v < 0 else '')}".strip()
    tx = stmt.get("transactions") or []
    rows = [[str(i), str(t.get("date", ""))[:10], t.get("type", ""), t.get("ref", "") or "-", _money(_f(t["debit"])) if t.get("debit") else "",
             _money(_f(t["credit"])) if t.get("credit") else "", bal(t.get("running", 0))] for i, t in enumerate(tx, 1)]
    label = "Supplier" if stmt.get("kind") == "supplier" else "Customer"
    return {"title": "Account Statement", "ref": "",
            "facts": [(label, party.get("name", "")), ("Period", f"{date_from or 'Beginning'} to {date_to or 'Today'}"), ("GSTIN", party.get("gstin") or ""),
                      ("Opening Balance", bal(stmt.get("opening_balance"))), ("Closing Balance", bal(stmt.get("closing_balance")))],
            "highlights": [("Closing Balance", bal(stmt.get("closing_balance"))), ("Opening Balance", bal(stmt.get("opening_balance"))),
                           ("Total debit", _money(sum(_f(t.get("debit")) for t in tx))), ("Total credit", _money(sum(_f(t.get("credit")) for t in tx)))],
            "blocks": [{"t": "table", "head": ["#", "Date", "Type", "Reference", "Debit", "Credit", "Balance"], "rows": rows,
                        "widths": [8, 20, 28, 40, 27, 27, 32], "align": ["C", "L", "L", "L", "R", "R", "R"], "size": 8}],
            "foot": f"Computed live from posted documents — {company.get('company_name') or 'Denplex Engineering Company'}"}


def money_model(title: str, rows, sub: str = "") -> Dict[str, Any]:
    pick = {"Profit & Loss Statement": ["Net Profit", "Gross Profit", "Sales (net of returns)"],
            "Balance Sheet": ["Total Assets", "Total Liabilities", "Total Equity"]}.get(title, [])
    vals = {str(l).strip(): v for l, v, _b in rows}
    lab, _s, val = sub.partition(": ")
    if not val:
        lab, val = ("As of", sub[6:]) if sub.startswith("As of ") else ("Period", sub)
    return {"title": title, "ref": "", "facts": [(lab, val)],
            "highlights": [(k, _rs(_f(vals[k]))) for k in pick if k in vals],
            "blocks": [{"t": "money", "rows": rows}], "foot": "Computed live from posted documents — Denplex Engineering Company"}


def qc_model(q: Dict[str, Any]) -> Dict[str, Any]:
    dims, samples = q.get("dimensions") or [], (q.get("samples") or [])[:10]
    blocks: List[Dict[str, Any]] = []
    N = 9
    chunks = [dims[i:i + N] for i in range(0, len(dims), N)] or [[]]
    for ci, ch in enumerate(chunks):
        head = ["Dimensions & Tolerances<br/>Specified in the Drawing"] + [_esc(d.get("label", "-")) for d in ch] + ["QC Result<br/>PASS / FAIL", "Sign"]
        rows = [["ACTUAL MEASURED DIMENSIONS"] + [str(d.get("raw_spec") or "-") for d in ch] + ["", ""]]
        for si in range(10):
            s = samples[si] if si < len(samples) else {}
            me = s.get("measurements") or []
            vals = [me[ci * N + di] if ci * N + di < len(me) else None for di in range(len(ch))]
            rows.append([str(si + 1)] + ["" if v is None else str(v) for v in vals] + [(s.get("result") or "").upper(), s.get("sign") or ""])
        blocks.append({"t": "table", "head": head, "head_raw": True, "rows": rows, "widths": [42] + [185.0 / max(len(ch), 1)] * len(ch) + [24, 16],
                       "align": ["C"] * (len(ch) + 3), "heights": [10.5 * mm] + [7.6 * mm] + [7.2 * mm] * 10, "middle": True, "empty": True, "verdicts": True})
        if ci < len(chunks) - 1:
            blocks.append({"t": "break"})
    blocks.append({"t": "verdict", "label": "Overall Result", "value": (q.get("overall_result") or "pending").upper()})
    inv = "  /  ".join(str(x) for x in (q.get("invoice_no"), q.get("invoice_date")) if x)
    return {"title": "Quality Inspection Report", "ref": str(q.get("report_no") or q.get("code") or "-"), "landscape": True,
            "facts": [("Date", q.get("inspection_date") or "-"), ("Part Number", q.get("part_number") or "-"), ("Part Name", q.get("part_name") or "-"),
                      ("Drawing Name", q.get("drawing_name") or "-"), ("Supplier", q.get("supplier_name") or "-"), ("Invoice No. & Date", inv or "-"),
                      ("Inspector", q.get("inspector_name") or "-")], "blocks": blocks}


def record_model(title: str, code, doc_no: str, sections) -> Dict[str, Any]:
    """NCR and CAPA. `sections` is what _iso_record_pdf already takes."""
    return {"title": title, "ref": str(code or "-"), "facts": [("Doc No", doc_no)],
            "blocks": [{"t": "kv", "heading": h, "rows": rows} for h, rows in sections] + [{"t": "sign", "labels": ["Prepared By", "Approved By"]}]}


def iso_model(d: Dict[str, Any], blocks_in, inline: Callable[[str], str]) -> Dict[str, Any]:
    out: List[Dict[str, Any]] = []
    for b in blocks_in:
        if b[0] == "h":
            out.append({"t": "h", "level": b[1], "html": inline(b[2])})
        elif b[0] == "p":
            out.append({"t": "p", "html": inline(b[1])})
        elif b[0] == "li":
            out.append({"t": "li", "html": inline(b[2])})
        elif b[0] == "table" and b[1]:
            n = max(len(r) for r in b[1]) or 1
            rows = [[inline(c) for c in list(r) + [""] * (n - len(r))] for r in b[1]]
            out.append({"t": "table", "head": rows[0], "head_raw": True, "raw": True, "rows": rows[1:], "size": 8.6, "vpad": 3})
    return {"title": d.get("title") or "Document", "ref": "", "facts": [("Doc No", d.get("code") or ""), ("Category", d.get("category") or ""), ("Rev", str(d.get("revision", 0)))], "blocks": out}


def register_model(t: Dict[str, Any], cols, entries) -> Dict[str, Any]:
    head = ["Date"] + [str(c.get("label", c.get("key", ""))) for c in cols]
    rows = [[str(e.get("date") or "")[:10]] + [str((e.get("data") or {}).get(c.get("key"), "") or "") for c in cols] for e in entries]
    if not rows:
        rows = [["No entries yet"] + [""] * len(cols)]
    # the date needs little; long columns get more, within reason
    ws = [1.0] + [min(3.0, max(1.0, max([len(h)] + [len(r[i + 1]) for r in rows[:200]]) / 14.0)) for i, h in enumerate(head[1:])]
    return {"title": t.get("name") or "Register", "ref": "", "landscape": True,
            "facts": [("Doc No", t.get("code") or ""), ("Dept", t.get("department") or ""), ("Frequency", str(t.get("frequency") or "").replace("_", " "))],
            "blocks": [{"t": "table", "head": head, "rows": rows, "widths": ws, "size": 7.6}]}


def fixture_model(body: Dict[str, Any]) -> Dict[str, Any]:
    c, meta = (body or {}).get("concept") or {}, (body or {}).get("meta") or {}
    labs = ["Isometric", "Top", "Right"]
    B: List[Dict[str, Any]] = []
    fx = [v for v in ((body or {}).get("fixture_cad_views_base64") or [])[:3] if v]
    if fx:
        B.append({"t": "images", "heading": "Proposed fixture — 3D concept render", "items": list(zip(fx, labs))})
    part = [v for v in ((body or {}).get("cad_views_base64") or [])[:3] if v]
    if part:
        B.append({"t": "images", "heading": "Actual part — rendered from the uploaded 3D file", "items": list(zip(part, labs)), "maxh": 50 * mm})
    if not fx and (body or {}).get("sketch_png_base64"):
        B.append({"t": "images", "heading": "Concept sketch (AI schematic — not to scale)", "items": [(body["sketch_png_base64"], "")], "maxh": 110 * mm})

    def text(h, v):
        if v:
            B.extend([{"t": "h", "level": 2, "html": h}, {"t": "p", "html": _esc(v)}])
    text("Summary", c.get("summary")); text("Locating scheme (3-2-1)", c.get("locating_scheme"))
    for h, k in (("Locators", "locators"), ("Clamping", "clamping"), ("Supports", "supports")):
        B.append({"t": "bullets", "heading": h, "items": c.get(k)})
    text("Base plate", c.get("base_plate")); text("Actuation", c.get("actuation"))
    if c.get("standard_components"):
        B.append({"t": "table", "heading": "Standard components (BOM)", "head": ["Item", "Qty", "Note"], "widths": [70, 20, 80],
                  "rows": [[str(x.get("item", "")), str(x.get("qty", "")), str(x.get("note", ""))] for x in c["standard_components"]]})
    for h, k in (("Access &amp; clearance", "access_and_clearance"), ("Distortion / risks", "distortion_risks"), ("Inspection points", "inspection_points")):
        B.append({"t": "bullets", "heading": html.unescape(h), "items": c.get(k)})
    eb = c.get("estimated_build") or {}
    if eb:
        text("Estimated build", f"Approx cost ₹{eb.get('cost_inr', '-')} · lead time {eb.get('time_days', '-')} days")
    text("Assumptions", c.get("assumptions"))
    return {"title": "Fixture Concept Brief", "ref": "", "facts": [("Part", meta.get("part_name") or ""), ("Fixture type", c.get("fixture_type") or "")], "blocks": B,
            "foot": "AI-generated concept — engineer review required before design release."}
