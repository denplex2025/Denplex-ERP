"""Tenders read from Tender247 and TenderApproach alert mail, and the first screen of which suit
Denplex. Run: cd backend && python -m pytest tests/test_tenders.py"""
import os
import sys
from datetime import date
from email.mime.text import MIMEText

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tenders as T  # noqa: E402

HERE = os.path.dirname(__file__)


def _fixture(name):
    with open(os.path.join(HERE, "fixtures", name), encoding="utf-8") as f:
        return f.read()


def _mail(html, frm, subject):
    m = MIMEText(html, "html", "utf-8")
    m["From"] = frm
    m["Subject"] = subject
    m["Message-ID"] = "<abc123@example>"
    m["Date"] = "Tue, 22 Dec 2026 19:32:40 +0000"
    return m.as_bytes()


def test_tender247_alert():
    raw = _mail(_fixture("tender247_alert.html"), "Tender247 Tender Alert <admin@bidsnrfp.com>",
                "62  New Tender/s, 23-Dec-26 - Tender247")
    a = T.parse_alert(raw)
    assert a["source"] == "tender247" and a["total"] == 62 and len(a["tenders"]) == 2
    t1, t2 = a["tenders"]
    assert t1["source_id"] == "107328408"
    assert t1["org"] == "South Eastern Railways"
    assert (t1["city"], t1["state"]) == ("Rourkela", "Odisha")
    assert t1["value_inr"] == 2.13e7 and t1["deadline"] == "2027-01-13"
    assert t1["link"].endswith("/ONE")
    assert t2["value_inr"] == 90.45e5 and t2["corrigendum"] is True


def test_tenderapproach_alert():
    raw = _mail(_fixture("tenderapproach_alert.html"), "TenderApproach <tapproach24@gmail.com>",
                "Fresh Tender of Your Category (3) - 2026-11-21 || Denplex Engineering")
    a = T.parse_alert(raw)
    assert a["source"] == "tenderapproach" and a["total"] == 3
    ids = [t["source_id"] for t in a["tenders"]]
    assert ids == ["47528099", "47538644", "47469671"]
    first = a["tenders"][0]
    assert first["value_inr"] is None and first["deadline"] == "2026-11-28"
    assert first["link"].startswith("https://tenderapproach.com/EmailTenderDetails?tid=")
    assert a["tenders"][1]["value_inr"] == 2000000.0
    assert a["tenders"][2]["link"] == ""          # this row had no link in the mail
    assert a["tenders"][2]["org"] == "Hindustan Aeronautics Limited"


def test_other_mail_from_them_is_skipped():
    assert T.alert_source("admin@bidsnrfp.com", "(133) New Tender Results : Participation Insights -  22-12-2026") is None
    assert T.alert_source("bids@rfpbiz.com", "Did You Know? Bid Bonds may be used for tender security") is None
    # A look-alike from another gmail address isn't TenderApproach.
    assert T.alert_source("someone@gmail.com", "Fresh Tender of Your Category (3) - 2026-11-21", "TenderApproach") is None


def test_values_and_dates():
    assert T.parse_value("2.13 Cr") == 2.13e7
    assert T.parse_value("90.45 Lacs") == 9045000
    assert T.parse_value("0.00 (approx.) ") is None
    assert T.parse_value("Refer Document") is None
    assert T.parse_date("13-01-2027") == "2027-01-13"
    assert T.parse_date("2026-11-25") == "2026-11-25"
    assert T.parse_date("13-Jan-2027") == "2027-01-13"


