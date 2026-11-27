"""Tests for quote_parser against the real shapes in the Drive "Quotation 26-27" folder.

The expected figures here are not invented: they were computed from the actual documents
and cross-checked line by line. Three cases matter most, and two of them are documents
that are WRONG -- the parser's job is to report the discrepancy, not paper over it.

  086-2627 Bosch  (the PDF actually sent to Bosch)
      33 priced lines, every extension correct, lines sum to 16,85,080 = stated subtotal.
      BUT the footer says "Total Fixtures 47" while the qty column sums to 55.
  083-2627 Bosch R01
      40 lines, every extension correct, qty sums to 62 = stated count.
      BUT stated subtotal 17,37,280 while the lines sum to 17,88,580 (off by 51,300).
  083-2627 E N L
      Single line, 5-column layout, "Sub Total" not "Total Value", Rs-prefixed amounts.

Run:  python -m pytest backend/tests/test_quote_parser.py -q
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from quote_parser import (  # noqa: E402
    group_quote_files,
    iso_date,
    normalise_qtn_no,
    parse_amount,
    parse_qty,
    parse_quote_filename,
    parse_quote_header,
    parse_quote_tables,
    split_description,
)


# ------------------------------------------------------- Drive filenames (real names)

def test_word_lock_file_is_not_a_quotation():
    """'~$9-2627 Powerstatic Quotation.docx' is a 162-byte Word lock file.

    It is really in the folder and it parses as a plausible quote name, so it has to be
    rejected explicitly or it would create a phantom quotation 009/2627.
    """
    assert parse_quote_filename("~$9-2627 Powerstatic Quotation.docx") is None


def test_non_quote_files_are_ignored():
    for n in ("Denplex - List of Partners.docx", "Quotation Templates",
              "random notes.pdf", "", "Quotation Inquiry_60F_2312201"):
        assert parse_quote_filename(n) is None, n


def test_filename_variants_from_the_real_folder():
    a = parse_quote_filename("086-2627 Bosch Quotation.pdf")
    assert (a["serial"], a["fy"], a["rev"], a["r_num"]) == ("086", "2627", "", 0)
    assert a["customer_hint"] == "Bosch"
    assert a["file_qtn_no"] == "086/2627"

    b = parse_quote_filename("086a-2627 Bosch Quotation.docx")
    assert (b["serial"], b["rev"]) == ("086", "a")
    assert b["file_qtn_no"] == "086A/2627"

    c = parse_quote_filename("083-2627 Bosch Quotation R01.docx")
    assert (c["serial"], c["r_num"]) == ("083", 1)

    d = parse_quote_filename("085-2627 BLPT Quotation.docx")
    assert d["customer_hint"] == "BLPT"

    e = parse_quote_filename("083-2627 E N L Quotation.docx")
    assert e["customer_hint"] == "E N L"

    # Later revisions must outrank the original.
    assert c["rev_rank"] > a["rev_rank"]
    assert b["rev_rank"] > c["rev_rank"]


def test_grouping_pairs_docx_with_pdf_and_picks_newest_revision():
    files = [
        {"id": "d1", "name": "083-2627 Bosch Quotation.docx", "modifiedTime": "2026-11-17T10:45:25Z"},
        {"id": "d2", "name": "083-2627 Bosch Quotation R01.docx", "modifiedTime": "2026-11-25T17:10:05Z"},
        {"id": "p1", "name": "083-2627 Bosch Quotation.pdf", "modifiedTime": "2026-11-17T11:00:00Z"},
        {"id": "x1", "name": "~$3-2627 Bosch Quotation.docx", "modifiedTime": "2026-11-25T17:11:00Z"},
        {"id": "e1", "name": "083-2627 E N L Quotation.docx", "modifiedTime": "2026-11-14T06:53:23Z"},
        {"id": "e2", "name": "083-2627 E N L Quotation.pdf", "modifiedTime": "2026-11-14T06:53:38Z"},
    ]
    g = group_quote_files(files)

    # Both Bosch and E+L are serial 083 of FY 2627 -- they collapse to ONE key, which is
    # exactly the collision that makes this folder worth importing.
    assert set(g) == {"083/2627"}
    rec = g["083/2627"]
    assert rec["docx"]["id"] == "d2", "newest revision wins for parsing"
    assert rec["pdf"] is not None
    assert all(f["id"] != "x1" for f in rec["all_files"]), "lock file excluded"
    assert len(rec["all_files"]) == 5


def test_grouping_keeps_quotes_with_only_a_pdf():
    g = group_quote_files([
        {"id": "p9", "name": "079-2627 Powerstatic Quotation.pdf", "modifiedTime": "2026-10-16T09:17:34Z"},
    ])
    rec = g["079/2627"]
    assert rec["pdf"]["id"] == "p9"
    assert rec["docx"] is None, "must be reportable as un-parseable rather than guessed at"

HDR6 = ["Sr. No.", "Engineering Description", "Photo", "Fixture", "Rate (INR)", "Total (INR)"]
HDR5 = ["Sr. No.", "Description", "Qty", "Rate (INR)", "Total (INR)"]


def _row6(sr, desc, qty, rate, total):
    return [str(sr), desc, "", str(qty), rate, total]


# --------------------------------------------------------------- 086 Bosch (sent)

# (qty, rate) for the 33 priced lines, transcribed from the PDF and verified to sum to
# 16,85,080 exactly. The 7 N/A rows are included separately below.
BOSCH086 = [
    (1, 6600), (1, 35150), (1, 16500), (2, 21450), (2, 26200), (1, 9800), (2, 24650),
    (1, 17800), (1, 38500), (3, 29500), (3, 29600), (1, 13200), (1, 38400), (1, 33800),
    (1, 48600), (2, 21600), (2, 25500), (2, 29600), (4, 38120), (4, 37200), (3, 38200),
    (1, 54500), (2, 33300), (1, 14800), (1, 24600), (1, 28800), (1, 34550), (1, 13800),
    (2, 28500), (2, 54600), (2, 38700), (1, 32700), (1, 21600),
]


def _bosch086_table():
    rows = [HDR6]
    sr = 0
    for qty, rate in BOSCH086:
        sr += 1
        rows.append(_row6(sr, f"Assembly {sr}\nPart No.: A1000{sr:03d}A\nItem Code: 113683{sr:02d}",
                          qty, f"{rate:,}/-", f"{qty * rate:,}/-"))
    # Real N/A rows: zero fixtures, explanatory text in place of a figure.
    for _ in range(7):
        sr += 1
        rows.append(_row6(sr, f"Sub-assembly {sr}\nPart No.: A2000{sr:03d}A\nItem Code: 113684{sr:02d}",
                          0, "N/A\nPart of the assembly of Item No. 11368344", "N/A"))
    rows += [
        ["Total Fixtures", "47", "", "", "", ""],
        ["Total Value", "16,85,080/-", "", "", "", ""],
        ["GST @ 18%", "3,03,314/-", "", "", "", ""],
        ["Grand Total (INR)", "19,88,394/-", "", "", "", ""],
    ]
    return rows


def test_bosch_086_reads_money_correctly_and_flags_the_count():
    r = parse_quote_tables([_bosch086_table()])

    priced = [l for l in r["lines"] if l["priced"]]
    assert len(priced) == 33, f"expected 33 priced lines, got {len(priced)}"
    assert len(r["lines"]) == 40, "the 7 N/A scope rows must still be captured as lines"

    # Money: parser agrees with the document, to the rupee.
    assert r["computed_subtotal"] == 1685080
    assert r["stated_subtotal"] == 1685080
    assert r["stated_gst"] == 303314
    assert r["stated_grand_total"] == 1988394
    assert r["gst_rate_pct"] == 18.0

    # The real defect: 47 stated, 55 actual.
    assert r["computed_count"] == 55
    assert r["stated_count"] == 47
    assert any("stated count 47" in w and "55" in w for w in r["warnings"]), r["warnings"]

    # ...and no false alarm about the money, which is correct.
    assert not any("subtotal" in w.lower() for w in r["warnings"]), r["warnings"]


# --------------------------------------------------------------- 083 Bosch R01

BOSCH083R01 = [
    (1, 6600), (1, 36150), (1, 13500), (2, 21450), (2, 26200), (1, 9800), (2, 24650),
    (1, 14800), (1, 6200), (1, 28500), (1, 19500), (2, 39500), (1, 7500), (3, 29600),
    (1, 13200), (1, 38400), (1, 27800), (1, 44600), (2, 21600), (1, 37500), (1, 44600),
    (4, 38120), (4, 37200), (1, 18400), (1, 21200), (3, 38200), (2, 22200), (1, 10600),
    (1, 63500), (2, 40300), (1, 14800), (1, 24600), (1, 28800), (1, 34550), (1, 13800),
    (2, 28500), (3, 38600), (3, 28700), (1, 32700), (1, 21600),
]


def test_bosch_083_r01_flags_the_51300_footer_shortfall():
    rows = [HDR6]
    for i, (qty, rate) in enumerate(BOSCH083R01, 1):
        rows.append(_row6(i, f"Assembly {i}\nPart No.: A3000{i:03d}A\nItem Code: 113685{i:02d}",
                          qty, f"{rate:,}/-", f"{qty * rate:,}/-"))
    rows += [
        ["Total Fixtures", "62", "", "", "", ""],
        ["Total Value", "17,37,280/-", "", "", "", ""],
        ["GST @ 18%", "3,12,710/-", "", "", "", ""],
        ["Grand Total (INR)", "20,49,990/-", "", "", "", ""],
    ]
    r = parse_quote_tables([rows])

    assert len(r["lines"]) == 40
    assert r["computed_count"] == 62 and r["stated_count"] == 62  # count is fine here
    assert r["computed_subtotal"] == 1788580
    assert r["stated_subtotal"] == 1737280

    # The money error must be reported, with the gap named.
    w = " | ".join(r["warnings"])
    assert "17,37,280" in w and "17,88,580" in w, w
    assert "+51,300" in w, w

    # Every individual extension is correct, so there must be no per-line complaints.
    assert not any(" x " in x for x in r["warnings"]), r["warnings"]


# --------------------------------------------------------------- 083 E N L

def test_enl_five_column_layout_with_subtotal_label():
    rows = [
        HDR5,
        ["1)", "Einstellvorrichtung Mitte DR1076 / 2076\n(Note : Messuhr elektronisch "
               "Art.-Nr. 33168010 - Not included )", "1 Set", "62,500/-", "62,500/-"],
        ["Sub Total", "Rs 62,500/-", "", "", ""],
        ["GST @ 18%", "Rs 11,250/-", "", "", ""],
        ["Grand Total (INR)", "Rs 73,750/-", "", "", ""],
    ]
    r = parse_quote_tables([rows])

    assert len(r["lines"]) == 1
    assert r["lines"][0]["qty"] == 1
    assert r["lines"][0]["rate"] == 62500
    assert r["computed_subtotal"] == 62500
    assert r["stated_subtotal"] == 62500
    assert r["stated_gst"] == 11250
    assert r["stated_grand_total"] == 73750
    assert r["warnings"] == [], r["warnings"]


# --------------------------------------------------------------- the 087 typo

def test_dot_typed_for_comma_is_corrected_and_flagged():
    """087 line 7 prints '28.650/-' where 28,650 was meant."""
    rows = [
        HDR6,
        _row6(1, "Gas Header Lower ASSY\nPart No.: A10053960A\nItem Code: 11368409",
              1, "28.650/-", "28.650/-"),
        ["Total Gauges", "1", "", "", "", ""],
        ["Total Value", "28,650/-", "", "", "", ""],
    ]
    r = parse_quote_tables([rows])
    assert r["lines"][0]["rate"] == 28650, r["lines"][0]
    assert r["computed_subtotal"] == 28650
    assert any("full stop" in w for w in r["warnings"]), r["warnings"]
    # Having corrected it, the subtotal now agrees -- so no subtotal warning.
    assert not any("lines sum to" in w for w in r["warnings"]), r["warnings"]


def test_a_real_line_extension_error_is_caught_per_line():
    rows = [
        HDR6,
        _row6(1, "Widget", 3, "10,000/-", "20,000/-"),   # 3 x 10,000 != 20,000
        ["Total Value", "20,000/-", "", "", "", ""],
    ]
    r = parse_quote_tables([rows])
    assert any("30,000" in w and "20,000" in w for w in r["warnings"]), r["warnings"]


# --------------------------------------------------------------- header parsing

BOSCH_PARAS = [
    "To,                                                        Date: 25-11-2026",
    "Mr.Hardik Thakkar                                          Qtn. No. : 083/2627",
    "Bosch Home Comfort Solution Ltd.",
    "Scope of Supply – Line Brazing Fixtures",
]

ENL_PARAS = [
    "To, Date: 14-11-2026",
    "Mr. Somesh Joshi Qtn. No. : 083/2627",
    "Erhardt + Leimer India Pvt. Ltd.",
    "Quotation for Einstellvorrichtung Mitte DR1076 / 2076",
]


def test_header_bosch():
    h = parse_quote_header(BOSCH_PARAS)
    assert h["qtn_no"] == "083/2627"
    assert h["date"] == "2026-11-25"
    assert h["contact_person"] == "Mr Hardik Thakkar"
    assert h["customer_name"] == "Bosch Home Comfort Solution Ltd."
    assert h["scope"] == "Line Brazing Fixtures"


def test_header_enl():
    h = parse_quote_header(ENL_PARAS)
    assert h["qtn_no"] == "083/2627"
    assert h["date"] == "2026-11-14"
    assert h["customer_name"] == "Erhardt + Leimer India Pvt. Ltd."
    assert h["scope"].startswith("Einstellvorrichtung Mitte")


def test_qtn_no_normalisation():
    assert normalise_qtn_no("83/2627") == "083/2627"
    assert normalise_qtn_no("086 / 2627") == "086/2627"
    assert normalise_qtn_no("079a/2627") == "079A/2627"


def test_iso_date():
    assert iso_date("25-11-2026") == "2026-11-25"
    assert iso_date("5/9/2026") == "2026-09-05"
    assert iso_date("rubbish") == ""


def test_part_and_item_code_extraction():
    d = split_description("Oil Pipe Assembly for Cabinet I, J\n"
                          "Part No.: A10650580A\nItem Code: 11368336")
    assert d["part_no"] == "A10650580A"
    assert d["item_code"] == "11368336"
    assert "Part No" not in d["description"]
    assert d["description"].startswith("Oil Pipe Assembly")


def test_na_cell_with_no_space_must_not_yield_the_item_code_as_a_rate():
    """Regression: the exact cell text from 086, where Word's line break is lost.

    'N/APart of the assembly of Item No. 11368344' was being read as a rate of
    1,13,68,344 because the N/A guard was \\b-anchored and 'A'->'P' is not a word
    boundary. Caught by running the parser over the real table, not the fixtures.
    """
    for cell in ("N/APart of the assembly of Item No. 11368344",
                 "N/AMight be a part of the 11368359/11368361",
                 "N/A Part of the assembly of item no. 1368348",
                 "N/A", "n/a", "NA", "Nil", "-"):
        val, _ = parse_amount(cell)
        assert val is None, f"{cell!r} must yield no figure, got {val}"

    rows = [
        HDR6,
        _row6(1, "Stop Valve Assembly\nPart No.: A10723800A\nItem Code: 11368344",
              1, "17,800/-", "17,800/-"),
        _row6(2, "End Pipe-S Assembly\nPart No.: A10786290A\nItem Code: 11368345",
              0, "N/APart of the assembly of Item No. 11368344", "N/A"),
        ["Total Fixtures", "1", "", "", "", ""],
        ["Total Value", "17,800/-", "", "", "", ""],
    ]
    r = parse_quote_tables([rows])
    assert len(r["lines"]) == 2, "the N/A scope row is still a line"
    assert r["lines"][1]["priced"] is False
    assert r["lines"][1]["rate"] == 0
    assert r["lines"][1]["item_code"] == "11368345"
    assert r["computed_subtotal"] == 17800
    assert r["computed_count"] == 1
    assert r["warnings"] == [], r["warnings"]


def test_amount_and_qty_edges():
    assert parse_amount("16,85,080/-")[0] == 1685080
    assert parse_amount("Rs 62,500/-")[0] == 62500
    assert parse_amount("6,200")[0] == 6200
    assert parse_amount("₹ 11,250/-")[0] == 11250
    assert parse_amount("N/A Part of the assembly of item no. 11368344")[0] is None
    assert parse_amount("")[0] is None
    assert parse_amount(None)[0] is None
    assert parse_qty("1 Set") == 1
    assert parse_qty("0") == 0
    assert parse_qty("") is None


# ------------------------------------------------------- shaping into a Quotation dict

def test_quote_doc_keeps_the_documents_own_total_even_when_it_is_wrong():
    """083 R01: the footer says 20,49,990 while the lines sum to 17,88,580 + GST.

    `total` must stay the DOCUMENT's figure, because that is the number the customer holds
    and would raise a PO against. The computed figure is stored alongside, not instead.
    """
    from quote_parser import quote_doc_from_parse
    header = {"qtn_no": "083/2627", "date": "2026-11-25",
              "customer_name": "Bosch Home Comfort Solution Ltd.",
              "contact_person": "Mr Hardik Thakkar", "scope": "Line Brazing Fixtures"}
    parsed = {
        "lines": [{"description": "Assembly", "part_no": "A1", "item_code": "I1",
                   "qty": 2, "rate": 1000, "line_total": 2000, "priced": True}],
        "stated_subtotal": 1737280, "stated_gst": 312710, "stated_grand_total": 2049990,
        "stated_count": 62, "computed_subtotal": 1788580, "computed_count": 62,
        "gst_rate_pct": 18.0,
        "warnings": ["stated subtotal 17,37,280 but lines sum to 17,88,580 (off by +51,300)"],
    }
    grp = {"docx": {"id": "d1", "name": "083-2627 Bosch Quotation R01.docx",
                    "modifiedTime": "2026-11-25T17:10:05Z"},
           "pdf": {"id": "p1", "webViewLink": "https://drive.google.com/file/d/p1/view"},
           "customer_hint": "Bosch"}

    d = quote_doc_from_parse(header, parsed, grp)
    assert d["code"] == "083/2627"
    assert d["total"] == 2049990, "must preserve the document's own grand total"
    assert d["stated_subtotal"] == 1737280
    assert d["computed_subtotal"] == 1788580
    assert d["source"] == "drive"
    assert d["drive_file_id"] == "d1"
    assert d["drive_pdf_id"] == "p1"
    assert d["drive_view_url"].endswith("/view")
    assert d["import_warnings"] and "51,300" in d["import_warnings"][0]
    assert d["lines"][0]["gst_rate"] == 18.0
    assert d["lines"][0]["part_no"] == "A1"


def test_quote_doc_derives_totals_when_the_document_states_none():
    """A quotation with no GST or grand-total row still has to produce usable figures."""
    from quote_parser import quote_doc_from_parse
    header = {"qtn_no": "090/2627", "date": "2026-11-26", "customer_name": "Acme",
              "contact_person": "", "scope": ""}
    parsed = {
        "lines": [{"description": "Jig", "part_no": "", "item_code": "",
                   "qty": 1, "rate": 10000, "line_total": 10000, "priced": True}],
        "stated_subtotal": None, "stated_gst": None, "stated_grand_total": None,
        "stated_count": None, "computed_subtotal": 10000, "computed_count": 1,
        "gst_rate_pct": None, "warnings": [],
    }
    d = quote_doc_from_parse(header, parsed, {"docx": {"id": "x"}, "customer_hint": "Acme"})
    assert d["subtotal"] == 10000
    assert d["gst_total"] == 1800, "falls back to the 18% default"
    assert d["total"] == 11800
    assert d["drive_pdf_id"] == ""


def test_quote_doc_falls_back_to_the_filename_customer_when_the_body_has_none():
    from quote_parser import quote_doc_from_parse
    header = {"qtn_no": "091/2627", "date": "", "customer_name": "",
              "contact_person": "", "scope": ""}
    parsed = {"lines": [], "stated_subtotal": 0, "stated_gst": 0, "stated_grand_total": 0,
              "stated_count": None, "computed_subtotal": 0, "computed_count": 0,
              "gst_rate_pct": None, "warnings": []}
    d = quote_doc_from_parse(header, parsed, {"docx": {"id": "y"}, "customer_hint": "BLPT"})
    assert d["customer_name"] == "BLPT"


def test_two_documents_sharing_a_quote_number_get_distinct_identities():
    """The 083/2627 collision must survive the write path as TWO records.

    The sync upserts on {drive_file_id, source}. If it keyed on {code, source} instead,
    the Erhardt + Leimer quotation and the Bosch one -- both numbered 083/2627 -- would
    resolve to the same filter and the second would overwrite the first, destroying a real
    quotation. This asserts the identity used for the upsert differs even though the codes
    are identical.
    """
    from quote_parser import quote_doc_from_parse

    def mk(file_id, name, customer, total):
        header = {"qtn_no": "083/2627", "date": "2026-11-25", "customer_name": customer,
                  "contact_person": "", "scope": ""}
        parsed = {"lines": [], "stated_subtotal": total, "stated_gst": 0,
                  "stated_grand_total": total, "stated_count": None,
                  "computed_subtotal": total, "computed_count": 0,
                  "gst_rate_pct": 18.0, "warnings": []}
        return quote_doc_from_parse(header, parsed,
                                    {"docx": {"id": file_id, "name": name},
                                     "customer_hint": customer})

    enl = mk("enl_docx", "083-2627 E N L Quotation.docx", "Erhardt + Leimer India Pvt. Ltd.", 73750)
    bosch = mk("bosch_docx", "083-2627 Bosch Quotation R01.docx", "Bosch Home Comfort Solution Ltd.", 2049990)

    assert enl["code"] == bosch["code"] == "083/2627", "the collision is the premise"

    def upsert_key(d):
        return (d["drive_file_id"], d["source"])

    assert upsert_key(enl) != upsert_key(bosch), "distinct records, or a quotation is lost"
    assert all(d["drive_file_id"] for d in (enl, bosch)), "a blank key would collide again"
