"""What GST rules ask each printed document to carry, and the arithmetic behind it.

Pure module: no database, no network. server.py stores the fields and passes documents in; both the
original PDF and the layouts in pdf_layouts.py print what print_meta() returns, so every layout
carries the same particulars.

Where each particular comes from (CGST Rules, 2017):
  rule 46   tax invoice: (d)(e) buyer and state, (g) HSN, (k)-(m) value after discount, rate, tax,
            (n) place of supply, (p) whether tax is payable on reverse charge; the proviso on exports
            fixes the endorsement wording and asks for the country of destination
  rule 48   three marked copies of an invoice for goods
  rule 49   bill of supply (no tax columns, no reverse charge line)
  rule 53   credit note: number and date of the invoice it corrects
  rule 55   delivery challan, job work included: HSN, value, place of supply when it leaves the
            state, three marked copies
Quotations, proformas, orders and purchase bills are not documents these rules prescribe. For them
only the kind of tax (CGST+SGST or IGST) has to be right.
"""
import re
from typing import Any, Callable, Dict, List, Optional

STATES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand",
    "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura", "17": "Meghalaya",
    "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh",
    "24": "Gujarat", "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra", "29": "Karnataka",
    "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh", "97": "Other Territory",
}
_ALIASES = {"orissa": "21", "pondicherry": "34", "uttaranchal": "05", "chattisgarh": "22", "telengana": "36",
            "daman and diu": "26", "dadra and nagar haveli": "26", "new delhi": "07"}
_BY_NAME = {**{v.lower(): k for k, v in STATES.items()}, **_ALIASES}
_GSTIN = re.compile(r"^\d{2}[A-Z0-9]{13}$")

# Rule 46, third proviso. The words are fixed, so they are not shortened.
_ENDORSE = "SUPPLY MEANT FOR EXPORT/SUPPLY TO SEZ UNIT OR SEZ DEVELOPER FOR AUTHORISED OPERATIONS "
ENDORSE_IGST = _ENDORSE + "ON PAYMENT OF INTEGRATED TAX"
ENDORSE_LUT = _ENDORSE + "UNDER BOND OR LETTER OF UNDERTAKING WITHOUT PAYMENT OF INTEGRATED TAX"

COPIES = {
    "invoice": ("ORIGINAL FOR RECIPIENT", "DUPLICATE FOR TRANSPORTER", "TRIPLICATE FOR SUPPLIER"),
    "challan": ("ORIGINAL FOR CONSIGNEE", "DUPLICATE FOR TRANSPORTER", "TRIPLICATE FOR CONSIGNER"),
}


