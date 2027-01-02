"""Made-up documents for the previews in Settings > PDF layouts.

Nothing here is a real customer, price or measurement. The company details come from Settings, so a
preview shows the real letterhead around invented contents. Three scenarios: "typical", "long" (many
items, several pages) and "interstate" (another state's buyer, IGST, discounts, long names).
sample_trade also makes "export" and "reverse_charge" invoices, for the tests; they aren't offered in Settings."""
from typing import Any, Callable, Dict, List

import gst_docs

SCENARIOS = {"typical": "Typical", "long": "Long list", "interstate": "Other state (IGST)"}

_ITEMS = [("Brazing fixture, two-station, with resting pins", "84662000", 2, "Nos", 48500, 18),
          ("Milling jig plate EN8, ground both sides", "84662000", 4, "Nos", 6250.5, 18),
          ("Locating pin Ø12 h6, hardened 58-60 HRC", "73269099", 16, "Pcs", 185, 18),
          ("Toggle clamp mounting block", "84662000", 8, "Set", 940, 18),
          ("Inspection gauge, go/no-go, Ø25 H7", "90318000", 1, "Nos", 12750, 18),
          ("Soft jaws, aluminium 6061", "84662000", 6, "Nos", 1375, 18),
          ("Sensor bracket, laser cut SS304", "73269099", 12, "Nos", 412.25, 18),
          ("Drill bush Ø8.5, press fit", "84662000", 24, "Pcs", 96, 18)]


def _lines(n: int, discounts: bool, long_text: bool) -> List[Dict[str, Any]]:
    out = []
    for i in range(n):
        d, hsn, qty, unit, rate, gst = _ITEMS[i % len(_ITEMS)]
        l = {"description": d, "item_code": f"SMP-{1001 + i}", "hsn": hsn, "qty": qty, "unit": unit, "rate": rate, "gst_rate": gst}
        if discounts and i % 3 == 0:
            l["discount_pct"] = 5
        if long_text and i % 2 == 0:
            l["description"] = d + ", machined to drawing SAMPLE-000 rev C, with dimensional report, surface treatment and two spare pins, packed for road transport"
        out.append(l)
    return out


_TITLES = {"invoice": ("Tax Invoice", "Bill To"), "quotation": ("Quotation", "To"), "proforma": ("Proforma Invoice", "To"),
           "sale_order": ("Sale Order", "Customer"), "delivery_challan": ("Delivery Challan", "Ship To"), "credit_note": ("Credit Note", "Bill To"),
           "purchase_order": ("Purchase Order", "Supplier"), "vendor_bill": ("Purchase Bill", "Supplier"), "job_work_out": ("Job Work Out Challan", "Job Worker")}


