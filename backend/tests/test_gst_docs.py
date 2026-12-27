"""The GST particulars every document prints, in the original layout and in the new ones, and the
tax arithmetic behind them.
Run: cd backend && python -m pytest tests/test_gst_docs.py"""
import ast
import base64
import contextvars
import html as _htmlmod
import io
import logging
import os
import re
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pypdfium2 as pdfium
import pytest
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
import gst_docs as G  # noqa: E402
import pdf_layouts as L  # noqa: E402
import pdf_samples as S  # noqa: E402

pdfmetrics.registerFont(TTFont("TLato", str(BACKEND / "fonts/Lato-Regular.ttf")))
pdfmetrics.registerFont(TTFont("TLato-B", str(BACKEND / "fonts/Lato-Bold.ttf")))
pdfmetrics.registerFontFamily("TLato", normal="TLato", bold="TLato-B", italic="TLato", boldItalic="TLato-B")

COMPANY = {"company_name": "Denplex Engineering Company", "company_gstin": "24AAAAA0000A1Z5", "company_state": "24-Gujarat",
           "company_address": "Sample Estate, Gandhinagar", "company_lut_no": "AD24SAMPLE"}


def _server():
    """The real functions, lifted out of server.py, which needs a database to import."""
    names = {"compute_invoice_totals", "_resolve_charges", "_build_doc_pdf", "_clamp_mm", "_fmt_ddmmyyyy", "_amount_in_words",
             "_upi_qr_png", "_plain_qr_png", "_pdf_copies", "_build_gstr1", "_max_line_rate", "_line_taxable", "_date10", "_with_gst"}
    tree = ast.parse((BACKEND / "server.py").read_text(encoding="utf-8"))
    ns: Dict[str, Any] = {
        "Any": Any, "Dict": Dict, "List": List, "Optional": Optional, "Tuple": Tuple, "io": io, "re": re, "base64": base64,
        "_htmlmod": _htmlmod, "logging": logging, "datetime": datetime, "colors": colors, "A4": A4, "ParagraphStyle": ParagraphStyle,
        "getSampleStyleSheet": getSampleStyleSheet, "mm": mm, "Paragraph": Paragraph, "SimpleDocTemplate": SimpleDocTemplate,
        "Spacer": Spacer, "Table": Table, "TableStyle": TableStyle, "_pl": L, "_ps": S, "_gst": G, "ROOT_DIR": BACKEND,
        "_font_for_invoice": lambda _f: ("TLato", "TLato-B"), "_PDF_FONT_BOLD": "TLato-B", "_PDF_FONT_REGULAR": "TLato",
        "_layout_override": contextvars.ContextVar("o", default="test"), "_preview_lock": threading.Lock()}
    body = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    exec(compile(ast.Module(body=body, type_ignores=[]), "server.py", "exec"), ns)
    return ns


SRV = _server()
COMPUTE = SRV["compute_invoice_totals"]


def _read(pdf):
    doc = pdfium.PdfDocument(pdf)
    try:
        return re.sub(r"\s+", "", "".join(doc[i].get_textpage().get_text_range() for i in range(len(doc)))), len(doc)
    finally:
        doc.close()


def _print(doc_type, scenario, layout, **over):
    kw = {**S.sample_trade(doc_type, scenario, COMPANY, COMPUTE), **over}
    kw["tpl"] = {**(over.get("tpl") or {}), "pdf_layout": layout}
    return _read(SRV["_build_doc_pdf"](**kw))[0], kw


def _has(text, words):
    return re.sub(r"\s+", "", words) in text


EVERY = L._BY_KEY["invoice"]["layouts"]


# ---------------------------------------------------------------- what each document prints
@pytest.mark.parametrize("layout", EVERY)
def test_invoice_says_whether_reverse_charge_applies(layout):
    for scenario, taxes in (("typical", ("CGST", "SGST")), ("interstate", ("IGST",))):
        text, _ = _print("invoice", scenario, layout)
        assert _has(text, "Reverse Charge:No") or _has(text, "Reverse Charge No")
        assert all(t in text for t in taxes)
    assert _has(text, "33-Tamil Nadu")


