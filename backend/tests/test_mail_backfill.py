"""Reading older mail for customer POs: the server's own functions, taken out of server.py and run on
a small in-memory database and a pretend mailbox, so this needs nothing installed beyond pytest,
pdfplumber and reportlab. All customers, numbers and amounts are made up."""
import ast
import asyncio
import imaplib
import logging
import os
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr
from typing import Any, Dict, List, Optional

import pytest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
import mail_docs as md  # noqa: E402
from test_mail_docs import BOX, OWN, OWN_GSTIN, PO_SAP_A, _mail, _pdf  # noqa: E402

PO_ERP = """DRAFT Standard Purchase Order59901, 0
ABC_OU Type Standard Purchase Order
Survey No. 1, Order 59901
Nr. Some Pharma. Ltd. Revision 0
382213 Order Date 16-DEC-2026
Supplier: Denplex Engineering Company
Line Part Number / Description Delivery Date/Time Quantity UOM Unit Price Tax Amount
1 ABC0077-a Needed: 10 EA 4800 N 48,000.00
16-DEC-2026 08:08:32
UB Loader
Total:48,000.00 (INR)
"""
PO_TABLE = """Page 1 / 2
PURCHASE ORDER
Purchase Order No. : 26099001
PO Date: 08/12/26
ACME INDIA PVT. LTD. Ship Via : Carrier
SUPPLIER 1 - DENPLEX ENGINEERING COMPANY SHIP TO 1 - ACME INDIA PVT. LTD.
1 TOOL_199 Insertion Guiding Tool 2 EA 08/12/26 5,650.00 11,300.00
2 TOOL_200 Pressing Tool 1 EA 08/12/26 6,450.00 6,450.00
Total INR 17,750.00
Total Order Value INR 20945.00
GSTIN : : 24AAACL0000J1ZM
"""
PO_EURO = """Works India Private Limited,
GSTIN: 24AAMCP0000H1Z2
PURCHASE ORDER 7100099001 / 0
PO No: 7100099001 DENPLEX ENGINEERING COMPANY
PO Issue Date: 18 DEC 2026 KALOL
TOTAL ORDER VALUE 34.300,00 INR
10 75 mm x 60 mm Thick Block 8.200,00 1,00 AU 8.200,00 INR
010 75 mm x 60 mm Thick Block 8.200,00 1,00 AU 8.200,00 INR
20 75 mm x 80 mm Thick Block 26.100,00 1,00 AU 26.100,00 INR
"""
PO_TALLY = """PURCHASE ORDER
Invoice To Voucher No. Dated
ACME TECH INDIA PVT LTD 2699-P116 6-Jul-26
GSTIN/UIN: 24AAGCC0000P1ZX Reference No. & Date. Other References
Supplier (Bill from)
Denplex Engineering
1 INSERT A1 8487 2 NOS 8,700.00 NOS 17,400.00
Total 2 NOS Rs 20,532.00
"""
PO_ORACLE = """ACME HOME COMFORT INDIA LIMITED
Purchase Order
ACME HOME COMFORT INDIA LIMITED PO No: 2699605 DT:10-FEB-26
HITECH COMPLEX, PO Amdmnt N 1 DT: 06-JUL-26
DENPLEX ENGINEERING COMPANY
10099329 MANUFACTURING ITEM - 84663020 30-DEC-26 4 Nos Basic Rate / Unit 22200
FIXTURE - 5MM - HEADER
ASSY - X1 /
SGST_REC_DELIVERY_9.0% INR 1998.00
Total Value INR 104784.00
Total PO value : INR 104784.00
"""
INVOICE = """TAX INVOICE
SOME SUPPLIER PVT LTD
Buyer: DENPLEX ENGINEERING COMPANY
Your Purchase Order No: 12345678
Total: 500.00
"""


@pytest.mark.parametrize("text,number,date,n,subtotal,total", [
    (PO_ERP, "59901", "2026-12-16", 1, 48000, 48000), (PO_TABLE, "26099001", "2026-12-08", 2, 17750, 20945),
    (PO_EURO, "7100099001", "2026-12-18", 2, 34300, 34300), (PO_TALLY, "2699-P116", "2026-07-06", 1, 17400, 20532),
    (PO_ORACLE, "2699605", "2026-02-10", 1, 88800, 104784)])
def test_other_buyers_layouts(text, number, date, n, subtotal, total):
    p = md.parse_po_text(text, OWN_GSTIN, OWN)
    assert (p["po_number"], p["po_date"], len(p["lines"]), p["subtotal"], p["total"]) == (number, date, n, subtotal, total)
    assert md.titled_purchase_order(text) and md.looks_like_customer_po(text, OWN_GSTIN, OWN)


