"""Where a customer's PO stands, for the tracker on the public website (Jan 2027).

Pure logic, no database: server.py gathers what the ERP holds on a PO and these functions turn it
into one answer. What wins, strongest first:

  1. cancelled or delivered, set by a person in Sales > PO Tracker
  2. invoices raised against the PO: everything invoiced = dispatched, some of it = part dispatched
  3. the stage a person set in PO Tracker
  4. the work orders that carry the PO number
  5. nothing yet: an ESTIMATE from the days since the PO, using Neel's usual times

An estimate always says it is one. Once its last day has passed with no news in the ERP it stops
showing a percentage or a date, because by then the estimate has proved wrong.

The public answer (public_view) carries the status, percentage and dates and nothing else: no
customer, item, quantity or price. Anyone who knows or guesses a PO number can read it.
"""
import re
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

# Usual times from the PO date, in calendar days (Neel, Jan 2 2027): material about a week and
# already 60% along on day 1, machining 12 to 15 days, jigs and fixtures 25 days.
KINDS: Dict[str, Dict[str, Any]] = {
    "material":  {"label": "Material supply",   "start": 60, "days": (7, 7)},
    "machining": {"label": "Machining",         "start": 10, "days": (12, 15)},
    "fixture":   {"label": "Jigs and fixtures", "start": 10, "days": (25, 25)},
}
ESTIMATE_CAP = 95      # only the ERP can say 100

STAGES: Dict[str, Dict[str, Any]] = {
    "received":        {"label": "Order received",          "percent": 10},
    "material":        {"label": "Material being arranged", "percent": 30},
    "production":      {"label": "In production",           "percent": 50},
    "qc":              {"label": "Quality check",           "percent": 85},
    "ready":           {"label": "Ready to dispatch",       "percent": 95},
    "part_dispatched": {"label": "Part dispatched",         "percent": 95},
    "dispatched":      {"label": "Dispatched",              "percent": 100},
    "delivered":       {"label": "Delivered",               "percent": 100},
    "on_hold":         {"label": "On hold",                 "percent": None},
    "cancelled":       {"label": "Cancelled",               "percent": None},
}
CLOSED = ("dispatched", "delivered", "cancelled")

SECOND_DETAILS = ("none", "company", "phone", "value")


def po_key(number: Any) -> str:
    """One PO number however it is typed: 'PO-26/001' and 'po 26 001' are the same."""
    k = re.sub(r"[^A-Z0-9]", "", str(number or "").upper())
    return re.sub(r"^PO(?:NO)?(?=\d)", "", k)


