"""Tests for indiamart_email.py. The sample emails copy the layout of IndiaMART's real enquiry and
buy-lead emails (Dec 2026) with made-up buyers."""

from email.message import EmailMessage

import indiamart_email as ie
import marketplace_leads as ml


def _mail(from_, subject, html, plain="Dear User", mid="abc123@indiamart.com",
          date="Wed, 09 Dec 2026 09:56:14 +0530"):
    m = EmailMessage()
    m["From"] = from_
    m["To"] = "seller@example.com"
    m["Subject"] = subject
    m["Date"] = date
    m["Message-ID"] = f"<{mid}>"
    m.set_content(plain)
    m.add_alternative(html, subtype="html")
    return m.as_bytes()


KV_ROW = ("<tr><td style='font-weight:bold'>{k}</td><td>:</td><td>{v}</td></tr>")

BUY_LEAD_HTML = (
    "<html><body><p><strong>Buy Lead through IndiaMART</strong></p>"
    "<div>Buyer's Contact Details:</div>"
    "<table><tr><td>Phone</span> <span>&#10003;</span></td><td>Email</span> <span>&#10003;</span></td></tr></table>"
    "<table><tr><td><div>\r\n Ramesh Kumar<br/>Kumar Auto Parts Pvt. Ltd. , Ludhiana, PB    <br/>\r\n"
    "<a href='https://indmrt.in/x/call+91-9800000001'>&#43;91-9800000001</a><br/>\r\n"
    "E-mail: <a href='mailto:buyer@kumarauto.example'>buyer@kumarauto.example</a><br/>\r\n"
    "<br/>Member Since: 8+ years</div></td></tr></table>"
    "<p>Buylead Details: </p><div><strong>Jig Fixture </strong></div><br/>Buyer Searched for Jig Fixture<br/>"
    "<table>" + KV_ROW.format(k="Quantity", v="30 piece") + KV_ROW.format(k="Material", v="MS and Steel")
    + KV_ROW.format(k="Probable Order Value", v="Rs. 3.6 - 3.7 Lakh") + "</table>"
    "<div>Reply To This Message</div>"
    "<strong>Email: </strong><a href='mailto:buyleads@indiamart.com'>buyleads@indiamart.com</a><br>"
    "<strong>Call Us :</strong> <a href='tel:09696969696'>096-9696-9696</a></body></html>"
)

HELPDESK_HTML = (
    "<html><head><title>Business Enquiry</title><style>td{padding:0}</style></head><body>"
    "<p>Hi <span>Neel</span>,</p><p>I received your company details from IndiaMART while searching for <b>Jig and Fixture</b>.</p>"
    "<table><tr><td><span>Below are the requirement details :</span></td></tr></table>"
    "<table>" + KV_ROW.format(k="Quantity", v="1 Piece") + KV_ROW.format(k="Usage/Application", v="AC Manufacturing")
    + KV_ROW.format(k="Buyer Filled Details", v="Buyer will provide a sample.") + "</table>"
    "<a href='https://indmrt.in/x/call+91-9800000002'><span>&nbsp;Call</span></a><span>&nbsp;Chat</span>"
    "<table><tr><td><span>Below are the Buyer details :</span></td></tr></table>"
    "<table>" + KV_ROW.format(k="Products of Interest", v="Solder Feeder Station") + "</table>"
    "<table><tr><td>Regards</td></tr><tr><td><span>PRAKASH</td></tr>"
    "<tr><td><span>Gandhinagar, Gujarat, India</span></td></tr>"
    "<tr><td><span>Mobile: <a href='http://IndMRT.in/x/call+91-9800000002'>+91-9800000002</a></span></td></tr></table>"
    "<a href='mailto:customercare@indiamart.com'>help</a> If you'd like to unsubscribe click here.</body></html>"
)