def test_descriptions_below_the_line_are_picked_up():
    assert md.parse_po_text(PO_ERP)["lines"][0]["description"] == "UB Loader"
    assert md.parse_po_text(PO_ORACLE)["lines"][0]["description"] == "FIXTURE - 5MM - HEADER ASSY - X1"


def test_underscore_subject_is_a_po():
    for s in ("PO_59901_Denplex Engineering", "Re: po---4000099001", "PO#4000099001", "P.O. 12", "Purchase order no 1"):
        assert md._SUBJ_PO.search(s), s
    for s in ("Position open", "Repo rate", "POWER supply", "Your report"):
        assert not md._SUBJ_PO.search(s), s
    assert [md.number_in_name(x) for x in ("PO_908_R1.pdf", "po---4000099001", "PO No. P0009999", "Po copy")] == ["908", "4000099001", "P0009999", ""]


def _many(subject, files, mid, date="Mon, 01 Jun 2026 10:00:00 +0530", frm="Buyer <buyer@acme.example>"):
    import email
    m = email.message_from_bytes(_mail(frm, subject, "see attached", mid=mid), policy=email.policy.default)
    if not m.is_multipart():
        m.make_mixed()
    for name, data in files:
        m.add_attachment(data, maintype="application", subtype="pdf", filename=name)
    del m["Date"]
    m["Date"] = date
    return m.as_bytes()


SCAN = b"%PDF-1.4\n% a scan with no text\n"
A, B = PO_SAP_A, PO_SAP_A.replace("4000099001", "4000099002")


def test_every_po_in_one_mail_and_none_from_a_suppliers_invoice():
    two = _many("old system delivery pending", [("4000099001.pdf", _pdf(A)), ("drawing.pdf", _pdf("SHAFT")), ("4000099002.pdf", _pdf(B))], "two@x")
    got = md.classify_all(two, BOX, OWN_GSTIN, OWN, ("po",), True)
    assert [g["po"]["po_number"] for g in got] == ["4000099001", "4000099002"]
    assert md.classify_all(_many("Invoice against PO 12345678", [("inv.pdf", _pdf(INVOICE))], "i@x"), BOX, OWN_GSTIN, OWN, ("po",), True) == []
    # months of old chatter stay out; a scanned PO is listed for a person
    assert md.classify_all(_many("PO pending list", [], "c@x"), BOX, OWN_GSTIN, OWN, ("po",), True) == []
    scan = md.classify_all(_many("PO_128", [("PO_128.pdf", SCAN)], "s@x"), BOX, OWN_GSTIN, OWN, ("po",), True)
    assert len(scan) == 1 and scan[0]["po"]["po_number"] == "128" and not scan[0]["readable"]


# ---------- the server's part, on a small in-memory database ----------

def _get(d, path):
    for k in path.split("."):
        if isinstance(d, list):
            return [x.get(k) for x in d]
        d = (d or {}).get(k)
    return d


def _ok(d, q):
    for k, want in q.items():
        v = _get(d, k)
        have = v if isinstance(v, list) else [v]
        if isinstance(want, dict):
            for op, x in want.items():
                hit = {"$in": lambda: any(h in x for h in have), "$exists": lambda: (v is not None) == x,
                       "$ne": lambda: x not in have, "$gte": lambda: v is not None and v >= x}[op]()
                if not hit:
                    return False
        elif want not in have and v != want:
            return False
    return True


class _Cur(list):
    def sort(self, k, d=1):
        return _Cur(sorted(self, key=lambda r: str(_get(r, k) or ""), reverse=d < 0))

    async def to_list(self, n):
        return list(self)[:n]

    def __aiter__(self):
        async def g():
            for r in self:
                yield r
        return g()


class _Coll:
    def __init__(self):
        self.rows: List[Dict[str, Any]] = []

    def find(self, q=None, proj=None):
        return _Cur(r for r in self.rows if _ok(r, q or {}))

    async def find_one(self, q, proj=None, sort=None):
        rows = self.find(q)
        for k, d in sort or []:
            rows = rows.sort(k, d)
        return rows[0] if rows else None

    async def insert_one(self, d):
        self.rows.append(dict(d))

    async def update_one(self, q, u, upsert=False):
        r = await self.find_one(q)
        if r is None:
            if not upsert:
                return
            r = dict(q)
            self.rows.append(r)
        r.update(u.get("$set") or {})
        for k, v in (u.get("$addToSet") or {}).items():
            if v not in r.setdefault(k, []):
                r[k].append(v)

    async def update_many(self, q, u):
        for r in list(self.find(q)):
            r.update(u["$set"])


class _DB(dict):
    def __getattr__(self, k):
        return self.setdefault(k, _Coll())