# (title, verdict) from real alerts of Nov 2026.
CASES = [
    ("Supply Of Machining Assistance Job Work For The Proof Shot 105 Mm As Per Drawing No. Sk-10166 Rev-b", "fit"),
    ("Supply Of Brake Disc Wheel Assembly Fixture For Vande Bharat/version- Ii As Per Attached Drawing No. 15/148.", "fit"),
    ("Manufacturing And Supply Of Complete Set Of Inspection Gauges For 1 In 12 60 Kg Drg. No. Rdso/t-6155", "fit"),
    ("Machining, Fabrication And Supply Of Electrodes And Other Components From Free Issue Inconel Material", "fit"),
    ("Supply, Erection, Commissioning And Testing Of Traction Rod Bush Assembly Fixture (consisting Of Hydraulic Jack)", "fit"),
    ("Supply, Installation And Commissioning Of Ms Spacer For Pantograph Insulator, Machining Of Surface Fine Finish", "maybe"),
    ("Corrigendum : Supply Of Ferrous Casting For Valves Division Bhel - 931220279000-body Machining-10-c300", "maybe"),
    ("Comprehensive amc of cnc pit wheel lathe machine of diesel loco shed for a period of five years", "no"),
    ("Corrigendum : Supply Of Milling Inserts To Suit Face Mill , Dia 16 End Mill 4 Fl , Bt40 Tool", "no"),
    ("Supply Of Cut Resistant Hand Gloves For Material Handling, Machining Etc", "no"),
    ("Supply Of Tool Holder Suitable For Machining Oil Groove On Vtl Machines. Make :-widia / Sandvik", "no"),
    ("Supply And Installation Of Equipments For Machining Lab - Cnc Lathe With Hydraulic Surface Grinder", "no"),
    ("Supply Of Computer For Training , 3d Printing Machine Polyjet Type Sla , 3d Printing Machine Fdm Type", "no"),
    ("Supply Of Repair/ Overhauling Of Screw Type Hydraulic Pump , Repair/ Overhauling/ Machining Of Side Valve", "no"),
    ("Supply Of Insert Screw For Dia 35 X Dia 50 U Dril For New Cnc Bogie Frame Machining Centre", "no"),
    ("corrigendum : reconditioning of tos whn13.8 cnc", "no"),
    ("corrigendum : supply of fluidomat make individual spares for scoop couplings of conveyor drive systems", "no"),
    ("corrigendum : procurement of spare parts of side arm chargers, coal sampling units and conveyor system", "maybe"),
]


def test_work_screen():
    today = date(2026, 11, 20)
    for title, want in CASES:
        got = T.match({"title": title, "deadline": "2026-12-15"}, {}, today)["verdict"]
        assert got == want, (title, got)


def test_profile_rules():
    today = date(2026, 12, 1)
    t = {"title": "Manufacturing and supply of fixtures as per drawing", "value_inr": 2e7,
         "deadline": "2026-12-20", "state": "Gujarat"}
    m = T.match(t, {"turnover_lakh": 40}, today)          # 30% of 2 cr = 60 lakh > 40 lakh
    assert m["verdict"] == "maybe" and any("turnover" in r for r in m["reasons"])
    m = T.match(t, {"turnover_lakh": 100}, today)
    assert m["verdict"] == "fit" and any("close to home" in r for r in m["reasons"])
    m = T.match(t, {"turnover_lakh": 100, "preferred_states": ["Maharashtra"]}, today)
    assert m["verdict"] == "maybe"
    m = T.match({**t, "deadline": "2026-12-02"}, {}, today)
    assert m["verdict"] == "maybe" and any("1 day left" in r for r in m["reasons"])
    m = T.match({**t, "deadline": "2026-11-30"}, {}, today)
    assert m["verdict"] == "closed"
    m = T.match({**t, "value_inr": 50000}, {"min_value_lakh": 1}, today)
    assert m["verdict"] == "no"
    m = T.match({**t, "title": "Supply of widget brackets"}, {"skip_words": ["widget"]}, today)
    assert m["verdict"] == "no"
    m = T.match({**t, "title": "Supply of widget brackets"}, {"fit_words": ["widget"]}, today)
    assert m["verdict"] == "fit"


def test_sheet_import_csv():
    data = ("Sr,T247 ID,Tender Brief,Organization,State,Tender Value,EMD,Due Date\n"
            "1,555,Machining of shafts as per drawing,BHEL,Gujarat,12.5 Lacs,25000,05-01-2027\n"
            "2,556,,BHEL,Gujarat,,,\n").encode()
    rows, msg = T.parse_sheet("export.csv", data)
    assert len(rows) == 1 and "1 tenders" in msg
    r = rows[0]
    assert r["source"] == "tender247" and r["source_id"] == "555" and r["value_inr"] == 12.5e5 and r["emd_inr"] == 25000
    assert r["deadline"] == "2027-01-05" and r["state"] == "Gujarat"
