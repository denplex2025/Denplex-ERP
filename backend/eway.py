"""E-way bill rules: what is sent, what stops a filing, and what an answer means.

Pure module: no database, no network. server.py reads and saves the invoice, calls the gateway
(Adaequare, the GSP), and passes answers in here.

Sources:
  field rules and codes   docs.ewaybillgst.gov.in/apidocs, "API Error codes List" (the numbers in
                          brackets below are its error codes)
  validity, cancelling    the same site's FAQ: one day per 200 km, ending at midnight; cancel within
                          24 hours
"""
import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

IST = timezone(timedelta(hours=5, minutes=30))

# The registered numbers the government's test system knows. A test bill is made out between these
# two, whoever the invoice is for, because the test system has no real taxpayers in it.
TEST_BUYER_GSTIN = "05AAACG2140A1ZL"

STATES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand",
    "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura", "17": "Meghalaya",
    "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh",
    "24": "Gujarat", "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra", "29": "Karnataka",
    "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh", "97": "Other Territory",
}
_BY_NAME = {**{v.lower(): k for k, v in STATES.items()}, "orissa": "21", "pondicherry": "34", "uttaranchal": "05",
            "new delhi": "07", "daman and diu": "26", "dadra and nagar haveli": "26"}
_GSTIN = re.compile(r"^\d{2}[A-Z0-9]{13}$")

TRANSACTION_TYPES = {"Regular": 1, "Bill To - Ship To": 2, "Bill From - Dispatch From": 3, "Combination of 2 & 3": 4}
MODES = {"Road": "1", "Rail": "2", "Air": "3", "Ship": "4"}

# E-way bills and e-invoices number the same reasons differently: 2 and 3 are swapped.
CANCEL_REASONS = {"1": "Duplicate", "2": "Order cancelled", "3": "Data entry mistake", "4": "Other"}

# Unit codes the government accepts (217). The left side is what people type.
UNIT_CODES = {"BAG", "BAL", "BDL", "BKL", "BOU", "BOX", "BTL", "BUN", "CAN", "CBM", "CCM", "CMS", "CTN", "DOZ", "DRM",
              "GGK", "GMS", "GRS", "GYD", "KGS", "KLR", "KME", "LTR", "MLT", "MTR", "MTS", "NOS", "OTH", "PAC", "PCS",
              "PRS", "QTL", "ROL", "SET", "SQF", "SQM", "SQY", "TBS", "TGM", "THD", "TON", "TUB", "UGS", "UNT", "YDS"}
_UNIT_WORDS = {
    "NOS": "no nos number numbers nag each ea", "PCS": "pc pcs piece pieces", "KGS": "kg kgs kilo kilos kilogram kilograms",
    "GMS": "g gm gms gram grams", "MTR": "m mtr mtrs meter meters metre metres rmt", "CMS": "cm cms",
    "LTR": "l lt ltr ltrs liter liters litre litres", "MLT": "ml", "SET": "set sets", "PRS": "pr prs pair pairs",
    "BOX": "box boxes", "MTS": "mt mts", "TON": "ton tons tonne tonnes", "SQF": "sqft sqfeet squarefeet",
    "SQM": "sqm sqmtr sqmeter squaremeter squaremetre", "DOZ": "dz doz dozen dozens", "PAC": "pack packs packet packets pkt",
    "ROL": "roll rolls", "BDL": "bundle bundles", "BAG": "bag bags", "CTN": "carton cartons", "UNT": "unit units",
    "QTL": "quintal quintals", "THD": "thousand thousands", "TUB": "tube tubes", "DRM": "drum drums", "CAN": "can cans",
}
_UNITS = {w: code for code, words in _UNIT_WORDS.items() for w in words.split()}

# What the form saves on the invoice. Anything else it holds (the IRN, the amounts, an old answer)
# has its own field, and a stale copy in here used to win over it.
DETAIL_KEYS = ("transaction_type", "dispatch_gstin", "dispatch_name", "dispatch_state", "dispatch_place", "dispatch_pin",
               "dispatch_address", "ship_gstin", "ship_name", "ship_state", "ship_place", "ship_pin", "ship_address",
               "transporter_name", "transporter_id", "mode", "vehicle_type", "vehicle_no", "trans_doc_no",
               "trans_doc_date", "distance_km")


# ---------------- small readers ----------------
def now_ist() -> datetime:
    return datetime.now(IST)