class _Box:
    """A pretend Gmail: answers the searches and fetches the reader makes, and refuses anything else."""
    capabilities = ("IMAP4REV1", "X-GM-EXT-1")
    mails: List[bytes] = []
    pdf_hits: List[bytes] = []
    asked: List[str] = []

    def __init__(self, *a, **k): pass
    def login(self, *a): pass
    def logout(self): pass
    def list(self): return "OK", [b'(\\HasNoChildren \\All) "/" "[Gmail]/All Mail"']

    def select(self, folder, readonly=False):
        assert readonly
        return "OK", [b"1"]

    def search(self, cs, *a):
        _Box.asked.append(" ".join(a))
        if a[0] == "X-GM-RAW":
            return "OK", [b" ".join(self.pdf_hits)]
        return "OK", [b" ".join(str(i + 1).encode() for i in range(len(self.mails)))]

    def fetch(self, nums, what):
        assert "PEEK" in what
        if "HEADER" in what:
            return "OK", [(n + b" (HEADER", self.mails[int(n) - 1].split(b"\n\n")[0].split(b"\r\n\r\n")[0] + b"\n") for n in nums.split(b",")]
        return "OK", [(nums + b" (BODY", self.mails[int(nums) - 1])]


@pytest.fixture()
def srv(monkeypatch):
    src = open(os.path.join(HERE, "..", "server.py"), encoding="utf-8").read()
    want = {"_md_boxes", "_md_all_mail_folder", "_md_wanted_header", "_md_open_sync", "_md_close_sync", "_md_po_pdf_ids_sync",
            "_md_find_sync", "_md_get_sync", "_md_fetch_sync", "_md_customers", "_md_pick_branch", "_md_match_po_customer",
            "_md_store_file", "_md_po_on_file", "_md_po_read", "_md_same_po", "_md_handle", "_md_run_box", "_md_backfill", "_md_backfill_state"}
    consts = {"_MD_KEY", "_MD_FIRST_LOOKBACK", "_MD_OVERLAP", "_MD_MAX_FETCH", "_MD_BACKFILL_MAX", "_MD_FREE_MAIL", "_MD_HDR"}
    body = [n for n in ast.parse(src).body if getattr(n, "name", "") in want
            or (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in consts)]
    assert len(body) == len(want) + len(consts)
    db = _DB()
    now = lambda: datetime.now(timezone.utc)  # noqa: E731

    class _ML:
        redact = staticmethod(lambda s, pw: s)

    async def cfg(): return await db.settings.find_one({"_id": "mail_docs"}) or {}
    async def own(): return {"gstin": OWN_GSTIN, "names": OWN}
    async def audit(*a): pass
    monkeypatch.setattr(imaplib, "IMAP4_SSL", type("S", (_Box,), {"error": imaplib.IMAP4.error}))
    ns = {"_md": md, "db": db, "asyncio": asyncio, "imaplib": imaplib, "re": re, "logging": logging, "datetime": datetime,
          "timedelta": timedelta, "timezone": timezone, "parseaddr": parseaddr, "Any": Any, "Dict": Dict, "List": List,
          "Optional": Optional, "new_id": lambda: uuid.uuid4().hex, "now_iso": lambda: now().isoformat(), "_ml_now": now,
          "_ml_iso": lambda d: d.isoformat(), "_ml_parse": lambda s: datetime.fromisoformat(s) if s else None, "_ml": _ML,
          "_dec": lambda s: s, "_md_cfg": cfg, "_md_own": own, "write_audit": audit,
          "emaillib": __import__("email")}
    exec(compile(ast.Module(body=body, type_ignores=[]), "server.py", "exec"), ns)
    db.settings.rows.append({"_id": "mail_docs", "boxes": [{"id": "b1", "email": BOX}]})
    db.email_accounts.rows.append({"id": "b1", "email": BOX, "imap_host": "h", "imap_port": 993, "encrypted_password": "x"})
    db.customers.rows += [{"id": "c1", "name": "ACME PIPES LIMITED", "gstin": "24AABCA0000N1ZO"},
                          {"id": "c2", "name": "Tooling Buyer", "email": "po@tools.example"}]
    _Box.asked = []
    return ns, db


def _run(srv, mails, pdf_hits=()):
    ns, db = srv
    _Box.mails, _Box.pdf_hits = mails, list(pdf_hits)
    asyncio.run(ns["_md_backfill"](datetime(2026, 4, 1, tzinfo=timezone.utc), "Tester"))
    st = db.settings.rows[0]["backfill"]
    assert not st["running"] and not st["error"], st
    return st