def sample_trade(doc_type: str, scenario: str, company: Dict[str, Any], compute: Callable[..., Dict[str, float]]) -> Dict[str, Any]:
    """Arguments for one trade document, the same ones server._build_doc_pdf takes, plus `record`."""
    title, party_label = _TITLES[doc_type]
    inter, many = scenario == "interstate", scenario == "long"
    lines = _lines(45 if many else 5, inter, inter)
    buying = doc_type in ("purchase_order", "vendor_bill", "job_work_out")
    word = "Supplier" if buying else "Customer"
    if inter:
        name = f"Sample {word} Precision Automotive Components and Assemblies Private Limited (Unit III)"
        addr, state, gst = "Survey No. 000, Sample Industrial Park, Phase 2, Near the Transport Office, Hosur, Krishnagiri District, Tamil Nadu 635126", "33-Tamil Nadu", "33AAAAA0000A1Z0"
    else:
        name, addr, state, gst = f"Sample {word} Pvt. Ltd.", "Plot 000, Sample Industrial Estate, Phase 1, Ahmedabad 380000", "24-Gujarat", "24AAAAA0000A1Z0"
    if scenario == "export":
        name, addr, state, gst = "Sample Customer GmbH", "Musterstrasse 00, 00000 Musterstadt, Germany", "", ""
    charges = [] if doc_type in ("delivery_challan", "credit_note", "job_work_out") else \
        [{"name": "Packing & forwarding", "pct": 2, "amount": 0, "gst_rate": 18}, {"name": "Freight", "amount": 1200, "gst_rate": 0}]
    record: Dict[str, Any] = {}
    meta: Dict[str, Any] = {}
    doc: Dict[str, Any] = {"is_interstate": inter, "extra_charges": charges}
    if doc_type == "job_work_out":
        lines = [{"description": l["description"], "item_code": l["item_code"], "hsn": l["hsn"], "process": ["Zinc plating", "Surface grinding", "Hardening"][i % 3],
                  "qty_sent": l["qty"], "unit": l["unit"], "rate": 45.0, "material_value": l["rate"]} for i, l in enumerate(lines)]
        totals: Dict[str, Any] = {"subtotal": 0, "total": 0, "gst_total": 0}      # the route finds no totals on a challan
        breakup = {"cgst": 0, "sgst": 0, "igst": 0}
        record = {"expected_return_date": "2027-01-15", "reference": "WO-SAMPLE-12"}
    else:
        if scenario == "export":
            doc.update(invoice_type="export", export_country="Germany", lut_no="AD240000000000X")
        doc.update(lines=lines, reverse_charge=scenario == "reverse_charge")
        t = gst_docs.apply_totals(doc, compute)
        totals = {"subtotal": t["subtotal"], "total": t["total"], "gst_total": t["cgst"] + t["sgst"] + t["igst"], "charges_total": t["charges_total"], "extra_charges": charges}
        breakup = {k: t[k] for k in ("cgst", "sgst", "igst")}
    ship = None
    if doc_type in ("invoice", "proforma"):
        meta.update({"due_date": "2027-01-25", "place_of_supply": state, "payment_mode": "Bank transfer", "po_number": "SAMPLE-4500", "po_date": "2026-12-10",
                     "purchaser_name": "Sample Buyer", "purchaser_phone": "+91 00000 00000"})
    if doc_type == "invoice":
        if scenario == "export":
            title = "Export Invoice"
        ship = {"name": name, "address": addr, "gstin": gst}
        meta["custom_fields"] = {"Vehicle No.": "GJ00XX0000"}
    elif doc_type == "quotation":
        record = {"valid_until": "2027-01-25", "contact_person": "Sample Buyer"}
    elif doc_type in ("purchase_order", "sale_order"):
        # What we buy is delivered to us, so a purchase's place of supply is our own state.
        record = {"delivery_date": "2027-01-20", "reference": "SAMPLE-REF-7", "place_of_supply": state if doc_type == "sale_order" else gst_docs.state_label("24"), "is_interstate": inter}
    elif doc_type == "vendor_bill":
        meta.update({"due_date": "2027-01-25", "place_of_supply": gst_docs.state_label("24")})
    elif doc_type == "credit_note":
        record = {"original_invoice_code": "SAMPLE/26-27/0101", "original_invoice_date": "2026-12-01"}
    elif doc_type == "delivery_challan":
        meta["place_of_supply"] = state
    doc.update(place_of_supply=meta.get("place_of_supply") or record.get("place_of_supply"))
    party = {"address": addr, "phone": "+91 00000 00000", "gstin": gst, "state": state}
    g = gst_docs.print_meta(doc_type, doc, party, company)
    meta.update({k: v for k, v in g.items() if k not in ("party_state", "party_gstin")})
    return dict(title=title, code="SAMPLE/26-27/0187", party_label=party_label, party_name=name, date_s="2026-12-26", lines=lines, totals=totals,
                gst_breakup=breakup, company=company, notes="Sample document. Not a real transaction.", tpl={},
                party_extra={**party, "state": g["party_state"]}, ship_to=ship, doc_meta=meta,
                copy_label={"invoice": "ORIGINAL FOR RECIPIENT", "proforma": "PROFORMA INVOICE", "delivery_challan": "ORIGINAL FOR CONSIGNEE", "job_work_out": "ORIGINAL FOR CONSIGNEE"}.get(doc_type, ""), record=record)


def sample_statement(scenario: str) -> Dict[str, Any]:
    n = 70 if scenario == "long" else 11
    run, tx = 125000.0, []
    for i in range(n):
        sale = i % 3 != 2
        amt = 18500.0 + 1375.5 * (i % 7)
        run += amt if sale else -amt * 1.6
        tx.append({"date": f"2026-{4 + i * 8 // n:02d}-{1 + (i * 5) % 28:02d}", "type": "Sale Invoice" if sale else "Payment In", "ref": f"SAMPLE/26-27/{100 + i:04d}" if sale else f"RCPT-{i:03d}",
                   "debit": amt if sale else 0, "credit": 0 if sale else round(amt * 1.6, 2), "running": round(run, 2)})
    name = "Sample Customer Precision Automotive Components and Assemblies Private Limited (Unit III)" if scenario == "interstate" else "Sample Customer Pvt. Ltd."
    return {"party": {"name": name, "gstin": "24AAAAA0000A1Z0"}, "kind": "customer", "opening_balance": 125000.0, "closing_balance": round(run, 2), "transactions": tx}


