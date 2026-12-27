// Deciding CGST+SGST vs IGST from two state strings.
//
// Under GST the split is by place of supply: same state as the seller means CGST+SGST, a
// different state means IGST. Getting it wrong is not cosmetic — it is the wrong tax on a
// document you file, so this is derived from the data rather than left as a dropdown someone
// remembers to change.
//
// The awkward part is that states are written inconsistently across the ERP: "24-Gujarat" in
// company settings, "Gujarat" on a supplier imported from Vyapar, sometimes "GUJARAT " with a
// stray space, occasionally just "24". So compare on the GST state code when either side has
// one, and fall back to a normalised name when neither does.

const CODE_BY_NAME = {
  "jammu and kashmir": "01", "himachal pradesh": "02", "punjab": "03", "chandigarh": "04",
  "uttarakhand": "05", "uttaranchal": "05", "haryana": "06", "delhi": "07",
  "rajasthan": "08", "uttar pradesh": "09", "bihar": "10", "sikkim": "11",
  "arunachal pradesh": "12", "nagaland": "13", "manipur": "14", "mizoram": "15",
  "tripura": "16", "meghalaya": "17", "assam": "18", "west bengal": "19",
  "jharkhand": "20", "odisha": "21", "orissa": "21", "chhattisgarh": "22", "chattisgarh": "22",
  "madhya pradesh": "23", "gujarat": "24", "daman and diu": "26", "dadra and nagar haveli": "26",
  "maharashtra": "27", "karnataka": "29", "goa": "30", "lakshadweep": "31",
  "kerala": "32", "tamil nadu": "33", "puducherry": "34", "pondicherry": "34",
  "andaman and nicobar islands": "35", "telangana": "36", "telengana": "36",
  "andhra pradesh": "37", "ladakh": "38", "other territory": "97",
};

const clean = (s) => String(s || "").trim().toLowerCase().replace(/\s+/g, " ");

/** "24-Gujarat" / "24" / "Gujarat" -> "24". Empty when the state can't be identified. */
export function stateCode(state) {
  const s = clean(state);
  if (!s) return "";
  const lead = s.match(/^(\d{1,2})\b/);                  // "24-gujarat", "24 gujarat", "24"
  if (lead) return lead[1].padStart(2, "0");
  const name = s.replace(/^\d+\s*[-–—]\s*/, "")           // strip any leading code
               .replace(/[^a-z& ]/g, "").trim();
  return CODE_BY_NAME[name] || "";
}

/**
 * true  -> IGST, false -> CGST+SGST, null -> not enough information to decide.
 *
 * null matters: if either state is missing or unrecognised we must NOT silently pick a tax
 * treatment. The caller leaves the existing choice alone and the user decides.
 */
export function isInterstate(companyState, partyState) {
  const a = stateCode(companyState);
  const b = stateCode(partyState);
  if (!a || !b) {
    const na = clean(companyState).replace(/^\d+\s*[-–—]\s*/, "");
    const nb = clean(partyState).replace(/^\d+\s*[-–—]\s*/, "");
    if (!na || !nb) return null;
    return na !== nb;
  }
  return a !== b;
}

/** Display name without the code: "24-Gujarat" -> "Gujarat". */
export const stateName = (state) =>
  String(state || "").trim().replace(/^\d+\s*[-–—]\s*/, "");

const NAME_BY_CODE = Object.entries(CODE_BY_NAME).reduce((m, [n, c]) => (m[c] ? m : { ...m, [c]: n }), {});
const titled = (s) => s.replace(/\b(?!and\b)[a-z]/g, (x) => x.toUpperCase());

/** The state a GSTIN is registered in, "24-Gujarat". Empty when it isn't a full GSTIN. */
export function gstinState(gstin) {
  const g = String(gstin || "").trim().toUpperCase();
  const name = /^\d{2}[A-Z0-9]{13}$/.test(g) && NAME_BY_CODE[g.slice(0, 2)];
  return name ? `${g.slice(0, 2)}-${titled(name)}` : "";
}

/** A party's state: from its GSTIN when it has one, else the state typed on the party. */
export const partyState = (p) => gstinState(p?.gstin) || p?.state || "";

/**
 * What a GST invoice still lacks, in plain words (CGST rule 46). Shown under the totals while
 * typing; it never blocks saving, because an invoice is often prepared before every detail is in.
 */
export function invoiceGaps(f, lines, party) {
  if (f.invoice_type === "non_gst") return [];
  const out = [];
  const used = lines.filter(l => (l.description || "").trim());
  const noHsn = used.filter(l => !String(l.hsn || "").trim()).length;
  if (noHsn) out.push(`HSN code on ${noHsn} ${noHsn === 1 ? "line" : "lines"}`);
  const abroad = f.invoice_type === "export" && f.export_to !== "sez";
  if (party && !String(party.address || "").trim()) out.push("customer address");
  if (abroad) {
    if (!String(f.export_country || "").trim()) out.push("country of destination");
  } else if (f.customer_id && !String(f.place_of_supply || "").trim()) out.push("state of supply");
  const code = String(f.code || "").trim();
  if (code && !/^[A-Za-z0-9/-]{1,16}$/.test(code)) out.push("an invoice number of 16 characters or fewer, using only letters, digits, - and /");
  return out;
}

/** Per-unit rate after line discounts, for return lines, which hold no discount of their own. */
export function netRate(l) {
  const qty = Number(l.qty || 0), rate = Number(l.rate || 0);
  if (!qty) return rate;
  const gross = qty * rate;
  const off = gross * Number(l.discount_pct || 0) / 100 + Number(l.discount_amount || 0);
  return Math.round(Math.max(gross - off, 0) / qty * 100) / 100;
}