def test_backfill_adds_each_po_once_and_links_it(srv):
    ns, db = srv
    jun, jul = "Mon, 01 Jun 2026 10:00:00 +0530", "Wed, 01 Jul 2026 10:00:00 +0530"
    revised = A.replace("967.440 KG 26.11.2026 66 63,851.040 0 63,851.04", "900.000 KG 26.11.2026 66 59,400.000 0 59,400.00").replace("76,524.23", "71,272.00")
    mails = [
        _many("delivery pending", [("4000099001.pdf", _pdf(A)), ("4000099002.pdf", _pdf(B))], "1@x", jun),
        _many("RE: po 4000099001", [("4000099001.pdf", _pdf(revised))], "2@x", jul),
        _many("Fwd: po 4000099001", [("4000099001.pdf", _pdf(A))], "3@x", jul),            # the first one again
        _many("PO_59901_Denplex", [("x.pdf", _pdf(PO_ERP))], "4@x", jul, "P <someone@tools.example>"),
        _many("hello", [("doc.pdf", _pdf(PO_TABLE))], "5@x", jul),                          # only Gmail's PDF search finds it
        _many("hello again", [("doc.pdf", _pdf(PO_TABLE))], "6@x", jul),                    # nothing says PO: never opened
    ]
    st = _run(srv, mails, pdf_hits=[b"1", b"5"])
    rows = db.email_docs.rows
    got = sorted((r["po"]["po_number"], r["status"], r["customer_id"], "revision_of" in r) for r in rows)
    assert got == [("26099001", "needs_review", "", False), ("4000099001", "linked", "c1", False), ("4000099001", "linked", "c1", True),
                   ("4000099002", "linked", "c1", False), ("59901", "linked", "c2", False)]
    assert (st["added"], st["linked"], st["read"]) == (5, 4, 5) and all(r["backfilled"] for r in rows)
    assert any("after:2026/04/01" in a and '\\"purchase order\\"' in a for a in _Box.asked)
    again = _run(srv, mails, pdf_hits=[b"1", b"5"])
    assert again["added"] == 0 and len(db.email_docs.rows) == 5


def test_older_mail_read_later_marks_the_po_on_file_as_the_revision(srv):
    ns, db = srv
    new = md.parse_po_text(A.replace("76,524.23", "70,000.00"), OWN_GSTIN, OWN)
    db.email_docs.rows.append({"id": "live", "kind": "customer_po", "status": "linked", "customer_id": "c1", "po": new,
                               "message_ids": ["9@x"], "received_at": "2026-12-20T00:00:00+00:00"})
    _run(srv, [_many("po 4000099001", [("4000099001.pdf", _pdf(A))], "1@x")])
    live, old = db.email_docs.rows
    assert live["revision_of"] == old["id"] and "revision_of" not in old


def test_a_po_on_file_without_items_is_filled_in_not_doubled(srv):
    ns, db = srv
    db.email_docs.rows.append({"id": "live", "kind": "customer_po", "status": "linked", "customer_id": "c1", "message_ids": ["1@x"],
                               "po": {"po_number": "26099001", "lines": [], "total": None}, "received_at": "2026-12-20T00:00:00+00:00"})
    st = _run(srv, [_many("po 26099001", [("po.pdf", _pdf(PO_TABLE))], "1@x")])
    assert (st["added"], st["reread"], len(db.email_docs.rows)) == (0, 1, 1)
    assert len(db.email_docs.rows[0]["po"]["lines"]) == 2 and "backfilled" not in db.email_docs.rows[0]


def test_scanned_revisions_with_one_number_stay_apart(srv):
    ns, db = srv
    _run(srv, [_many("PO_908", [("PO_908.pdf", SCAN)], "1@x"), _many("PO_908_R1", [("PO_908_R1.pdf", SCAN + b"more")], "2@x", "Wed, 01 Jul 2026 10:00:00 +0530"),
               _many("PO_908", [("PO_908.pdf", SCAN)], "3@x")])
    assert [("revision_of" in r, r["status"]) for r in db.email_docs.rows] == [(False, "needs_review"), (True, "needs_review")]


def test_the_ordinary_read_now_catches_what_it_missed(srv):
    ns, db = srv
    _Box.mails = [_many("PO_59901_Denplex", [("x.pdf", _pdf(PO_ERP))], "4@x", frm="P <someone@tools.example>"),
                  _many("Re: quotation", [("doc.pdf", _pdf(A))], "5@x")]
    _Box.pdf_hits = [b"2"]
    res = {"found": 0, "linked": 0, "payments": 0}
    box = asyncio.run(ns["_md_run_box"]({"id": "b1", "email": BOX}, {"read_payments": True}, {"gstin": OWN_GSTIN, "names": OWN}, ns["_ml_now"](), res))
    assert not box["last_error"] and (res["found"], res["linked"]) == (2, 2)
    assert not any(r.get("backfilled") for r in db.email_docs.rows)


def test_a_stopped_read_says_so(srv):
    ns, _ = srv
    old = (datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat()
    assert "stopped" in ns["_md_backfill_state"]({"backfill": {"running": True, "beat": old}})["error"]
    assert ns["_md_backfill_state"]({}) is None