def sample_pnl(scenario: str) -> Dict[str, Any]:
    cats = ["Salaries and wages", "Electricity", "Rent", "Tooling and consumables", "Repairs and maintenance", "Freight", "Office expenses", "Professional fees"]
    if scenario == "long":
        cats += [f"Sample expense head {i}" for i in range(1, 31)]
    ex = [{"category": c, "amount": 42000.0 + 3150 * (i % 9)} for i, c in enumerate(cats)]
    ind = sum(e["amount"] for e in ex)
    sales, ret, op, pur, cl, direct = 8450000.0, 62000.0, 510000.0, 3920000.0, 640000.0, 410000.0
    cogs = op + pur - cl
    gp = sales - cogs - direct
    return {"sales": sales, "sales_returns": ret, "opening_stock": op, "purchases": pur, "closing_stock": cl, "cogs": cogs, "direct_expenses": direct,
            "gross_profit": gp, "expenses_by_category": ex, "indirect_expenses": ind, "net_profit": gp - ind}


def sample_balance_sheet(scenario: str) -> Dict[str, Any]:
    acc = [{"name": "Sample Bank current account", "balance": 812000.0}, {"name": "Cash in hand", "balance": 24500.0}]
    if scenario == "long":
        acc += [{"name": f"Sample account {i}", "balance": 1000.0 * i} for i in range(1, 31)]
    cash = sum(a["balance"] for a in acc)
    rec, inv, tds, itc = 1965000.0, 640000.0, 38500.0, 121400.0
    ta = cash + rec + inv + tds + itc
    pay, gst, tdsp = 884000.0, 96500.0, 12300.0
    tl = pay + gst + tdsp
    return {"as_of": "2026-12-26", "assets": {"cash_bank": cash, "accounts": acc, "receivable": rec, "inventory": inv, "tds_receivable": tds, "gst_credit": itc, "total": ta},
            "liabilities": {"payable": pay, "gst_payable": gst, "tds_payable": tdsp, "total": tl},
            "equity": {"opening_capital": 1000000.0, "retained_earnings": ta - tl - 1000000.0, "adjustment": 0, "total": ta - tl}}


def sample_qc(scenario: str) -> Dict[str, Any]:
    n = 22 if scenario == "long" else 7
    nom = [120.0, 85.5, 25.0, 12.0, 8.5, 60.25, 45.0, 32.0, 16.0]
    dims = [{"label": f"D{i + 1}", "raw_spec": f"{nom[i % 9]:g} ±0.02"} for i in range(n)]
    samples = [{"sample_no": s + 1, "measurements": [round(nom[i % 9] + ((s * 7 + i * 3) % 5 - 2) * 0.005, 3) for i in range(n)],
                "result": "fail" if s == 3 else "pass", "sign": "SQ"} for s in range(5)]
    return {"report_no": "QC-SAMPLE-014", "code": "QC-SAMPLE-014", "inspection_date": "2026-12-26", "supplier_name": "Sample Supplier Pvt. Ltd.", "invoice_no": "SAMPLE-77",
            "invoice_date": "2026-12-24", "part_name": "Locating pin", "part_number": "SMP-1003", "drawing_name": "SAMPLE-000 rev C", "inspector_name": "Sample Inspector",
            "dimensions": dims, "samples": samples, "overall_result": "pass"}


def sample_ncr(scenario: str) -> Dict[str, Any]:
    long = " The affected batch was identified, segregated and tagged, and the stock at the next operation was checked piece by piece." * (6 if scenario == "long" else 1)
    return {"code": "NCR-SAMPLE-009", "date": "2026-12-26", "source": "production", "process_name": "CNC milling", "product": "Milling jig plate", "part_number": "SMP-1002",
            "qty": 3, "customer_name": "Sample Customer Pvt. Ltd.", "description": "Bore Ø25 H7 measured 25.034 mm on three plates." + long,
            "root_cause": "Boring bar insert worn past its change interval." + long, "correction": "Plates bored and sleeved to size.", "disposition": "rework",
            "capa_code": "CAPA-SAMPLE-004", "status": "open", "remarks": ""}


