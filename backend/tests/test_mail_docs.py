"""Tests for mail_docs.py. The samples copy the layout of the real customer POs, bank alerts and
payment advices that reach Denplex's Gmail (Dec 2026), with made-up item codes and figures."""

import io
from email.message import EmailMessage

import pytest

import mail_docs as md

OWN_GSTIN = "24AALFD1671P1Z2"
OWN = ["Denplex Engineering Company"]
BOX = "denplexengineering@gmail.com"

# SAP layout of a large Ahmedabad buyer (text as pdfplumber reads it, DRAFT watermark included).
PO_SAP_A = """Purchase Order
ACME PIPES LIMITED
Page:1/3
Vendor: 3009999 Ship To/ Bill To :DHOLKA PLANT PO NO.: 4000099001
DENPLEX ENGINEERING COMPANY ACME PIPES LIMITED PO Date: 18.12.2026
SHED NO.4, SHRIRAM ESTATE NEW BLOCK/SURVEY NO.383 Rev. No.:
GSTN NO: 24AABCA0000N1ZO State Code: 24
Name: NEEL SHETH Ref. No.:
DRON-SITE DEALIVERY COORDINATOR: SOMEONE T
GSTN NO: 24AALFD1671P1Z2 State Code: 24 MOB : 9000000000
Inco Terms Payment Terms Currency
30 Days From The Date Of Goods/Service Receipt Indian Rupee
DAP plant
Item Item Code/Description HSN/SAC Quantity Unit Delivery Price/Unit Total Value Total Total Taxable Tax% Tax Amount
Date Before Discount Discount Value
30 3000018565 8412 2.000 M 30.11.2026 500 1,000.000 0 1,000 9.000 % SGST 180
PISTON ROD 12MM 9.000 % CGST
40 3000026509 7222 967.440 KG 26.11.2026 66 63,851.040 0 63,851.04 9.000 % SGST 11,493.19
ANGLE MS 50X50X5MM THK 9.000 % CGST
240 M
Total Basic PO Value 64,851.04
Total Taxable PO Value 64,851.04
9.000%CGST + 9.000%SGST 11,673.19
Total PO Value 76,524.23
"""

# SAP layout of a process-equipment maker (two lines, freight, IGST-free).
PO_SAP_B = """MIXERS PROCESS TECHNOLOGY PVT. LTD.
Plant add- Plot No. A1/1, G I D C, Ankleshwar, Gujarat - 393002.
Purchase Order
Denplex Engineering Company P.O. No.: 4500210952 Date: 23.05.2026
Shed No.4,Shriram Estate, Opp. Shah
Rev. No.: 0
G.S.T. No.: 24AALFD1671P1Z2
Sr.No Material No Project Code Delivery Unit Quantity Rate/Unit Amount
Date
1 CRMG1200S01CWTB001 201.01412.07.08 03.01.2026 EA 1 54,500.00 54,500.00
Discount %
Description : C RMG 1200 CHOPPER BLADE HSN Code: 84798200 Item Total: 54,500.00
2 BRMG0600XXX99772X1 201.01430.07.04 23.01.2026 EA 2 26,000.00 52,000.00
Discount %
Description : B-RMG0600 CHOPPER ASSY HSN Code: 84798200 Item Total: 52,000.00
Currency : Sub Total : 106,500.00
Ex Works Freight 1,700.00
FCM / RCM SGST 9.00% 9,585.00
FCM / RCM CGST 9.00% 9,585.00
Currency : INR Total : 127,370.00
PAYMENT TERMS: PAYABLE WITHIN 30 DAYS
GST. No.:24AAFCB0000L1ZK
"""

ADVICE_TEXT = """Advice sending date: 18 Dec 2026
Advice reference no: A2xTESTREF01-IN
Payment Advice Page: 1/1
Recipient's name and contact information:
DENPLEX ENGINEERING COMPANY
Transaction type: Priority payment Sub payment type: Core Payment
Beneficiary's name: DEN***X ENGIN*****G COM***Y Debit amount: INR21,240.00
Beneficiary's bank: INDUSIND BANK LTD Remittance amount: INR21,240.00
ZODIAC SQUARE Handling fee
RUDHWARA S G ROAD of remitting bank: Collect from Remitter
D 380 054 Value date: 18 Dec 2026
Beneficiary's account:2590333***** Remitter's name: AC***E PIP***S LIM***D
(Part of the account number is shown Remitting bank: HK and Shanghai Banking Corp Ltd
Customer reference: 100030010931812C Other reference: HSBCN52026121800000001
Additional Information
Inv-2627/168, Inv-2627/171,
"""


def _mail(frm, subject, body, pdf=None, pdf_name="x.pdf", mid="m1@example.com"):
    m = EmailMessage()
    m["From"] = frm
    m["To"] = BOX
    m["Subject"] = subject
    m["Date"] = "Fri, 18 Dec 2026 11:59:04 +0530"
    m["Message-ID"] = f"<{mid}>"
    m.set_content(body)
    if pdf:
        m.add_attachment(pdf, maintype="application", subtype="pdf", filename=pdf_name)
    return m.as_bytes()