@pytest.mark.parametrize("layout", EVERY)
def test_reverse_charge_invoice_leaves_the_tax_out_of_the_total(layout):
    text, kw = _print("invoice", "reverse_charge", layout)
    assert _has(text, "Tax is payable by the recipient under reverse charge")
    t = kw["totals"]
    before_tax = t["subtotal"] + t["charges_total"]
    assert t["gst_total"] == 0 and t["total"] == pytest.approx(before_tax)
    assert f"{round(before_tax):,}.00" in text


@pytest.mark.parametrize("layout", EVERY)
def test_export_invoice(layout):
    text, kw = _print("invoice", "export", layout)
    assert _has(text, G.ENDORSE_LUT)
    assert "Germany" in text and "AD240000000000X" in text
    assert "CGST" not in text and "IGST" not in text
    assert kw["totals"]["gst_total"] == 0


@pytest.mark.parametrize("layout", EVERY)
def test_other_documents(layout):
    credit, _ = _print("credit_note", "typical", layout)
    assert "SAMPLE/26-27/0101" in credit and "01-12-2026" in credit                 # rule 53: the invoice it corrects
    assert not _has(credit, "Reverse Charge")
    order, _ = _print("purchase_order", "interstate", layout)
    assert "IGST" in order and "CGST" not in order
    challan, kw = _print("job_work_out", "interstate", layout)
    assert _has(challan, "ORIGINAL FOR CONSIGNEE") and _has(challan, "33-Tamil Nadu")
    value = sum(l["qty_sent"] * l["material_value"] for l in kw["lines"])
    assert f"{round(value):,}.00" in challan                                        # rule 55: the value of the goods
    assert f"{sum(l['qty_sent'] for l in kw['lines']):g}" in challan
    bill, _ = _print("invoice", "typical", layout, doc_meta={"invoice_type": "non_gst", "taxed": False}, title="Bill of Supply")
    assert not _has(bill, "Reverse Charge") and "CGST" not in bill


def test_an_old_invoice_without_the_new_fields_still_prints():
    old = {"customer_gstin": "27AAAAA0000A1Z5", "is_interstate": True, "place_of_supply": "Maharashtra", "igst": 18.0, "total": 118.0}
    party, meta = SRV["_with_gst"]("invoice", old, {"address": "Pune"}, COMPANY, {"payment_mode": "Credit"})
    assert party["state"] == "27-Maharashtra" and meta["payment_mode"] == "Credit"
    assert meta["gst_facts"] == [("Reverse Charge", "No")] and meta["taxed"] and not meta["gst_notices"]


# ---------------------------------------------------------------- arithmetic
def _doc(**kw):
    return {"lines": [{"qty": 10, "rate": 100, "gst_rate": 18, "discount_pct": 5, "hsn": "8466"}, {"qty": 1, "rate": 50, "gst_rate": 5, "hsn": "8466"}],
            "extra_charges": [{"name": "Freight", "amount": 200, "gst_rate": 18}], "is_interstate": False, **kw}


@pytest.mark.parametrize("over,cgst,sgst,igst,rcm,total", [
    ({}, 104.75, 104.75, 0, 0, 1409.5),
    ({"is_interstate": True}, 0, 0, 209.5, 0, 1409.5),
    ({"reverse_charge": True}, 0, 0, 0, 209.5, 1200),
    ({"reverse_charge": True, "is_interstate": True}, 0, 0, 0, 209.5, 1200),
    ({"invoice_type": "export"}, 0, 0, 0, 0, 1200),
    ({"invoice_type": "export", "export_tax": "igst"}, 0, 0, 209.5, 0, 1409.5),
    ({"invoice_type": "non_gst"}, 0, 0, 0, 0, 1200),
])
def test_totals(over, cgst, sgst, igst, rcm, total):
    d = G.apply_totals(_doc(**over), COMPUTE)
    assert (d["cgst"], d["sgst"], d["igst"]) == (cgst, sgst, igst)
    assert d["rcm_cgst"] + d["rcm_sgst"] + d["rcm_igst"] == pytest.approx(rcm)
    assert d["total"] == pytest.approx(total)
    assert d["is_interstate"] == (over.get("is_interstate", False) or over.get("invoice_type") == "export")