def sample_capa(scenario: str) -> Dict[str, Any]:
    long = " The change was explained to both shifts and added to the setup sheet at the machine." * (6 if scenario == "long" else 1)
    return {"code": "CAPA-SAMPLE-004", "date": "2026-12-26", "source": "ncr", "ncr_code": "NCR-SAMPLE-009", "iso_clause": "8.7, 10.2",
            "nonconformity": "Bore oversize on three plates.", "root_cause": "No insert life limit in the program.", "corrective_action": "Insert life set to 40 bores." + long,
            "preventive_action": "Tool life review added to every new program." + long, "responsibility": "Sample Supervisor", "target_date": "2027-01-10",
            "risk_assessment": "Low", "effectiveness": "To be checked on the next three batches.", "status": "in_progress"}


def sample_iso(scenario: str) -> Dict[str, Any]:
    body = ("<h1>1. Purpose</h1><p>To make sure measuring instruments give <b>reliable results</b> and are checked at planned intervals.</p>"
            "<h1>2. Scope</h1><p>All instruments used to accept material, parts in process and finished goods.</p>"
            "<h1>3. Procedure</h1><ul><li>List each instrument with its range, least count and number.</li><li>Check it against a traceable master before use.</li>"
            "<li>Remove it from use when the error is over the limit.</li></ul>"
            "<table><tr><td>Instrument</td><td>Least count</td><td>Interval</td></tr><tr><td>Vernier caliper</td><td>0.01 mm</td><td>12 months</td></tr>"
            "<tr><td>Outside micrometer</td><td>0.001 mm</td><td>6 months</td></tr><tr><td>Bore gauge</td><td>0.001 mm</td><td>6 months</td></tr></table>"
            "<h2>4. Records</h2><p>Calibration certificates are kept for three years.</p>")
    return {"title": "Control of measuring instruments (sample)", "code": "PR/SAMPLE/01", "category": "QMS Procedure", "revision": 2,
            "html_content": body * (5 if scenario == "long" else 1)}


def sample_register(scenario: str) -> Dict[str, Any]:
    cols = [{"key": "m", "label": "Machine"}, {"key": "c", "label": "Check done"}, {"key": "r", "label": "Reading"}, {"key": "a", "label": "Action taken"}, {"key": "s", "label": "Checked by"}]
    n = 60 if scenario == "long" else 9
    entries = [{"date": f"2026-12-{1 + i % 28:02d}", "data": {"m": f"Sample VMC {1 + i % 3}", "c": ["Coolant level", "Way oil", "Spindle warm-up"][i % 3], "r": ["OK", "Low", "15 min"][i % 3],
                "a": "Topped up and leak checked at the pump fitting" if i % 3 == 1 else "None", "s": "Sample Operator"}} for i in range(n)]
    return {"t": {"name": "Machine daily check register (sample)", "code": "F/SAMPLE/02", "department": "Production", "frequency": "daily"}, "cols": cols, "entries": entries}


def sample_fixture(scenario: str) -> Dict[str, Any]:
    more = 5 if scenario == "long" else 1
    return {"meta": {"part_name": "Sample bracket"}, "concept": {
        "fixture_type": "Manual milling fixture", "summary": "Two-station fixture holding the bracket on its machined base for drilling and slot milling.",
        "locating_scheme": "Three rest pads on the base, two pins on the long edge, one on the short edge.",
        "locators": ["Two Ø12 h6 round pins", "One diamond pin"] * more, "clamping": ["Two strap clamps, 30 mm travel", "Hand torque 12 Nm"] * more, "supports": ["One adjustable jack under the web"],
        "base_plate": "EN8, 300 x 200 x 25 mm, ground.", "actuation": "Manual.",
        "standard_components": [{"item": "Strap clamp M10", "qty": 2, "note": "Black finish"}, {"item": "Dowel pin Ø8 m6", "qty": 4, "note": ""}] * more,
        "access_and_clearance": ["Drill chuck clears the clamp by 14 mm"], "distortion_risks": ["Thin web: clamp over the rest pads only"] * more,
        "inspection_points": ["Pin position within 0.01 mm"], "estimated_build": {"cost_inr": 28500, "time_days": 9}, "assumptions": "Casting base already machined."}}