def _pdf(text: str) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    y = 810
    for ln in text.splitlines():
        c.setFont("Helvetica", 7)
        c.drawString(20, y, ln)
        y -= 10
    c.save()
    return buf.getvalue()


# ------------------------------------------------------------------ purchase orders

def test_sap_a_po():
    po = md.parse_po_text(PO_SAP_A, OWN_GSTIN, OWN)
    assert po["po_number"] == "4000099001"
    assert po["po_date"] == "2026-12-18"
    assert po["buyer_gstin"] == "24AABCA0000N1ZO"
    assert po["mentions_own_gstin"]
    assert po["ship_to"] == "DHOLKA PLANT"
    assert po["total"] == 76524.23 and po["subtotal"] == 64851.04
    assert [ln["description"] for ln in po["lines"]] == ["PISTON ROD 12MM", "ANGLE MS 50X50X5MM THK"]
    a = po["lines"][1]
    assert (a["item_code"], a["hsn"], a["qty"], a["unit"], a["rate"], a["gst_rate"]) == ("3000026509", "7222", 967.44, "Kg", 66.0, 18.0)
    assert a["delivery_date"] == "2026-11-26"
    assert po["lines"][0]["unit"] == "Mtr"
    assert "30 Days" in po["payment_terms"]


def test_sap_b_po():
    po = md.parse_po_text(PO_SAP_B, OWN_GSTIN, OWN)
    assert po["po_number"] == "4500210952"
    assert po["po_date"] == "2026-05-23"
    assert po["buyer_gstin"] == "24AAFCB0000L1ZK"
    assert po["buyer_name"].lower().startswith("mixers process technology")
    assert len(po["lines"]) == 2
    l2 = po["lines"][1]
    assert (l2["description"], l2["hsn"], l2["qty"], l2["rate"], l2["unit"], l2["gst_rate"]) == \
        ("B-RMG0600 CHOPPER ASSY", "84798200", 2.0, 26000.0, "Nos", 18.0)
    assert po["freight"] == 1700.0
    assert po["total"] == 127370.0
    assert po["payment_terms"] == "PAYABLE WITHIN 30 DAYS"


def test_igst_rate_is_not_doubled():
    assert md._tax_rate("IGST 18.00% 1,800.00") == 18.0
    assert md._tax_rate("SGST 6% 60 CGST 6% 60") == 12.0


def test_po_mail_with_pdf_is_read():
    raw = _mail("Buyer <buyer@acmepipes.example>", "po---4000099001", "Pls dispatch", _pdf(PO_SAP_A), "4000099001.pdf")
    r = md.classify(raw, BOX, OWN_GSTIN, OWN)
    assert r["kind"] == "customer_po" and r["readable"]
    assert r["po"]["po_number"] == "4000099001"
    assert len(r["po"]["lines"]) == 2
    assert r["pdf_bytes"][:5] == b"%PDF-"


def test_po_mail_without_pdf_is_listed_unreadable():
    r = md.classify(_mail("x@mixers.example", "Po copy for VT-130L", "PFA Po copy"), BOX, OWN_GSTIN, OWN)
    assert r["kind"] == "customer_po" and not r["readable"]


def test_our_own_po_and_quotations_and_sent_mail_are_skipped():
    ours = "DENPLEX ENGINEERING COMPANY\nPurchase Order\nPO No.: PO-26-0007\nSupplier: Some Steel Traders\n"
    assert not md.looks_like_customer_po(ours, OWN_GSTIN, OWN)
    assert md.classify(_mail("sales@hurco.example", "Updated Quotation for Denplex", "re purchase order"), BOX, OWN_GSTIN, OWN) is None
    assert md.classify(_mail(BOX, "po---123456", "invoice attached", _pdf(PO_SAP_A)), BOX, OWN_GSTIN, OWN) is None


# ------------------------------------------------------------------ bank alerts

IND_SHORT = ("Dear Customer, Your IndusInd Account XXXXXXXX8999 has been credited for INR 21240 towards "
             "N/HSBCN35219104482/HSBC0380002/ACME PIPES LIMITED. Call 18602677777 to report issue-IndusInd Bank")
IND_LONG = ("Dear Customer, Thank you for banking with us. Your IndusInd Bank Account No. *25XXXXXX8999* has been "
            "*Credited* for INR *21,240.00* towards *N/HSBCN35219104482/HSBC0380002/ACME PIPES LIMITED*. "
            "The balance available in your Account is INR *1,231,064.28.*")