def _f(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _text(v: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", re.sub(r'["\\<>]', " ", str(v or ""))).strip()[:limit]


def _day(v: Any) -> Optional[date]:
    try:
        return datetime.strptime(str(v or "")[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _dmy(d: Optional[date]) -> str:
    return d.strftime("%d/%m/%Y") if d else ""


def _pin(v: Any) -> int:
    d = re.sub(r"\D", "", str(v or ""))
    return int(d) if len(d) == 6 and d[0] != "0" else 0


def gstin(v: Any) -> str:
    return re.sub(r"\s", "", str(v or "")).upper()


def is_gstin(v: Any) -> bool:
    return bool(_GSTIN.match(gstin(v)))


def state_code(state: Any) -> int:
    """'24-Gujarat', '24', 'Gujarat ' -> 24. 0 when it can't be told."""
    s = re.sub(r"\s+", " ", str(state or "").strip().lower()).replace("&", "and")
    m = re.match(r"^(\d{1,2})\b", s)
    code = m.group(1).zfill(2) if m else _BY_NAME.get(s, "")
    return int(code) if code in STATES else 0


def state_name(code: int) -> str:
    return STATES.get(str(code).zfill(2), "")


def unit_code(unit: Any) -> Tuple[str, bool]:
    """(code, known). 'Kg' -> KGS, 'Meter' -> MTR. A unit nobody listed goes as OTH, 'others'."""
    raw = str(unit or "Nos").strip()
    if raw.upper() in UNIT_CODES:
        return raw.upper(), True
    code = _UNITS.get(re.sub(r"[^a-z]", "", raw.lower()))
    return (code, True) if code else ("OTH", False)


def vehicle(v: Any) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(v or "").upper())


def clean_details(d: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    return {k: d[k] for k in DETAIL_KEYS if k in (d or {})}


def parse_when(v: Any) -> Optional[datetime]:
    """The gateway writes '27/12/2026 06:20:00 PM', in Indian time. The e-invoice side writes ISO."""
    s = re.sub(r"\s+", " ", str(v or "").strip())
    for fmt in ("%d/%m/%Y %I:%M:%S %p", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %I:%M %p", "%d/%m/%Y",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=IST)
        except ValueError:
            continue
    return None


# ---------------- validity ----------------
def validity_days(distance_km: Any, over_dimensional: bool = False) -> int:
    per = 20 if over_dimensional else 200
    km = _f(distance_km)
    return max(1, math.ceil(km / per)) if km > 0 else 1


def valid_until(generated: date, distance_km: Any, over_dimensional: bool = False) -> date:
    """The last day a bill covers. Day one ends at midnight of the day after it was made."""
    return generated + timedelta(days=validity_days(distance_km, over_dimensional))


# ---------------- what gets sent ----------------
def line_value(l: Dict[str, Any]) -> float:
    """A line's value after its discounts, the same arithmetic as server.compute_invoice_totals."""
    amt = _f(l.get("qty")) * _f(l.get("rate"))
    amt -= amt * _f(l.get("discount_pct")) / 100.0
    return round(max(amt - _f(l.get("discount_amount")), 0.0), 2)


def prepare(inv: Dict[str, Any], details: Dict[str, Any], company: Dict[str, Any], our_gstin: str,
            test: bool = False, test_buyer: str = "", now: Optional[datetime] = None) -> Dict[str, Any]:
    """Build the bill and say what is wrong with it.

    problems: things the government system refuses, or that would put a wrong bill on record. The
    bill isn't sent while there are any. warnings: worth a look, not a stop.
    """
    now = now or now_ist()
    today = now.date()
    d = clean_details(details)
    problems: List[str] = []
    warnings: List[str] = []

    if (inv.get("invoice_type") or "gst") != "gst":
        problems.append("Only GST sale invoices can be filed from here. Make this one on the e-way bill portal.")
    if inv.get("reverse_charge"):
        problems.append("Reverse charge invoices can't be filed from here yet. Make this one on the e-way bill portal.")
    if inv.get("status") == "draft":
        problems.append("This invoice is still a draft.")

    doc_no = str(inv.get("code") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9/-]{1,16}", doc_no):
        problems.append("The invoice number must be 16 characters or fewer, using only letters, digits, - and /.")  # 206
    doc_day = _day(inv.get("date"))
    if not doc_day:
        problems.append("The invoice has no date.")
    elif doc_day > today:
        problems.append("The invoice date is in the future.")                                                  # 207
    elif (today - doc_day).days > 180:
        problems.append("The invoice is more than 180 days old, so no e-way bill can be made for it.")         # 820

    # Who and where. The bill-to and bill-from states come from the GST numbers; the places the
    # goods leave from and arrive at come from the form.
    ours = gstin(our_gstin)
    if not is_gstin(ours):
        problems.append("Our own GSTIN is missing. Add it in Settings, Company.")                               # 208
    real_buyer = gstin(inv.get("customer_gstin"))
    if real_buyer in ("", "URP"):
        buyer = "URP"
    else:
        buyer = real_buyer
        if not is_gstin(real_buyer):
            problems.append("The customer's GSTIN isn't valid. It should be 15 letters and digits.")            # 212
    home = gstin(company.get("company_gstin"))
    from_state = int(home[:2]) if is_gstin(home) else (int(ours[:2]) if is_gstin(ours) else 0)
    act_from = state_code(d.get("dispatch_state"))
    act_to = state_code(d.get("ship_state"))
    if is_gstin(buyer):
        to_state = int(buyer[:2])
    else:
        to_state = state_code(inv.get("place_of_supply")) or act_to
    if is_gstin(buyer) and buyer == home:
        problems.append("The customer's GSTIN is the same as ours.")

    from_pin, to_pin = _pin(d.get("dispatch_pin")), _pin(d.get("ship_pin"))
    for ok, what in (
        (act_from, "the state the goods leave from"), (from_pin, "a 6-digit PIN code for the dispatch address"),
        (_text(d.get("dispatch_place"), 50), "the city the goods leave from"),
        (_text(d.get("dispatch_address") or company.get("company_address"), 120), "the dispatch address"),
        (act_to, "the state the goods go to"), (to_pin, "a 6-digit PIN code for the delivery address"),
        (_text(d.get("ship_place"), 50), "the city the goods go to"), (_text(d.get("ship_address"), 120), "the delivery address"),
    ):
        if not ok:
            problems.append(f"Add {what}.")                                                                    # 209-215, 230, 232

    ttype = TRANSACTION_TYPES.get(d.get("transaction_type") or "Regular", 1)
    other_from = bool(act_from and from_state and act_from != from_state)
    other_to = bool(act_to and to_state and act_to != to_state)
    if other_to and ttype not in (2, 4):
        problems.append(f"The goods go to {state_name(act_to)} but the customer is billed in {state_name(to_state)}. "
                        "Pick 'Bill To - Ship To' as the transaction type.")                                   # 644
    if other_from and ttype not in (3, 4):
        problems.append(f"The goods leave from {state_name(act_from)} but we bill from {state_name(from_state)}. "
                        "Pick 'Bill From - Dispatch From' as the transaction type.")                           # 643

    # Goods
    inter = bool(inv.get("is_interstate"))
    items, taxable = [], 0.0
    for i, l in enumerate(inv.get("lines") or [], 1):
        hsn = re.sub(r"\D", "", str(l.get("hsn") or ""))
        if len(hsn) not in (4, 6, 8):
            problems.append(f"Line {i} needs an HSN code of 4, 6 or 8 digits.")                                # 216, 282
        unit, known = unit_code(l.get("unit"))
        if not known:
            warnings.append(f"Line {i}: the unit '{_text(l.get('unit'), 20)}' has no government code, so it goes as 'Others'.")
        if _f(l.get("qty")) <= 0:
            problems.append(f"Line {i} has no quantity.")
        value, rate = line_value(l), _f(l.get("gst_rate"))
        taxable += value
        name = _text(l.get("description"), 100)
        items.append({
            "productName": name, "productDesc": name, "hsnCode": int(hsn or 0), "quantity": round(_f(l.get("qty")), 3),
            "qtyUnit": unit, "taxableAmount": value,
            "cgstRate": 0 if inter else rate / 2, "sgstRate": 0 if inter else rate / 2, "igstRate": rate if inter else 0,
            "cessRate": 0, "cessNonadvol": 0,
        })
    if not items:
        problems.append("The invoice has no lines.")                                                           # 233
    elif all(str(x["hsnCode"]).startswith("99") for x in items):
        problems.append("Every line is a service (HSN 99...). An e-way bill is only for goods.")               # 724

    # Money. TDS is what the customer holds back when paying; it doesn't lower the invoice's value.
    # Freight, packing, TCS and round-off go in "other value", so the figures add up to the total.
    taxable = round(taxable, 2)
    cgst, sgst, igst = (round(_f(inv.get(k)), 2) for k in ("cgst", "sgst", "igst"))
    total = round(_f(inv.get("total")) + _f(inv.get("tds")), 2)
    other = round(total - taxable - cgst - sgst - igst, 2)
    if total <= 0:
        problems.append("The invoice total is zero.")
    if other < -1:
        problems.append("The invoice total is less than its goods and tax together. Check the round-off on the invoice.")  # 620
    if is_gstin(buyer) and from_state and to_state and (igst or cgst or sgst) and inter != (from_state != to_state) and not other_to:
        problems.append("The invoice charges " + ("IGST" if inter else "CGST and SGST") + ", but we and the customer are in "
                        + ("the same state" if inter else "different states") + ". Correct the GST type on the invoice.")   # 218, 219

    # Transport. With a vehicle (or a transport document) the bill can travel. With only a
    # transporter ID it is Part A, and the transporter adds the vehicle.
    mode = d.get("mode") or "Road"
    veh = vehicle(d.get("vehicle_no"))
    trans_doc = re.sub(r"[^A-Za-z0-9/. -]", "", str(d.get("trans_doc_no") or "")).strip()[:15]
    trans_day = _day(d.get("trans_doc_date"))
    trans_id = gstin(d.get("transporter_id"))
    odc = d.get("vehicle_type") == "Over Dimensional Cargo"
    if trans_id and not re.fullmatch(r"[A-Z0-9]{15}", trans_id):
        problems.append("The transporter ID should be 15 letters and digits.")                                 # 222
    if veh and not 7 <= len(veh) <= 15:
        problems.append("The vehicle number doesn't look right. Write it like GJ01AB1234.")                     # 225
    if mode == "Road":
        moving = bool(veh)
        if not veh and not trans_id:
            problems.append("Add the vehicle number, or the transporter ID if the transporter will add the vehicle.")  # 226, 619
    else:
        moving = bool(trans_doc)
        if not trans_doc:
            problems.append(f"Add the transport document number for {mode.lower()}.")                          # 394
        elif not trans_day:
            problems.append("Add the date of the transport document.")                                         # 385
        if odc:
            problems.append("Over dimensional cargo is only for road.")                                        # 634
    if trans_day and doc_day and trans_day < doc_day:
        problems.append("The transport document can't be dated before the invoice.")                           # 362
    if not moving and trans_id and mode == "Road":
        warnings.append("No vehicle yet, so this makes Part A only. The goods can't leave until the vehicle is added.")

    km = int(_f(d.get("distance_km")))
    if km < 0 or km > 4000:
        problems.append("The distance must be between 1 and 4,000 km.")                                        # 221
    elif from_pin and from_pin == to_pin and not 1 <= km <= 100:
        problems.append("Both PIN codes are the same, so type the distance, from 1 to 100 km.")                # 721
    elif not km:
        warnings.append("No distance typed, so the government system works it out from the PIN codes.")

    if total and total <= 50000:
        warnings.append("This invoice is ₹50,000 or less. Usually no e-way bill is needed.")

    addr_from = _text(d.get("dispatch_address") or company.get("company_address"), 240)
    addr_to = _text(d.get("ship_address"), 240)
    payload = {
        "supplyType": "O", "subSupplyType": "1", "subSupplyDesc": "", "docType": "INV",
        "docNo": doc_no, "docDate": _dmy(doc_day), "transactionType": ttype,
        "fromGstin": ours, "fromTrdName": _text(company.get("company_name"), 100),
        "fromAddr1": addr_from[:120], "fromAddr2": addr_from[120:], "fromPlace": _text(d.get("dispatch_place"), 50),
        "fromPincode": from_pin, "actFromStateCode": act_from, "fromStateCode": from_state,
        "toGstin": buyer, "toTrdName": _text(inv.get("customer_name"), 100),
        "toAddr1": addr_to[:120], "toAddr2": addr_to[120:], "toPlace": _text(d.get("ship_place"), 50),
        "toPincode": to_pin, "actToStateCode": act_to, "toStateCode": to_state,
        "totalValue": taxable, "cgstValue": cgst, "sgstValue": sgst, "igstValue": igst, "cessValue": 0,
        "cessNonAdvolValue": 0, "otherValue": other, "totInvValue": total,
        "transporterId": trans_id, "transporterName": _text(d.get("transporter_name"), 100),
        "transMode": MODES.get(mode, "1") if moving else "", "transDistance": str(km),
        "vehicleNo": veh, "vehicleType": ("O" if odc else "R") if moving else "",
        "transDocNo": trans_doc, "transDocDate": _dmy(trans_day) if trans_doc else "",
        "itemList": items,
    }
    if test:
        # Real names never go to the test system, and a fresh number each time lets one invoice be
        # tried as often as needed.
        payload["docNo"] = "T" + now.strftime("%y%m%d%H%M%S")
        payload["toTrdName"] = "Test customer"
        if buyer != "URP":
            payload["toGstin"] = gstin(test_buyer) or TEST_BUYER_GSTIN
    return {"payload": payload, "problems": problems, "warnings": warnings, "summary": {
        "invoice": doc_no, "customer": inv.get("customer_name", ""), "customer_gstin": "Not registered" if buyer == "URP" else buyer,
        "from": ", ".join(x for x in (payload["fromPlace"], state_name(act_from), str(from_pin or "")) if x),
        "to": ", ".join(x for x in (payload["toPlace"], state_name(act_to), str(to_pin or "")) if x),
        "taxable": taxable, "tax": round(cgst + sgst + igst, 2), "other": other, "total": total,
        "transport": veh or trans_doc or (f"Transporter {trans_id}" if trans_id else ""), "mode": mode,
        "distance_km": km, "days": validity_days(km, odc) if km and moving else 0,
    }}


# ---------------- what an answer means ----------------
_MAYBE = re.compile(r"time[d ]?-? ?out|unavailable|gateway|no response|server (is )?(down|busy)|try (again|after)|internal (server )?error", re.I)
_DUPLICATE = re.compile(r"\b604\b|already generated for the same document", re.I)


def read_answer(status: int, body: Any) -> Dict[str, Any]:
    """outcome is one of
      ok       done; result holds the answer
      login    the gateway didn't accept our token or login; nothing was done
      refused  the government system said no; nothing was done
      unknown  no clear answer. The bill may exist, so nobody may file again before looking
    """
    j = body if isinstance(body, dict) else {}
    msg = j.get("message") or j.get("error_description") or j.get("error") or ""
    msg = _text(msg if isinstance(msg, str) else str(msg), 400)
    if j.get("success") is True and status < 400:
        return {"outcome": "ok", "result": j.get("result") if j.get("result") is not None else {}, "message": msg}
    if status in (401, 403):
        return {"outcome": "login", "message": msg}
    if j.get("success") is False or (400 <= status < 500 and msg):
        if _DUPLICATE.search(msg):
            return {"outcome": "refused", "duplicate": True, "message": msg}
        if not _MAYBE.search(msg):
            return {"outcome": "refused", "message": msg}
    return {"outcome": "unknown", "message": msg}


def record_from(result: Dict[str, Any], details: Dict[str, Any], now: Optional[datetime] = None) -> Dict[str, Any]:
    """The invoice fields for a bill the government system made, or {} when it gave no number. The
    number is kept as text: it has 12 digits today, and 14 are planned."""
    no = str(result.get("ewayBillNo") or result.get("ewbNo") or "").strip()
    if not no.isdigit():
        return {}
    made = parse_when(result.get("ewayBillDate") or result.get("ewbDate")) or now or now_ist()
    upto = parse_when(result.get("validUpto") or result.get("validUpTo"))
    alert = _text(result.get("alert"), 300)
    km = int(_f(details.get("distance_km")))
    m = re.search(r"distance\D*(\d{1,4})", alert, re.I)
    if not km and m:
        km = int(m.group(1))
    return {"eway_bill_no": no, "eway_generated_at": made.date().isoformat(), "eway_generated_ts": made.isoformat(),
            "eway_valid_until": upto.date().isoformat() if upto else "", "eway_distance_km": km, "eway_alert": alert}


def find_by_document(rows: Any, doc_no: str) -> Optional[Dict[str, Any]]:
    """The live bill for one invoice number in a day's list."""
    for r in rows if isinstance(rows, list) else []:
        if str(r.get("docNo") or "").strip().upper() == doc_no.strip().upper() and str(r.get("status") or "ACT").upper() == "ACT":
            return r
    return None


def lookup_days(started: Optional[datetime], doc_day: Any, now: Optional[datetime] = None) -> List[str]:
    """The days to look a lost bill up on, newest first: since we sent it, and the invoice's own day."""
    today = (now or now_ist()).date()
    first = max((started.astimezone(IST).date() if started else today - timedelta(days=1)), today - timedelta(days=3))
    days = [today - timedelta(days=i) for i in range((today - first).days + 1)]
    own = _day(doc_day)
    if own and own <= today and own not in days:
        days.append(own)
    return [_dmy(x) for x in days]


# ---------------- after a bill exists ----------------
def bill_state(inv: Optional[Dict[str, Any]], now: Optional[datetime] = None) -> str:
    """'' no bill, 'checking' sent without a clear answer, 'active', or 'expired'."""
    inv = inv or {}
    if not inv.get("eway_bill_no"):
        return "checking" if inv.get("eway_filing") else ""
    end = _day(inv.get("eway_valid_until")) or (parse_when(inv.get("eway_valid_until")) or datetime.max).date()
    if end == date.max:
        made = _day(inv.get("eway_generated_at")) or _day(inv.get("date"))
        if not made:
            return "active"
        # Part A without a vehicle can wait 15 days for one. A number typed by hand uses its distance.
        end = made + timedelta(days=15) if inv.get("eway_filed_via") else \
            valid_until(made, inv.get("eway_distance_km"), bool(inv.get("eway_over_dimensional")))
    return "expired" if end < (now or now_ist()).date() else "active"


_LINE_KEYS = ("description", "hsn", "qty", "unit", "rate", "discount_pct", "discount_amount", "gst_rate")
_CHARGE_KEYS = ("name", "amount", "pct", "gst_rate")
_BILL_KEYS = {"code": "invoice number", "date": "date", "customer_id": "customer", "customer_gstin": "customer's GSTIN",
              "place_of_supply": "state of supply", "is_interstate": "GST type", "invoice_type": "invoice type",
              "reverse_charge": "reverse charge", "round_off": "round-off", "tcs": "TCS"}


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, (int, float, bool)) or isinstance(b, (int, float, bool)):
        return abs(_f(a) - _f(b)) < 0.005
    return str(a or "").strip() == str(b or "").strip()


def changed(old: Dict[str, Any], new: Dict[str, Any]) -> List[str]:
    """Which parts of an invoice that are on its e-way bill an edit would change."""
    out = [label for k, label in _BILL_KEYS.items()
           if not (str(old.get(k) or "")[:10] == str(new.get(k) or "")[:10] if k == "date" else _same(old.get(k), new.get(k)))]
    for key, fields, label in (("lines", _LINE_KEYS, "items"), ("extra_charges", _CHARGE_KEYS, "charges")):
        a, b = old.get(key) or [], new.get(key) or []
        if len(a) != len(b) or any(not _same(x.get(f), y.get(f)) for x, y in zip(a, b) for f in fields):
            out.append(label)
    return out


def edit_block(old: Optional[Dict[str, Any]], new: Dict[str, Any], now: Optional[datetime] = None) -> str:
    """Why this edit can't be saved, or ''. While a bill is active, what is on it must stay as filed."""
    st = bill_state(old, now)
    if st == "expired":
        return "Invoice locked: its e-way bill validity period has ended, so it can no longer be edited."
    what = changed(old or {}, new) if st else []
    if st == "checking" and what:
        return "An e-way bill was sent for this invoice and the answer is still missing. Open its e-way bill page and press Look it up first."
    if what:
        return f"This invoice has an active e-way bill, so its {', '.join(what)} can't change. Cancel the e-way bill first (within 24 hours of making it)."
    return ""


def delete_block(old: Optional[Dict[str, Any]], now: Optional[datetime] = None) -> str:
    st = bill_state(old, now)
    if st == "expired":
        return "Invoice locked: its e-way bill validity period has ended. Issue a credit note instead of deleting it."
    if st == "active":
        return "This invoice has an active e-way bill. Cancel the e-way bill first, or issue a credit note."
    if st == "checking":
        return "An e-way bill was sent for this invoice and the answer is still missing. Open its e-way bill page and press Look it up first."
    return ""


def cancel_block(made: Any, now: Optional[datetime] = None) -> str:
    try:
        when = datetime.fromisoformat(str(made or ""))
    except ValueError:
        return ""           # typed by hand: only the government system knows the hour it was made
    if when.tzinfo is None:
        when = when.replace(tzinfo=IST)
    return "" if (now or now_ist()) - when <= timedelta(hours=24) else \
        "An e-way bill can be cancelled only within 24 hours of making it."