def _f(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def state_code(state: Any) -> str:
    """'24-Gujarat', '24', 'Gujarat ' -> '24'. Empty when it can't be told."""
    s = re.sub(r"\s+", " ", str(state or "").strip().lower())
    m = re.match(r"^(\d{1,2})\b", s)
    if m:
        c = m.group(1).zfill(2)
        return c if c in STATES else ""
    return _BY_NAME.get(s.replace("&", "and"), "")


def state_label(state: Any) -> str:
    """The state's name and code, '24-Gujarat'. Text that isn't a known state comes back as typed."""
    c = state_code(state)
    return f"{c}-{STATES[c]}" if c else str(state or "").strip()


def gstin_state(gstin: Any) -> str:
    g = str(gstin or "").strip().upper()
    return state_label(g[:2]) if _GSTIN.match(g) and g[:2] in STATES else ""


def party_state(party: Optional[Dict[str, Any]], gstin: Any = "") -> str:
    """A party's state. The GSTIN decides, because it is the registration the document is made out to."""
    p = party or {}
    return gstin_state(gstin or p.get("gstin")) or state_label(p.get("state"))


def is_taxed(doc: Dict[str, Any]) -> bool:
    """Whether GST is worked out on this document at all."""
    kind = doc.get("invoice_type") or "gst"
    return kind == "gst" or (kind == "export" and doc.get("export_tax") == "igst")


def apply_totals(doc: Dict[str, Any], compute: Callable[..., Dict[str, float]], with_gst_total=False) -> Dict[str, Any]:
    """Work out a sale invoice's or purchase bill's totals in place.

    `compute` is server.compute_invoice_totals. On top of it:
      - an untaxed document (non-GST, export under LUT) carries no tax on lines or on freight;
      - a supply abroad or to an SEZ is always inter-state, so its tax is IGST;
      - under reverse charge the supplier charges no tax. The tax the recipient owes the government
        is kept in rcm_*, out of the total.
    """
    if (doc.get("invoice_type") or "gst") == "export":
        doc["is_interstate"] = True
    if not is_taxed(doc):
        for x in list(doc.get("lines") or []) + list(doc.get("extra_charges") or []):
            x["gst_rate"] = 0
    t = compute(doc.get("lines") or [], bool(doc.get("is_interstate")), doc.get("round_off", 0), doc.get("tds", 0),
                doc.get("extra_charges"), doc.get("tcs", 0))
    rcm = {"rcm_cgst": 0.0, "rcm_sgst": 0.0, "rcm_igst": 0.0}
    if doc.get("reverse_charge"):
        owed = t["cgst"] + t["sgst"] + t["igst"]
        rcm = {f"rcm_{k}": t[k] for k in ("cgst", "sgst", "igst")}
        t.update(cgst=0.0, sgst=0.0, igst=0.0, charges_gst=0.0, total=round(t["total"] - owed, 2))
    if with_gst_total:
        t["gst_total"] = round(t["cgst"] + t["sgst"] + t["igst"], 2)
    doc.update(t); doc.update(rcm)
    return doc


def interstate(doc: Dict[str, Any], party: Optional[Dict[str, Any]], company: Optional[Dict[str, Any]], gstin: Any = "") -> bool:
    """IGST or CGST+SGST. What the document says wins; quotations and credit notes don't say, so
    theirs comes from the tax they hold, or from the two states."""
    if doc.get("is_interstate") is not None:
        return bool(doc["is_interstate"])
    if _f(doc.get("igst")) or _f(doc.get("rcm_igst")):
        return True
    if _f(doc.get("cgst")) or _f(doc.get("sgst")):
        return False
    c = company or {}
    ours = state_code(gstin_state(c.get("company_gstin")) or c.get("company_state"))
    theirs = state_code(party_state(party, gstin))
    return bool(ours and theirs and ours != theirs)


_SALES = ("invoice", "credit_note", "delivery_challan", "proforma", "sale_order")


def print_meta(kind: str, doc: Dict[str, Any], party: Optional[Dict[str, Any]] = None,
               company: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The GST particulars one document prints. `kind` is the pdf_layouts document key.

      gst_facts     [(label, value)] for the document details box
      gst_notices   lines printed in full above the items (export wording, reverse charge)
      party_state   the other party's state, name and code
      party_gstin   the GSTIN this document is made out to
      place_of_supply, is_interstate, taxed, reverse_charge
    """
    party, company = party or {}, company or {}
    gstin = doc.get("customer_gstin") or doc.get("supplier_gstin") or party.get("gstin") or ""
    state = party_state(party, gstin)
    inter = interstate(doc, party, company, gstin)
    pos = state_label(doc.get("place_of_supply"))
    export = (doc.get("invoice_type") or "gst") == "export"
    abroad = export and doc.get("export_to") != "sez"
    if not pos and not abroad and (kind in _SALES or (kind == "job_work_out" and _leaves_state(state, company))):
        pos = state
    rc = bool(doc.get("reverse_charge"))
    facts: List[tuple] = []
    notices: List[str] = []
    if kind == "invoice" and (doc.get("invoice_type") or "gst") != "non_gst":
        facts.append(("Reverse Charge", "Yes" if rc else "No"))
    elif kind == "vendor_bill" and rc:
        facts.append(("Reverse Charge", "Yes"))
    if kind == "invoice" and export:
        paid = doc.get("export_tax") == "igst"
        notices.append(ENDORSE_IGST if paid else ENDORSE_LUT)
        if abroad and doc.get("export_country"):
            facts.append(("Country of Destination", str(doc["export_country"])))
        lut = doc.get("lut_no") or company.get("company_lut_no")
        if not paid and lut:
            facts.append(("LUT No.", str(lut)))
    if rc and kind in ("invoice", "vendor_bill"):
        owed = [(n, _f(doc.get(f"rcm_{k}"))) for n, k in (("CGST", "cgst"), ("SGST", "sgst"), ("IGST", "igst"))]
        parts = ", ".join(f"{n} ₹ {v:,.2f}" for n, v in owed if v)
        notices.append("Tax is payable by the recipient under reverse charge" + (f": {parts}." if parts else ".") +
                       " It is not included in the total.")
    return {"gst_facts": facts, "gst_notices": notices, "party_state": state or (pos if not gstin and not abroad else ""),
            "party_gstin": str(gstin), "place_of_supply": pos, "is_interstate": inter, "taxed": is_taxed(doc),
            "reverse_charge": rc}


def _leaves_state(state: str, company: Dict[str, Any]) -> bool:
    ours = state_code(gstin_state(company.get("company_gstin")) or company.get("company_state"))
    return bool(ours and state_code(state) and state_code(state) != ours)


def tax_rows(lines: List[Dict[str, Any]], charges: List[Dict[str, Any]], inter: bool) -> List[Dict[str, Any]]:
    """Tax summary rows, one per HSN and rate: value after discount, and freight or packing that
    carries tax. The figures add up to the tax inside the document's total."""
    bucket: Dict[tuple, float] = {}
    for l in lines or []:
        gross = _f(l.get("qty")) * _f(l.get("rate"))
        disc = _f(l.get("discount_amount")) or gross * _f(l.get("discount_pct")) / 100
        key = (str(l.get("hsn") or ""), _f(l.get("gst_rate")))
        bucket[key] = bucket.get(key, 0.0) + max(gross - disc, 0.0)
    for c in charges or []:
        if _f(c.get("gst_rate")) and _f(c.get("amount")):
            key = ("Charges", _f(c.get("gst_rate")))
            bucket[key] = bucket.get(key, 0.0) + _f(c.get("amount"))
    rows = []
    for (hsn, rate), value in bucket.items():
        tax = value * rate / 100
        rows.append({"hsn": hsn, "taxable": value, "igst_rate": rate if inter else 0.0, "igst_amt": tax if inter else 0.0,
                     "cgst_rate": 0.0 if inter else rate / 2, "sgst_rate": 0.0 if inter else rate / 2,
                     "cgst_amt": 0.0 if inter else tax / 2, "sgst_amt": 0.0 if inter else tax / 2, "total_tax": tax})
    return rows


def copy_labels(kind: str, copy: Any) -> List[str]:
    """Markings for the copies asked for: 'original', 'duplicate', 'triplicate' or 'all'. Any other
    text is printed as it is."""
    three = COPIES[kind]
    s = str(copy or "").strip()
    if s.lower() == "all":
        return list(three)
    return [{"": three[0], "original": three[0], "duplicate": three[1], "triplicate": three[2]}.get(s.lower(), s)]
