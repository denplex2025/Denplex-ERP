"""The PDF layouts people choose in Settings: every layout draws every document it is offered for,
with the figures of the document in it.
Run: cd backend && python -m pytest tests/test_pdf_layouts.py"""
import ast
import os
import re
import sys
from typing import Any, Dict, List, Optional  # noqa: F401  (names the extracted functions use)

import pypdfium2 as pdfium
import pytest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
import pdf_layouts as L  # noqa: E402
import pdf_samples as S  # noqa: E402

LOGO = os.path.join(HERE, "..", "logo.png")
FONTS = ("Helvetica", "Helvetica-Bold")
COMPANY = {
    "company_name": "Denplex Engineering Company", "company_gstin": "24AAAAA0000A1Z5", "company_state": "24-Gujarat",
    "company_units": [{"name": "Unit 1", "address": "Shed 000, Sample Estate, Gandhinagar 382721"},
                      {"name": "Unit 2", "address": "Shed 000, Sample Estate, Vatva, Ahmedabad 382445"}],
    "company_phone": "+91 00000 00000", "company_email": "sample@example.com", "bank_name": "Sample Bank",
    "bank_account_no": "0000 0000 0000", "bank_ifsc": "SMPL0000000", "invoice_terms": "1) Sample term one\n2) Sample term two",
}
TRADE = [(d, la, sc) for d in L.TRADE_KEYS for la in L._BY_KEY[d]["layouts"] if la != L.CLASSIC for sc in S.SCENARIOS]


def _server_totals():
    """The real invoice arithmetic, lifted out of server.py, which needs a database to import."""
    with open(os.path.join(HERE, "..", "server.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    keep = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("compute_invoice_totals", "_resolve_charges")]
    ns: Dict[str, Any] = {"Dict": Dict, "List": List, "Any": Any, "Optional": Optional}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "server.py", "exec"), ns)
    return ns["compute_invoice_totals"]


TOTALS = _server_totals()


def _read(pdf):
    doc = pdfium.PdfDocument(pdf)
    try:
        return re.sub(r"\s+", "", "".join(doc[i].get_textpage().get_text_range() for i in range(len(doc)))), len(doc)
    finally:
        doc.close()


def _trade(doc_type, layout, scenario, **over):
    kw = {**S.sample_trade(doc_type, scenario, COMPANY, TOTALS), **over}
    return L.render_trade(layout, L.prepare(**kw, words=lambda n, loc: "Sample words only"), FONTS, LOGO), kw


@pytest.mark.parametrize("doc_type,layout,scenario", TRADE)
def test_trade_documents(doc_type, layout, scenario):
    pdf, kw = _trade(doc_type, layout, scenario)
    text, pages = _read(pdf)
    assert re.sub(r"\s+", "", kw["code"]) in text
    if doc_type not in ("delivery_challan", "job_work_out"):
        assert f"{round(float(kw['totals']['total'])):,}.00" in text      # the print rounds to the rupee
    for line in kw["lines"]:
        assert line["item_code"] in text                     # no line is lost on a page break
    if doc_type == "invoice":
        assert COMPANY["company_gstin"] in text and kw["party_extra"]["gstin"] in text
        assert ("IGST" in text) if scenario == "interstate" else ("CGST" in text and "SGST" in text)
    if scenario == "long":
        assert pages > 1 or layout == "compact"              # "Long list" can hold 45 lines on one page
    else:
        assert pages <= 2


@pytest.mark.parametrize("layout", [x for x in L._BY_KEY["invoice"]["layouts"] if x != L.CLASSIC])
def test_markup_in_names_is_printed_as_text(layout):
    text, _ = _read(_trade("invoice", layout, "typical", party_name="A <b>& Sons</b> <img src=x>")[0])
    assert "A<b>&Sons</b><imgsrc=x>" in text


def _reports():
    sc = "typical"
    return {
        "party_statement": L.statement_model(S.sample_statement(sc), COMPANY, "2026-04-01", "2026-12-26"),
        "qc_report": L.qc_model(S.sample_qc(sc)),
        "fixture_brief": L.fixture_model(S.sample_fixture(sc)),
        "register": L.register_model(*(S.sample_register(sc)[k] for k in ("t", "cols", "entries"))),
    }


@pytest.mark.parametrize("doc_type", ["party_statement", "qc_report", "fixture_brief", "register"])
def test_reports(doc_type):
    for layout in L._BY_KEY[doc_type]["layouts"]:
        if layout != L.CLASSIC:
            text, pages = _read(L.render_report(layout, _reports()[doc_type], COMPANY, FONTS, LOGO))
            assert pages >= 1 and len(text) > 200


def test_choices():
    assert all(d["layouts"][0] == L.CLASSIC for d in L.DOC_TYPES)     # today's print is always there, and first
    assert L.valid_layout("invoice", None) == L.CLASSIC
    assert L.valid_layout("invoice", "no such layout") == L.CLASSIC
    assert L.valid_layout("ncr", "sidepanel") == L.CLASSIC            # not offered for this document
    assert L.valid_layout("invoice", "ledger") == "ledger"
