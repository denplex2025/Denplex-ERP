"""Rules for turning customer enquiry emails into leads (email_enquiries.py)."""
import os
import sys
from email.message import EmailMessage

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import email_enquiries as ee  # noqa: E402

BOX = "sales@denplex.co"
OWN = ("denplex.co",)


def mail(frm, subject, body, headers=None, attach=None, mid="m1@x"):
    m = EmailMessage()
    m["From"] = frm
    m["To"] = BOX
    m["Subject"] = subject
    m["Date"] = "Tue, 22 Dec 2026 10:15:00 +0530"
    m["Message-ID"] = f"<{mid}>"
    for k, v in (headers or {}).items():
        m[k] = v
    m.set_content(body)
    for name in attach or []:
        m.add_attachment(b"data", maintype="application", subtype="octet-stream", filename=name)
    return m.as_bytes()


def test_direct_enquiry_with_drawing_becomes_lead():
    raw = mail("Ravi Patel <ravi@shaktiauto.in>", "Enquiry for CNC machined housing",
               "Dear Sir,\nPlease send your best quotation for the attached drawing.\nQty: 500 nos\n\n"
               "Regards,\nRavi Patel\nShakti Auto Components Pvt Ltd\n+91 98250 12345",
               attach=["housing.step", "housing.pdf"])
    lead, why = ee.classify(raw, BOX, OWN)
    assert why == "" and lead
    assert lead["email"] == "ravi@shaktiauto.in" and lead["name"] == "Ravi Patel"
    assert lead["company"] == "Shakti Auto Components Pvt Ltd"
    assert lead["phone"] == "+919825012345"
    assert lead["quantity"].startswith("500")
    assert lead["product"] == "CNC machined housing"
    assert lead["external_id"] == "email:m1@x"
    assert "housing.step" in lead["message"]


def test_body_ask_without_subject_word():
    raw = mail("a.k@gmail.com", "Fixture for brake caliper",
               "Hi, we need a milling fixture for a brake caliper on our VMC. Can you make it? Drawing attached.",
               attach=["caliper.dwg"])
    lead, why = ee.classify(raw, BOX, OWN)
    assert lead and why == ""
    assert lead["company"] == ""  # free mail: no company guessed from the domain


def test_newsletters_and_automated_mail_skipped():
    raw = mail("Machining Today <editor@machiningtoday.com>", "Request for quote: 10 tips",
               "Please quote... unsubscribe", headers={"List-Unsubscribe": "<mailto:u@x>"})
    assert ee.classify(raw, BOX, OWN) == (None, "bulk")
    raw = mail("noreply@somevendor.com", "RFQ received", "Please quote")
    assert ee.classify(raw, BOX, OWN)[1] == "automated"


def test_po_payment_bank_tender_marketplace_skipped():
    assert ee.classify(mail("buyer@astral.ltd", "Purchase order no 4500220247", "Please find PO"), BOX, OWN)[0] is None
    assert ee.classify(mail("alerts@indusind.com", "Account credited", "INR 21240"), BOX, OWN)[1] == "platform"
    assert ee.classify(mail("buyershelpdesk@indiamart.com", "Enquiry for CNC parts from X", "need"), BOX, OWN)[1] == "platform"
    assert ee.classify(mail("alerts@tender247.com", "Tender requirement", "need"), BOX, OWN)[1] == "platform"
    assert ee.classify(mail("acc@client.com", "Payment advice", "paid"), BOX, OWN)[1] == "other_subject"


def test_replies_own_mail_and_job_applications_skipped():
    assert ee.classify(mail("ravi@shaktiauto.in", "Re: Enquiry for housing", "Please quote"), BOX, OWN)[1] == "reply"
    assert ee.classify(mail("neel@denplex.co", "Enquiry for housing", "Please quote"), BOX, OWN)[1] == "own_domain"
    assert ee.classify(mail("x@gmail.com", "Application for the post of VMC operator", "please find my resume"), BOX, OWN)[0] is None


def test_supplier_pitch_and_supplier_quote_skipped():
    raw = mail("sales@toolsco.com", "Requirement of cutting tools?",
               "We are a leading manufacturer of carbide inserts. Please send your requirement.")
    assert ee.classify(raw, BOX, OWN)[1] == "pitch_or_supplier_quote"
    raw = mail("sales@steelhouse.in", "Quotation for EN8 bars",
               "Dear Sir, please find attached our quotation as per your enquiry.", attach=["quote.pdf"])
    assert ee.classify(raw, BOX, OWN)[0] is None
    raw = mail("sales@steelhouse.in", "Enquiry for EN8 bars", "Please quote best price.")
    assert ee.classify(raw, BOX, OWN, supplier_domains=["steelhouse.in"])[1] == "supplier"