def to_date(s: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


_FIXTURE = re.compile(r"\b(?:fixtures?|fixturing|jigs?|gau?ges?|arbou?rs?|mandrels?|nests?|poka[ -]?yoke|testers?|spm|trolleys?)\b", re.I)
_MATERIAL = re.compile(r"\b(?:raw material|angles?|plates?|sheets?|bars?|rods?|pipes?|tubes?|channels?|beams?|flats?|"
                       r"billets?|coils?|strips?|bolts?|nuts?|screws?|washers?|bearings?|o[ -]?rings?)\b", re.I)
_WEIGHT_UNITS = {"kg", "kgs", "mtr", "mtrs", "ton", "tons", "mt"}


def line_kind(line: Dict[str, Any]) -> str:
    text = str(line.get("description") or "")
    if _FIXTURE.search(text):
        return "fixture"
    if str(line.get("unit") or "").strip().lower().strip(".") in _WEIGHT_UNITS or _MATERIAL.search(text):
        return "material"
    return "machining"


def guess_kind(lines: List[Dict[str, Any]]) -> str:
    """The slowest kind on the PO: an order with a fixture and some plates is done when the fixture is."""
    kinds = {line_kind(l) for l in lines or []}
    return next((k for k in ("fixture", "machining", "material") if k in kinds), "machining")


def estimate(kind: str, ordered: date, today: date) -> Dict[str, Any]:
    k = KINDS[kind]
    lo, hi = k["days"]
    gone = max((today - ordered).days, 0)
    share = min(max(gone - 1, 0) / (hi - 1), 1)      # day 1 is the start, the last usual day the cap
    return {
        "stage": "received" if gone <= 1 else "in_progress",
        "percent": min(ESTIMATE_CAP, round(k["start"] + (ESTIMATE_CAP - k["start"]) * share)),
        "from": ordered + timedelta(days=lo), "to": ordered + timedelta(days=hi),
    }


def _norm(s: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _taxable(doc: Dict[str, Any]) -> float:
    """What a PO or invoice is worth before tax, from its own figure or its lines."""
    sub = float(doc.get("subtotal") or 0)
    if sub:
        return sub
    tot = 0.0
    for l in doc.get("lines") or []:
        a = float(l.get("qty") or 0) * float(l.get("rate") or 0)
        tot += a - a * float(l.get("discount_pct") or 0) / 100 - float(l.get("discount_amount") or 0)
    return tot


def dispatch_state(order: Dict[str, Any], invoices: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """How much of the PO its invoices cover: None, or {"all", "fraction", "date"} (latest invoice)."""
    invs = [i for i in invoices if i.get("status") != "draft" and i.get("is_raised") is not False]
    if not invs:
        return None
    last = max((str(i.get("date") or "")[:10] for i in invs), default="")
    sent: Dict[str, float] = {}
    for i in invs:
        for l in i.get("lines") or []:
            for k in {_norm(l.get("item_code")), _norm(l.get("description"))} - {""}:
                sent[k] = sent.get(k, 0) + float(l.get("qty") or 0)
    lines = [l for l in order.get("lines") or [] if float(l.get("qty") or 0) > 0]
    by_qty = 0.0
    if lines:
        shares = []
        for l in lines:
            got = max((sent.get(k, 0) for k in (_norm(l.get("item_code")), _norm(l.get("description"))) if k), default=0)
            shares.append(min(got / float(l["qty"]), 1.0))
        by_qty = sum(shares) / len(shares)
    worth = _taxable(order)
    by_value = min(sum(_taxable(i) for i in invs) / worth, 1.0) if worth else 0.0
    # Names on an invoice often differ from the PO's, so money can show what the names can't.
    share = max(by_qty, by_value)
    return {"all": share >= 0.98, "fraction": share, "date": last}


def work_order_stage(wos: List[Dict[str, Any]]) -> Optional[Tuple[str, Optional[int]]]:
    """(stage, percent) from the PO's work orders. 'done' is the share of routing steps finished."""
    live = [w for w in wos if w.get("status") != "cancelled"]
    if not live:
        return None
    st = [w.get("status") or "planned" for w in live]
    if all(s == "completed" for s in st):
        return "ready", None
    if all(s == "on_hold" for s in st):
        return "on_hold", None
    if all(s == "planned" for s in st):
        return "received", None
    if all(s in ("qc", "completed") for s in st):
        return "qc", None
    done = [1.0 if w.get("status") in ("completed", "qc") else float(w.get("done") or 0) for w in live]
    return "production", 30 + round(50 * sum(done) / len(done)) if any(done) else None


def track(order: Dict[str, Any], today: date) -> Dict[str, Any]:
    """Everything the PO Tracker page shows about one PO.

    order: po_number, ordered (date or None), lines, subtotal, delivery_date (the date on our own
    sale order), cancelled, invoices, work_orders, kind_default (this customer's usual kind) and
    manual (the po_tracking row: kind, stage, percent, expected_date, hidden).
    """
    m = order.get("manual") or {}
    ordered = order.get("ordered")
    if m.get("kind") in KINDS:
        kind, kind_from = m["kind"], "set"
    elif order.get("kind_default") in KINDS:
        kind, kind_from = order["kind_default"], "customer"
    else:
        kind, kind_from = guess_kind(order.get("lines") or []), "guess"

    est = estimate(kind, ordered, today) if ordered else None
    disp = dispatch_state(order, order.get("invoices") or [])
    wo = work_order_stage(order.get("work_orders") or [])
    manual = m.get("stage") if m.get("stage") in STAGES else ""

    source, percent, sent_on = "estimate", None, ""
    if manual in ("cancelled", "delivered"):
        stage, source = manual, "manual"
    elif disp and disp["all"]:
        stage, source, sent_on = "dispatched", "invoice", disp["date"]
    elif order.get("cancelled"):
        stage, source = "cancelled", "sale_order"
    elif manual:
        stage, source = manual, "manual"
    elif disp:
        stage, source, sent_on = "part_dispatched", "invoice", disp["date"]
    elif wo:
        (stage, percent), source = wo, "work_order"
    else:
        stage = est["stage"] if est else "received"
        percent = est["percent"] if est else None

    if source != "estimate":
        default = STAGES[stage]["percent"]
        if source == "manual" and m.get("percent") is not None and default not in (None, 100):
            percent = int(m["percent"])
        elif percent is None:
            percent = default
            if stage == "part_dispatched":
                percent = max(5, min(ESTIMATE_CAP, round(100 * disp["fraction"]))) if disp else None
            elif stage == "received" and percent is not None:
                percent = KINDS[kind]["start"]     # material starts at 60%, whoever says it's received

    # A date a person gave beats the sale order's, which beats the usual time.
    d_from = d_to = to_date(m.get("expected_date"))
    date_from = "manual" if d_to else ""
    if not d_to and to_date(order.get("delivery_date")):
        d_from = d_to = to_date(order["delivery_date"])
        date_from = "sale_order"
    if not d_to and est:
        d_to, date_from = est["to"], "estimate"
        d_from = min(max(est["from"], today), d_to)      # "between the 31st and the 3rd" makes no sense on the 2nd

    late = False
    if stage in CLOSED or stage == "on_hold":
        d_from = d_to = None
        date_from = ""
    elif d_to and d_to < today:
        late = True
        d_from = d_to = None
        if source == "estimate":
            percent = None
    return {
        "kind": kind, "kind_from": kind_from, "stage": stage, "source": source, "percent": percent,
        "label": STAGES[stage]["label"] if stage in STAGES else "In progress",
        "expected_from": d_from.isoformat() if d_from else "", "expected_to": d_to.isoformat() if d_to else "",
        "date_from": date_from, "late": late, "dispatched_on": sent_on if stage in ("dispatched", "part_dispatched") else "",
    }


def no_news(t: Dict[str, Any]) -> bool:
    """Past its usual time, and nothing in the ERP says what became of it. For a PO found by reading
    older mail that most likely means it was delivered long ago, so the website leaves it out until
    somebody sets its stage or its invoices cover it."""
    return bool(t["late"]) and t["source"] in ("estimate", "invoice")


def public_view(po_number: str, t: Dict[str, Any]) -> Dict[str, Any]:
    """The only fields that ever leave for the website."""
    return {
        "found": True, "po_number": po_number, "stage": t["stage"], "status": t["label"], "percent": t["percent"],
        "estimated": t["source"] == "estimate", "expected_from": t["expected_from"], "expected_to": t["expected_to"],
        "date_estimated": t["date_from"] == "estimate", "date_pending": t["late"], "dispatched_on": t["dispatched_on"],
    }


def second_detail_ok(kind: str, given: str, order: Dict[str, Any]) -> bool:
    """Does the second detail fit this PO? order: customer_name, phones, values."""
    g = str(given or "").strip()
    if kind == "company":
        a, b = _company(g), _company(order.get("customer_name"))
        return len(a) >= 4 and (a == b or b.startswith(a))
    if kind == "phone":
        d = re.sub(r"\D", "", g)
        return len(d) >= 4 and any(re.sub(r"\D", "", str(p or "")).endswith(d) for p in order.get("phones") or [] if p)
    if kind == "value":
        try:
            n = float(re.sub(r"[^\d.]", "", g).strip("."))
        except ValueError:
            return False
        return n > 0 and any(abs(n - float(v)) <= 1.0 for v in order.get("values") or [] if v)
    return kind == "none"


def _company(name: Any) -> str:
    s = re.sub(r"\b(?:private|pvt|limited|ltd|llp|inc|co|company|india)\b\.?", " ", str(name or "").lower())
    return _norm(s)