@pytest.mark.parametrize("body", [IND_SHORT, IND_LONG])
def test_indusind_credit(body):
    r = md.classify(_mail("IndusInd Bank <IndusInd_Bank@indusind.com>", "IndusInd Bank Transaction Alert", body), BOX)
    p = r["payment"]
    assert r["kind"] == "payment"
    assert (p["amount"], p["account_last4"], p["mode"], p["ref"], p["ifsc"], p["payer"]) == \
        (21240.0, "8999", "NEFT", "HSBCN35219104482", "HSBC0380002", "ACME PIPES LIMITED")
    assert p["date"] == "2026-12-18"


def test_rtgs_and_truncated_payer():
    body = ("Your IndusInd Account XXXXXXXX8999 has been credited for INR 327779 towards "
            "R/HSBCR22026091638885352/HSBC0400002/ACME PIPES LIMITE. Call 1860")
    p = md.parse_bank_credit(body, "indusind_bank@indusind.com")
    assert p["mode"] == "RTGS" and p["payer"] == "ACME PIPES LIMITE"
    assert md.names_match(p["payer"], "ACME PIPES LIMITED (Dholka)")


@pytest.mark.parametrize("body", [
    "Your NEFT Transaction with UTR INDBH18129833550 for Rs. 18574 credited to the beneficiary A/c XXXX0850 on 18-12-26",
    "Your IndusInd Account 25XXXXX8999 has been debited for INR 18574 towards N/inv3320/SHONAJ MARKETI/INDBH181298",
    "Your IndusInd Bank Account No. 65XXXXXX2252 has been Credited for INR 25500.00 towards IINTERNALOCT2026/TRF FRM 259033338999 /. The balance",
])
def test_money_we_sent_and_own_transfers_are_skipped(body):
    assert md.parse_bank_credit(body, "indusind_bank@indusind.com") is None


def test_hdfc_upi_credit():
    body = ("Dear Customer, Greetings from HDFC Bank! We're writing to inform you that Rs.15000.00 has been "
            "successfully credited to your HDFC Bank account ending in 0104. Transaction Details: a. Date: 15-12-26 "
            "b. Sender: RAMESH KUMAR (VPA: **********u745@okicici) c. UPI Reference No.: 671592657976 Need Help?")
    r = md.classify(_mail("HDFC Bank InstaAlerts <alerts@hdfcbank.bank.in>", "View: Account update for your HDFC Bank A/c", body), BOX)
    p = r["payment"]
    assert (p["amount"], p["account_last4"], p["mode"], p["ref"], p["payer"], p["date"]) == \
        (15000.0, "0104", "UPI", "671592657976", "RAMESH KUMAR", "2026-12-15")


# ------------------------------------------------------------------ payment advices

def test_hsbc_advice_pdf():
    raw = _mail("HSBC Advising Service <advising.service@advising.hsbc.com>",
                "Payment Advice - Advice Ref:[A2xTESTREF01-IN] / Priority payment / Customer Ref:[100030010931812C]",
                "The attached payment advice is issued at the request of our customer.", _pdf(ADVICE_TEXT), "Payment_Advice.pdf")
    r = md.classify(raw, BOX, OWN_GSTIN, OWN)
    p = r["payment"]
    assert r["kind"] == "payment" and p["source"] == "advice"
    assert p["amount"] == 21240.0 and p["date"] == "2026-12-18"
    assert p["payer"] == "AC***E PIP***S LIM***D"
    assert p["bank"] == "HK and Shanghai Banking Corp Ltd"
    assert p["ref"] == "HSBCN52026121800000001"
    assert p["invoice_refs"] == ["2627/168", "2627/171"]
    assert md.masked_name_matches(p["payer"], "ACME PIPES LIMITED (Dholka)")
    assert md.masked_name_matches(p["payer"], "ACME PIPES LIMITE")   # the bank alert's cut-short name


def test_advice_where_we_pay_is_skipped():
    body = ("Dear Sir/Madam, The Annexed payment advice is issued at the request of our customer.\n"
            "| *Remitter Name* | DENPLEX ENGINEERING COMPANY | *Beneficiary Name* | SOME TRADERS |\n"
            "| *Payment Date* | 18/12/2026 | *Value Date* | 18/12/2026 |\n| *Amount (Rs.)* | 18,574.00 |")
    assert md.classify(_mail("Indusdirect@indusind.com", "Indus Direct - Payment Advice", body), BOX, OWN_GSTIN, OWN) is None


# ------------------------------------------------------------------ helpers

def test_invoice_keys_line_up():
    assert md.invoice_key("Inv-2627/168") == md.invoice_key("2627/0168") == (2627, 168)
    assert md.invoice_refs_in("Additional Information Inv-2627/168, Invoice No: 2627/171") == ["2627/168", "2627/171"]


def test_masked_names():
    assert md.masked_name_matches("AS***L LIM***D", "ASTRAL LIMITED")
    assert not md.masked_name_matches("AS***L LIM***D", "ASHOK LEYLAND")


def test_dates():
    assert md.to_iso_date("18.12.2026") == "2026-12-18"
    assert md.to_iso_date("15-12-26") == "2026-12-15"
    assert md.to_iso_date("18 Dec 2026") == "2026-12-18"