def test_existing_customer_skipped_unless_asked():
    raw = mail("vishal@highly.in", "RFQ for toolroom items", "Please quote for the attached list.", attach=["rfq.xlsx"])
    assert ee.classify(raw, BOX, OWN, customer_domains=["highly.in"])[1] == "existing_customer"
    lead, _ = ee.classify(raw, BOX, OWN, customer_domains=["highly.in"], include_customers=True)
    assert lead and lead["existing_customer"]


def test_forwarded_enquiry_from_own_staff_uses_buyer():
    body = ("FYI\n\n---------- Forwarded message ---------\nFrom: Meera Shah <meera@orthoimplant.com>\n"
            "Date: Mon, 21 Dec 2026\nSubject: Enquiry\n\nWe are looking for a supplier for titanium implant "
            "machining on 5-axis. Please send your quotation.")
    raw = mail("neel@denplex.co", "Fwd: Enquiry for implant machining", body)
    lead, why = ee.classify(raw, BOX, OWN)
    assert lead and lead["email"] == "meera@orthoimplant.com" and lead["name"] == "Meera Shah"


def test_vague_mail_is_not_a_lead():
    assert ee.classify(mail("friend@gmail.com", "Hello", "How are you? Meet on Sunday."), BOX, OWN)[1] == "not_an_enquiry"
    # Talks about parts but asks for nothing.
    assert ee.classify(mail("a@b.com", "Our new parts catalogue", "See our parts."), BOX, OWN)[0] is None


# Real kinds of mail that the old "Fetch leads from email" button turned into leads (23 Dec 2026).
# None of them carries List-Unsubscribe here, so the body and subject rules must catch them alone.
JUNK = [
    ("Airtel <noreply@airtel.in>", "OTP to complete your request on Airtel Thanks for Business", "Your OTP is 482913."),
    ("Jimly Gogoi <jimly@apimetrology.in>", "Reduce Inspection Time & Improve Accuracy with API Metrology",
     "Dear Sir, our CMM solutions help you reduce inspection time. Would you be open to a 15 minutes call? "
     "Please share a suitable time for a demo."),
    ("ICICI Lombard <care@icicilombard.com>", "Behind every successful business is a protected team",
     "Get group health insurance for your team. Click here to know more."),
    ("Apollo <hello@mail.apollo.io>", "Save this search once, get new contacts weekly", "Save your search."),
    ("Tender247 Tender Alert <alerts@tender247.com>", "62 New Tender/s, 23-Dec-26 - Tender247", "New tenders"),
    ("Coresignal <team@coresignal.com>", "Getting started with Coresignal", "Welcome aboard"),
    ("Apollo <hello@mail.apollo.io>", "Free is good. Pro is better.", "Upgrade to Pro"),
    ("Raakesh Saraff <raakesh@volza.com>", "Thank you for your free trial request- Volza",
     "Thank you for your interest. We are looking forward to show you the data. Please share your requirement."),
    ("Volza <hello@volza.com>", "Excited to Have You Onboard! Let's Begin Your Volza Journey", "Welcome"),
    ("(665) Competitor Bids Activity Report <reports@bidassist.com>",
     "(243) New Tender Results : Participation Insights - 22.12.2026", "See results"),
    ("Torrent Power <ebill@torrentpower.com>", "Your electricity bill for December 2026", "Amount due Rs 18,240"),
    ("Accounts <accounts@toolsupplier.in>", "Invoice INV-2291 for your order", "Please find our invoice attached."),
]


def test_old_button_junk_is_never_a_lead():
    for frm, subj, body in JUNK:
        lead, why = ee.classify(mail(frm, subj, body), BOX, OWN)
        assert lead is None, (subj, why)


def test_vague_ask_is_held_to_check_not_added_as_new():
    raw = mail("p.shah@kemtech.co.in", "Machining parts",
               "Hello, we require machining of some aluminium parts. Please call me.")
    lead, why = ee.classify(raw, BOX, OWN)
    assert lead and lead["status"] == "to_check"
    raw = mail("p.shah@kemtech.co.in", "RFQ for machining parts", "Please quote for the attached drawing.",
               attach=["part.step"])
    lead, _ = ee.classify(raw, BOX, OWN)
    assert lead and lead["status"] == "new"
