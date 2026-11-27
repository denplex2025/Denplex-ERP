"""End-to-end test of the .docx adapter: real bytes -> header + lines + warnings.

extract_docx is the seam most likely to break quietly (a python-docx upgrade, a cell
whose paragraphs stop being joined with \\n, a letterhead table that stops being scanned
for header fields). A unit test on lists of strings would not catch any of those, so this
builds a genuine .docx in the shape of 086-2627 and runs the whole pipeline over it.

Expected figures are the ones verified against the PDF actually sent to Bosch:
33 priced lines, subtotal 16,85,080, and a footer that wrongly says 47 fixtures when the
quantity column sums to 55.
"""

import io
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from quote_parser import extract_docx, parse_quote_header, parse_quote_tables  # noqa: E402

docx = pytest.importorskip("docx", reason="python-docx is in requirements.txt")

# (qty, rate) for the 33 priced lines of 086-2627, transcribed from the sent PDF.
PRICED = [
    (1, 6600), (1, 35150), (1, 16500), (2, 21450), (2, 26200), (1, 9800), (2, 24650),
    (1, 17800), (1, 38500), (3, 29500), (3, 29600), (1, 13200), (1, 38400), (1, 33800),
    (1, 48600), (2, 21600), (2, 25500), (2, 29600), (4, 38120), (4, 37200), (3, 38200),
    (1, 54500), (2, 33300), (1, 14800), (1, 24600), (1, 28800), (1, 34550), (1, 13800),
    (2, 28500), (2, 54600), (2, 38700), (1, 32700), (1, 21600),
]
HDR = ["Sr. No.", "Engineering Description", "Photo", "Fixture", "Rate (INR)", "Total (INR)"]


def _build_docx() -> bytes:
    from docx import Document

    doc = Document()
    # Letterhead block: a 3-col table, as in the real file. Header fields must still be
    # found even though a table sits above them.
    lh = doc.add_table(rows=2, cols=3)
    lh.cell(0, 1).text = "DENPLEX ENGINEERING COMPANY\nJIGS & FIXTURES | PRECISION MACHINING"
    lh.cell(0, 2).text = "GST: 24AALFD1671P1Z2"

    doc.add_paragraph("To,\tDate: 25-11-2026")
    doc.add_paragraph("Mr.Hardik Thakkar\tQtn. No. : 083/2627")
    doc.add_paragraph("Bosch Home Comfort Solution Ltd.")
    doc.add_paragraph("Scope of Supply – Line Brazing Fixtures")

    t = doc.add_table(rows=0, cols=6)
    for i, v in enumerate(HDR):
        pass
    hdr = t.add_row().cells
    for i, v in enumerate(HDR):
        hdr[i].text = v

    sr = 0
    for qty, rate in PRICED:
        sr += 1
        c = t.add_row().cells
        c[0].text = str(sr)
        # Part No / Item Code on their own lines inside one cell, as Word stores them.
        c[1].text = f"Assembly {sr}\nPart No.: A1000{sr:03d}A\nItem Code: 113683{sr:02d}"
        c[3].text = str(qty)
        c[4].text = f"{rate:,}/-"
        c[5].text = f"{qty * rate:,}/-"

    # The 7 zero-value scope rows, with the exact wording from the real document.
    for _ in range(7):
        sr += 1
        c = t.add_row().cells
        c[0].text = str(sr)
        c[1].text = f"Sub-assembly {sr}\nPart No.: A2000{sr:03d}A\nItem Code: 113684{sr:02d}"
        c[3].text = "0"
        c[4].text = "N/A\nPart of the assembly of Item No. 11368344"
        c[5].text = "N/A"

    for label, figure in (("Total Fixtures", "47"), ("Total Value", "16,85,080/-"),
                          ("GST @ 18%", "3,03,314/-"), ("Grand Total (INR)", "19,88,394/-")):
        c = t.add_row().cells
        c[0].text = label
        c[1].text = figure

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_docx_end_to_end():
    paras, tables = extract_docx(_build_docx())
    assert tables, "no tables extracted"
    assert any("Qtn. No." in p for p in paras), "header paragraphs lost"

    h = parse_quote_header(paras)
    assert h["qtn_no"] == "083/2627"
    assert h["date"] == "2026-11-25"
    assert h["customer_name"] == "Bosch Home Comfort Solution Ltd."
    assert h["contact_person"] == "Mr Hardik Thakkar"
    assert h["scope"] == "Line Brazing Fixtures"

    r = parse_quote_tables(tables)
    assert len(r["lines"]) == 40
    assert sum(1 for l in r["lines"] if l["priced"]) == 33
    assert r["computed_subtotal"] == 1685080
    assert r["stated_subtotal"] == 1685080
    assert r["stated_gst"] == 303314
    assert r["stated_grand_total"] == 1988394
    assert r["gst_rate_pct"] == 18.0
    assert r["computed_count"] == 55
    assert r["stated_count"] == 47

    # Part No / Item Code survive the cell -> text -> parse round trip.
    assert r["lines"][0]["part_no"] == "A1000001A"
    assert r["lines"][0]["item_code"] == "11368301"

    # No N/A cell may be read as a figure (the 1,13,68,344 bug).
    assert max(l["rate"] for l in r["lines"]) == 54600

    # Exactly one complaint, and it is the right one.
    assert len(r["warnings"]) == 1, r["warnings"]
    assert "stated count 47" in r["warnings"][0] and "55" in r["warnings"][0]