def test_turning_reverse_charge_off_clears_the_kept_tax():
    d = G.apply_totals(_doc(reverse_charge=True), COMPUTE)
    d["reverse_charge"] = False
    G.apply_totals(d, COMPUTE)
    assert d["rcm_cgst"] == 0 and d["total"] == pytest.approx(1409.5)


def test_tax_summary_adds_up_to_the_tax_charged():
    d = _doc()
    rows = G.tax_rows(d["lines"], d["extra_charges"], False)
    assert [(r["hsn"], r["cgst_rate"]) for r in rows] == [("8466", 9), ("8466", 2.5), ("Charges", 9)]      # one row per rate
    assert rows[0]["taxable"] == 950                                                                     # after discount
    assert sum(r["total_tax"] for r in rows) == pytest.approx(209.5)


def test_current_print_adds_up():
    """Sub total + tax + charges = total, with a discount and taxed freight."""
    d = G.apply_totals(_doc(), COMPUTE)
    pdf = SRV["_build_doc_pdf"]("Tax Invoice", "T-1", "Bill To", "Sample", "2026-12-27", d["lines"],
                                {"total": d["total"], "charges_total": d["charges_total"], "extra_charges": d["extra_charges"]}, company=COMPANY,
                                gst_breakup={k: d[k] for k in ("cgst", "sgst", "igst")}, doc_meta=G.print_meta("invoice", d, {}, COMPANY))
    text = _read(pdf)[0]
    assert "1,000.00" in text and "209.50" in text and "1,410.00" in text


def test_gstr1_counts_no_tax_on_reverse_charge_or_lut_exports():
    base = dict(customer_gstin="24AAAAA0000A1Z0", date="2026-12-01")
    docs = [G.apply_totals({**_doc(**o), **base}, COMPUTE) for o in ({}, {"reverse_charge": True}, {"invoice_type": "export"}, {"invoice_type": "export", "export_tax": "igst"})]
    out = SRV["_build_gstr1"](docs)
    assert [r["reverse_charge"] for r in out["b2b"]] == ["N", "Y", "N", "N"]
    assert sum(h["cgst"] + h["sgst"] + h["igst"] for h in out["hsn"]) == pytest.approx(2 * (171 + 2.5))


# ---------------------------------------------------------------- states and copies
def test_states():
    assert G.state_label("Gujarat ") == G.state_label("24") == G.state_label("24-gujarat") == "24-Gujarat"
    assert G.state_label("Outside India") == "Outside India"
    assert G.gstin_state("33AAAAA0000A1Z0") == "33-Tamil Nadu" and G.gstin_state("unregistered") == ""
    assert G.party_state({"state": "Gujarat", "gstin": "27AAAAA0000A1Z5"}) == "27-Maharashtra"


@pytest.mark.parametrize("doc,party,expect", [
    ({"is_interstate": False}, {"gstin": "27AAAAA0000A1Z5"}, False),      # what the document says wins
    ({"igst": 10}, {}, True),
    ({}, {"gstin": "27AAAAA0000A1Z5"}, True),                             # a quotation doesn't say
    ({}, {"state": "Gujarat"}, False),
    ({}, {}, False),
])
def test_interstate(doc, party, expect):
    assert G.interstate(doc, party, COMPANY) is expect


def test_three_marked_copies():
    assert G.copy_labels("challan", "all") == ["ORIGINAL FOR CONSIGNEE", "DUPLICATE FOR TRANSPORTER", "TRIPLICATE FOR CONSIGNER"]
    assert G.copy_labels("invoice", "") == ["ORIGINAL FOR RECIPIENT"] and G.copy_labels("invoice", "OFFICE COPY") == ["OFFICE COPY"]
    kw = S.sample_trade("invoice", "typical", COMPANY, COMPUTE)
    pdf = SRV["_pdf_copies"](G.copy_labels("invoice", "all"), lambda label: SRV["_build_doc_pdf"](**{**kw, "copy_label": label}))
    text, pages = _read(pdf)
    assert pages == 3 and all(_has(text, x) for x in G.COPIES["invoice"])