ENQ_HTML = (
    "<html><body><p>Hi Neel,</p><p>I found your company on IndiaMART while searching for my requirement. "
    "I am looking for Vmc Job Work .</p><p>Below are my requirements:</p>"
    "<table>" + KV_ROW.format(k="Material", v="Mild Steel") + KV_ROW.format(k="Machine Axis", v="3 Axis")
    + KV_ROW.format(k="Quantity", v="200 Nos") + "</table>"
    "<div>Call</div><div>Chat</div>"
    "<div>Regards,</div><div>Suresh Shah</div><div>Shah Precision Works</div>"
    "<div>Click to call: +91-9800000003 Email: suresh@shahprecision.example</div>"
    "<div>Plot 12, GIDC Estate, Vadodara - 390010, Gujarat, India</div>"
    "<div>Additional details about me:</div><div>I deal in Tool Room Service</div>"
    "<div>Member since : 4 Years</div></body></html>"
)


def test_buy_lead_email():
    raw = _mail("IndiaMART <buyleads@indiamart.com>", "Buyer Details for Jig Fixture", BUY_LEAD_HTML, mid="bl1@x")
    n = ie.parse_indiamart_email(raw)
    assert n["external_id"] == "indiamart-email:bl1@x"
    assert n["source"] == "indiamart"
    assert n["name"] == "Ramesh Kumar"
    assert n["company"] == "Kumar Auto Parts Pvt. Ltd."
    assert n["city"] == "Ludhiana" and n["state"] == "PB"
    assert n["phone"] == "+91-9800000001"
    assert n["email"] == "buyer@kumarauto.example"
    assert n["product"] == "Jig Fixture"
    assert n["quantity"] == "30 piece"
    assert "Material: MS and Steel" in n["message"]
    assert n["enquiry_type"] == "Buy lead (bought)"
    assert n["enquiry_at"].startswith("2026-12-09T04:26:14")


def test_helpdesk_enquiry_email():
    raw = _mail("PRAKASH <buyershelpdesk@indiamart.com>", "Enquiry for Jig and Fixture from PRAKASH", HELPDESK_HTML)
    n = ie.parse_indiamart_email(raw)
    assert n["name"] == "PRAKASH"
    assert n["product"] == "Jig and Fixture"
    assert n["quantity"] == "1 Piece"
    assert n["phone"] == "+91-9800000002"
    assert n["city"] == "Gandhinagar" and n["state"] == "Gujarat"
    assert n["email"] == ""  # IndiaMART's own address is never taken as the buyer's
    assert "Usage/Application: AC Manufacturing" in n["message"]
    assert n["company"] == ""


def test_enquiry_email_with_signature():
    raw = _mail("Suresh Shah <buyershelp+enq@indiamart.com>", "Enquiry for Vmc Job Work from Suresh via IndiaMART", ENQ_HTML)
    n = ie.parse_indiamart_email(raw)
    assert n["name"] == "Suresh Shah"
    assert n["company"] == "Shah Precision Works"
    assert n["phone"] == "+91-9800000003"
    assert n["email"] == "suresh@shahprecision.example"
    assert n["city"] == "Vadodara" and n["state"] == "Gujarat"
    assert n["product"] == "Vmc Job Work"
    assert n["quantity"] == "200 Nos"
    assert "Machine Axis: 3 Axis" in n["message"]


def test_other_indiamart_mail_is_skipped():
    for subj in ("New login detected on your IndiaMART account",
                 "Tender details for Machined Components - purchased on IndiaMART",
                 "Weekly Update on Your Catalog",
                 "Neel, you have received a response from Syncro Industries, Ahmedabad"):
        assert ie.parse_indiamart_email(_mail("IndiaMART <no_reply@indiamart.com>", subj, "<p>x</p>")) is None


def test_lookalike_sender_is_skipped():
    raw = _mail("IndiaMART <buyleads@indiamart.com.evil.example>", "Buyer Details for Jig Fixture", BUY_LEAD_HTML)
    assert ie.parse_indiamart_email(raw) is None


def test_lead_doc_from_email():
    raw = _mail("IndiaMART <buyleads@indiamart.com>", "Buyer Details for Jig Fixture", BUY_LEAD_HTML)
    d = ml.lead_doc(ie.parse_indiamart_email(raw), "id1", "2026-12-18T18:00:00+00:00")
    assert d["requirement"] == "Jig Fixture (30 piece)"
    assert d["location"] == "Ludhiana, PB"


def test_imap_since():
    from datetime import datetime
    assert ie.imap_since(datetime(2026, 12, 4)) == "04-Dec-2026"
