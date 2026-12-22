"""People directory: candidates for hiring and buyers for sales, filled from licensed data providers.

Sales > People and HR > People read from db.people. Rows come from three places, never from
LinkedIn pages themselves:
  - Coresignal's Employee API (profiles: name, headline, current role and company, place, career)
  - Apollo.io's People Enrichment (work email, and a mobile number when asked for, each billed)
  - a CSV export from either service, imported by hand

This file holds the parts that need no database or network, so they can be tested alone:
the lists and their keywords, the Coresignal query builder, record normalising, the "may be
looking" signal, profile highlights, and distances from Denplex's two sites.

Nothing here contacts any person. The directory only stores and sorts.
"""
from __future__ import annotations

import csv
import io
import math
import re
from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Tuple

# ── The two lists and their filters ───────────────────────────────────────────────────────────

KINDS = ("candidate", "buyer")

# Candidate role groups: what job they'd do at Denplex.
CANDIDATE_ROLES: Dict[str, Dict[str, Any]] = {
    "sales": {"label": "Sales", "words": ["sales", "business development", "key account", "account manager",
                                           "area manager", "territory", "bde", "bdm", "pre-sales", "presales",
                                           "application engineer", "techno commercial", "techno-commercial"]},
    "marketing": {"label": "Marketing", "words": ["marketing", "brand", "digital marketing", "product marketing",
                                                   "communications", "content"]},
    "manufacturing": {"label": "Manufacturing", "words": ["production", "manufacturing", "machining", "cnc",
                                                           "vmc", "programmer", "process engineer", "tool room",
                                                           "toolroom", "tool design", "fixture design", "design engineer",
                                                           "quality", "shop floor", "operator", "setter", "planning",
                                                           "maintenance", "npd", "methods engineer"]},
    "management": {"label": "Management", "words": ["general manager", "plant head", "plant manager", "operations head",
                                                     "head of operations", "operations manager", "director",
                                                     "vice president", "vp ", "ceo", "coo", "works manager",
                                                     "factory manager", "unit head", "business head", "agm", "dgm"]},
}

# Buyer role groups: who buys machined parts and fixtures at a customer.
BUYER_ROLES: Dict[str, Dict[str, Any]] = {
    "procurement": {"label": "Procurement", "words": ["procurement"]},
    "purchase": {"label": "Purchase", "words": ["purchase", "purchasing", "buyer", "commodity"]},
    "scm": {"label": "Supply chain", "words": ["supply chain", "scm", "materials manager", "material manager",
                                               "materials management", "logistics"]},
    "sourcing": {"label": "Sourcing", "words": ["sourcing", "strategic sourcing", "category manager"]},
    "vendor_dev": {"label": "Vendor development", "words": ["vendor development", "supplier development",
                                                            "vendor management", "supplier quality", "sqe",
                                                            "localisation", "localization"]},
}

# What they've worked on. Candidates are found by these; for buyers they are optional.
FIELDS: Dict[str, Dict[str, Any]] = {
    "jigs_fixtures": {"label": "Jigs & fixtures", "words": ["jigs and fixtures", "jig and fixture", "jigs & fixtures",
                                                             "jig & fixture", "fixture design", "fixtures",
                                                             "jig design", "workholding", "work holding",
                                                             "hydraulic fixture", "welding fixture", "checking fixture",
                                                             "gauges", "tooling design"]},
    "precision": {"label": "Precision machining", "words": ["precision machining", "precision engineering",
                                                             "precision components", "cnc machining", "vmc",
                                                             "machined components", "machine shop", "turned parts",
                                                             "cnc programming", "tool room", "toolroom"]},
    "five_axis": {"label": "5-axis machining", "words": ["5 axis", "5-axis", "five axis", "five-axis",
                                                          "simultaneous 5", "multi-axis", "multi axis", "4th axis",
                                                          "trunnion"]},
}

# Industries that buy what Denplex makes. Used to keep the buyer search on manufacturing companies.
BUYER_INDUSTRY_WORDS = ["manufacturing", "machinery", "automotive", "motor vehicle", "industrial", "engineering",
                        "aerospace", "defense", "defence", "electrical", "appliances", "medical equipment",
                        "metal", "plastics", "packaging", "rubber", "pumps", "valves", "energy", "railroad",
                        "automation"]

ROLE_SETS = {"candidate": CANDIDATE_ROLES, "buyer": BUYER_ROLES}

STATUSES = ("new", "shortlisted", "contacted", "not_suitable")


def labels(kind: str) -> Dict[str, str]:
    return {k: v["label"] for k, v in ROLE_SETS.get(kind, {}).items()}


# ── Places and distance ───────────────────────────────────────────────────────────────────────

# Denplex's two sites. Distances are straight-line kilometres to the nearer one.
SITES = {
    "santej": {"label": "Santej, Gandhinagar", "lat": 23.1036, "lng": 72.4716},
    "vatva": {"label": "Vatva, Ahmedabad", "lat": 22.9650, "lng": 72.6280},
}

# City name -> (lat, lng, state). Enough for Gujarat's industrial towns and India's main
# manufacturing cities; a city not here is shown without a distance and sorted after the rest.
CITIES: Dict[str, Tuple[float, float, str]] = {
    "Ahmedabad": (23.0225, 72.5714, "Gujarat"), "Gandhinagar": (23.2156, 72.6369, "Gujarat"),
    "Santej": (23.1036, 72.4716, "Gujarat"), "Kalol": (23.2464, 72.4966, "Gujarat"),
    "Sanand": (22.9922, 72.3812, "Gujarat"), "Changodar": (22.9300, 72.4400, "Gujarat"),
    "Kadi": (23.2990, 72.3320, "Gujarat"), "Mehsana": (23.5880, 72.3693, "Gujarat"),
    "Himmatnagar": (23.5980, 72.9660, "Gujarat"), "Nadiad": (22.6916, 72.8634, "Gujarat"),
    "Anand": (22.5645, 72.9289, "Gujarat"), "Vadodara": (22.3072, 73.1812, "Gujarat"),
    "Halol": (22.5026, 73.4718, "Gujarat"), "Bharuch": (21.7051, 72.9959, "Gujarat"),
    "Ankleshwar": (21.6264, 73.0152, "Gujarat"), "Dahej": (21.7120, 72.5880, "Gujarat"),
    "Surat": (21.1702, 72.8311, "Gujarat"), "Navsari": (20.9467, 72.9520, "Gujarat"),
    "Valsad": (20.5992, 72.9342, "Gujarat"), "Vapi": (20.3893, 72.9106, "Gujarat"),
    "Rajkot": (22.3039, 70.8022, "Gujarat"), "Morbi": (22.8173, 70.8377, "Gujarat"),
    "Jamnagar": (22.4707, 70.0577, "Gujarat"), "Bhavnagar": (21.7645, 72.1519, "Gujarat"),
    "Junagadh": (21.5222, 70.4579, "Gujarat"), "Gandhidham": (23.0753, 70.1337, "Gujarat"),
    "Bhuj": (23.2420, 69.6669, "Gujarat"), "Mundra": (22.8390, 69.7210, "Gujarat"),
    "Surendranagar": (22.7277, 71.6480, "Gujarat"), "Palanpur": (24.1724, 72.4346, "Gujarat"),
    "Mumbai": (19.0760, 72.8777, "Maharashtra"), "Thane": (19.2183, 72.9781, "Maharashtra"),
    "Navi Mumbai": (19.0330, 73.0297, "Maharashtra"), "Pune": (18.5204, 73.8567, "Maharashtra"),
    "Nashik": (19.9975, 73.7898, "Maharashtra"), "Aurangabad": (19.8762, 75.3433, "Maharashtra"),
    "Nagpur": (21.1458, 79.0882, "Maharashtra"), "Indore": (22.7196, 75.8577, "Madhya Pradesh"),
    "Pithampur": (22.6100, 75.6800, "Madhya Pradesh"), "Bhopal": (23.2599, 77.4126, "Madhya Pradesh"),
    "Udaipur": (24.5854, 73.7125, "Rajasthan"), "Jaipur": (26.9124, 75.7873, "Rajasthan"),
    "Neemrana": (27.9890, 76.3870, "Rajasthan"), "Delhi": (28.6139, 77.2090, "Delhi"),
    "Gurugram": (28.4595, 77.0266, "Haryana"), "Faridabad": (28.4089, 77.3178, "Haryana"),
    "Manesar": (28.3540, 76.9380, "Haryana"), "Noida": (28.5355, 77.3910, "Uttar Pradesh"),
    "Ludhiana": (30.9010, 75.8573, "Punjab"), "Chandigarh": (30.7333, 76.7794, "Chandigarh"),
    "Bengaluru": (12.9716, 77.5946, "Karnataka"), "Hosur": (12.7409, 77.8253, "Tamil Nadu"),
    "Chennai": (13.0827, 80.2707, "Tamil Nadu"), "Coimbatore": (11.0168, 76.9558, "Tamil Nadu"),
    "Hyderabad": (17.3850, 78.4867, "Telangana"), "Kolkata": (22.5726, 88.3639, "West Bengal"),
    "Jamshedpur": (22.8046, 86.2029, "Jharkhand"),
}

CITY_ALIASES = {
    "baroda": "Vadodara", "greater vadodara": "Vadodara", "amdavad": "Ahmedabad", "ahmadabad": "Ahmedabad",
    "bombay": "Mumbai", "greater mumbai": "Mumbai", "bangalore": "Bengaluru", "gurgaon": "Gurugram",
    "new delhi": "Delhi", "north delhi": "Delhi", "south delhi": "Delhi", "west delhi": "Delhi",
    "east delhi": "Delhi", "madras": "Chennai", "calcutta": "Kolkata", "poona": "Pune",
    "mahesana": "Mehsana", "anklesvar": "Ankleshwar",
    "pimpri": "Pune", "chinchwad": "Pune", "chakan": "Pune",
}

# The radius choices on the page, in km. 0 = anywhere.
RADII = (25, 50, 100, 200, 400)


def km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def find_city(*texts: Optional[str]) -> Optional[str]:
    """The known city named in any of the texts ('Greater Vadodara Area' -> 'Vadodara')."""
    for t in texts:
        s = (t or "").lower()
        if not s:
            continue
        for alias, city in CITY_ALIASES.items():
            if city and alias in s:
                return city
        for city in sorted(CITIES, key=len, reverse=True):
            if re.search(r"\b" + re.escape(city.lower()) + r"\b", s):
                return city
    return None


def distance_km(city: Optional[str], lat: Any = None, lng: Any = None) -> Optional[float]:
    """Straight-line km from the nearer Denplex site, or None when the place isn't known."""
    try:
        if lat not in (None, "") and lng not in (None, ""):
            la, ln = float(lat), float(lng)
        elif city and city in CITIES:
            la, ln = CITIES[city][0], CITIES[city][1]
        else:
            return None
    except (TypeError, ValueError):
        return None
    return round(min(km(la, ln, s["lat"], s["lng"]) for s in SITES.values()), 1)


def cities_within(radius: float) -> List[str]:
    return [c for c, (la, ln, _) in CITIES.items()
            if min(km(la, ln, s["lat"], s["lng"]) for s in SITES.values()) <= radius]


# ── Classifying a profile ─────────────────────────────────────────────────────────────────────

def _has(text: str, words: Iterable[str]) -> bool:
    t = f" {text.lower()} "
    for w in words:
        w = w.lower()
        if w.endswith(" "):
            if f" {w}" in t:
                return True
        elif re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", t):
            return True
    return False


def match_roles(kind: str, title: str) -> List[str]:
    return [k for k, v in ROLE_SETS.get(kind, {}).items() if _has(title or "", v["words"])]


def match_fields(text: str) -> List[str]:
    return [k for k, v in FIELDS.items() if _has(text or "", v["words"])]


# Phrases people use when they say they want a new job. LinkedIn's own "Open to work" badge is not
# in either provider's data, so this is read from what the person wrote.
LOOKING_RE = re.compile(
    r"open\s*to\s*work|#opentowork|open\s+(?:for|to)\s+(?:new\s+)?(?:job|role|opportunit|position)"
    r"|seeking\s+(?:a\s+)?(?:new\s+|challenging\s+|suitable\s+|better\s+)?(?:job|role|opportunit|position|assignment)"
    r"|looking\s+(?:out\s+)?for\s+(?:a\s+)?(?:new\s+|better\s+|suitable\s+)?(?:job|role|opportunit|position|change)"
    r"|actively\s+looking|immediate\s+joiner|available\s+immediately|serving\s+notice",
    re.I,
)


def looking_signal(rec: Dict[str, Any], today: Optional[date] = None) -> Dict[str, str]:
    """{'level': 'says' | 'between' | 'recent' | '', 'why': ...} for a normalised record."""
    text = " ".join(str(rec.get(k) or "") for k in ("headline", "summary", "about_role"))
    m = LOOKING_RE.search(text)
    if m:
        return {"level": "says", "why": f"Wrote \u201c{m.group(0).strip()}\u201d on their profile"}
    if rec.get("is_working") == 0 or (rec.get("is_working") is None and not rec.get("title")):
        return {"level": "between", "why": "No current job on their profile"}
    ended = _parse_month(rec.get("last_role_ended"))
    started = _parse_month(rec.get("current_role_started"))
    today = today or date.today()
    if ended and (today - ended).days <= 120 and not (started and started >= ended):
        return {"level": "recent", "why": f"A role ended {ended.strftime('%b %Y')}"}
    return {"level": "", "why": ""}


_MONTHS = {m.lower(): i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], start=1)}


def _parse_month(s: Any) -> Optional[date]:
    if not s:
        return None
    s = str(s).strip()
    m = re.match(r"(\d{4})-(\d{2})", s)
    if m:
        return date(int(m.group(1)), int(m.group(2)), 1)
    m = re.match(r"([A-Za-z]{3})[a-z]*\s+(\d{4})", s)
    if m and m.group(1).lower() in _MONTHS:
        return date(int(m.group(2)), _MONTHS[m.group(1).lower()], 1)
    m = re.match(r"(\d{4})$", s)
    if m:
        return date(int(m.group(1)), 1, 1)
    return None


def highlights(rec: Dict[str, Any]) -> List[str]:
    """Up to five short lines a recruiter or salesperson reads first."""
    out: List[str] = []
    months = rec.get("experience_months")
    if isinstance(months, (int, float)) and months >= 12:
        out.append(f"{int(months // 12)} years' experience")
    lvl = (rec.get("level") or "").strip()
    if lvl and lvl.lower() not in ("specialist", "entry"):
        out.append(f"{lvl} level")
    for f in rec.get("fields") or []:
        if f in FIELDS:
            out.append(FIELDS[f]["label"])
    past = []
    for e in rec.get("experience") or []:
        c = (e.get("company") or "").strip()
        if c and c.lower() != (rec.get("company") or "").lower() and e.get("to") and c not in past:
            past.append(c)
    if past:
        out.append("Ex-" + ", ".join(past[:2]))
    if rec.get("decision_maker"):
        out.append("Decision maker")
    return out[:5]


def enrich(rec: Dict[str, Any], today: Optional[date] = None) -> Dict[str, Any]:
    """Adds city, distance, roles, fields, looking signal and highlights to a normalised record."""
    r = dict(rec)
    r["city"] = r.get("city") and find_city(r.get("city")) or find_city(r.get("location"), r.get("city")) or (r.get("city") or "")
    if not r.get("state") and r["city"] in CITIES:
        r["state"] = CITIES[r["city"]][2]
    r["distance_km"] = distance_km(r["city"] if r["city"] in CITIES else None, r.get("lat"), r.get("lng"))
    career = " ".join(str(e.get("title") or "") for e in r.get("experience") or [])
    text = " ".join([r.get("headline") or "", r.get("summary") or "", r.get("title") or "",
                     r.get("about_role") or "", career])
    r["fields"] = match_fields(text)
    if r.get("kind") not in KINDS:
        r["kind"] = "buyer" if match_roles("buyer", r.get("title") or r.get("headline") or "") else "candidate"
    r["roles"] = match_roles(r["kind"], f"{r.get('title') or ''} {r.get('headline') or ''}")
    r["looking"] = looking_signal(r, today)
    r["highlights"] = highlights(r)
    return r


# ── Coresignal ────────────────────────────────────────────────────────────────────────────────

CORESIGNAL_BASE = "https://api.coresignal.com/cdapi/v2/employee_multi_source"


def _any_phrase(field: str, words: Iterable[str]) -> List[Dict[str, Any]]:
    return [{"match_phrase": {field: w}} for w in words]


def build_coresignal_query(kind: str, roles: List[str], fields: List[str], area: Dict[str, Any]) -> Dict[str, Any]:
    """Elasticsearch DSL for Coresignal's employee_multi_source search.

    kind: candidate | buyer. roles: keys of that kind's role groups (empty = all of them).
    fields: keys of FIELDS (required for candidates; optional for buyers).
    area: {"city": "Vadodara"} or {"radius_km": 100} or {"state": "Gujarat"} or {} for all India,
    or {"countries": ["Germany", "United States"]} for buyers abroad.
    """
    if kind not in KINDS:
        raise ValueError("kind")
    role_set = ROLE_SETS[kind]
    picked = [k for k in roles if k in role_set] or list(role_set)
    role_words = [w.strip() for k in picked for w in role_set[k]["words"]]
    must: List[Dict[str, Any]] = [
        {"term": {"is_working": 1}} if kind == "buyer" else {"match_all": {}},
        {"bool": {"should": _any_phrase("active_experience_title", role_words) + _any_phrase("headline", role_words),
                  "minimum_should_match": 1}},
    ]
    fkeys = [k for k in fields if k in FIELDS]
    if kind == "candidate" and not fkeys:
        fkeys = list(FIELDS)
    if fkeys:
        fwords = [w for k in fkeys for w in FIELDS[k]["words"]]
        must.append({"bool": {"should": (
            _any_phrase("headline", fwords) + _any_phrase("summary", fwords)
            + [{"nested": {"path": "experience", "query": {"bool": {"should":
                _any_phrase("experience.position_title", fwords) + _any_phrase("experience.description", fwords),
                "minimum_should_match": 1}}}}]
        ), "minimum_should_match": 1}})
    if kind == "buyer":
        must.append({"nested": {"path": "experience", "query": {"bool": {
            "must": [{"term": {"experience.active_experience": 1}}],
            "should": _any_phrase("experience.company_industry", BUYER_INDUSTRY_WORDS),
            "minimum_should_match": 1}}}})
    overseas = country_clause((area or {}).get("countries") or [])
    if overseas:
        must.append(overseas)       # overseas: the countries stand in for city, radius and state
    else:
        must.append({"match_phrase": {"location_country": "India"}})
        place = place_clause(area)
        if place:
            must.append(place)
    return {"query": {"bool": {"must": [m for m in must if "match_all" not in m]}}}


def place_clause(area: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    area = area or {}
    city = find_city(area.get("city")) if area.get("city") else None
    if city:
        names = [city] + [a for a, c in CITY_ALIASES.items() if c == city]
        return {"bool": {"should": _any_phrase("location_city", names) + _any_phrase("location_full", names),
                         "minimum_should_match": 1}}
    radius = area.get("radius_km")
    if radius:
        names = cities_within(float(radius))
        return {"bool": {"should": _any_phrase("location_city", names) + _any_phrase("location_full", names),
                         "minimum_should_match": 1}}
    if area.get("state"):
        return {"match_phrase": {"location_state": str(area["state"])[:40]}}
    return None


# ---------------------------------------------------------------- overseas buyers by country
# Country name as the ERP shows it -> the names a profile may carry for it. Coresignal writes the
# country out in English ("United States"); the short forms cover a CSV or a typed location.
COUNTRIES: Dict[str, List[str]] = {
    "United States": ["United States", "USA", "United States of America"],
    "Germany": ["Germany", "Deutschland"],
    "United Arab Emirates": ["United Arab Emirates", "UAE"],
    "Netherlands": ["Netherlands", "The Netherlands"],
    "Israel": ["Israel"],
    "China": ["China"],
    "Russia": ["Russia", "Russian Federation"],
    "France": ["France"],
    "United Kingdom": ["United Kingdom", "UK", "England", "Scotland", "Wales"],
    "Mexico": ["Mexico"],
    "Japan": ["Japan"],
    "Italy": ["Italy"],
    "South Africa": ["South Africa"],
    "Singapore": ["Singapore"],
    "Nigeria": ["Nigeria"],
    "Turkey": ["Turkey", "Türkiye", "Turkiye"],
    "South Korea": ["South Korea", "Korea", "Republic of Korea"],
    "Saudi Arabia": ["Saudi Arabia"],
    "Australia": ["Australia"],
    "Belgium": ["Belgium"],
    "Canada": ["Canada"],
    "Spain": ["Spain"],
    "Poland": ["Poland"],
    "Czech Republic": ["Czech Republic", "Czechia"],
    "Sweden": ["Sweden"],
    "Thailand": ["Thailand"],
    "Vietnam": ["Vietnam", "Viet Nam"],
    "Malaysia": ["Malaysia"],
    "Indonesia": ["Indonesia"],
    "Brazil": ["Brazil"],
}

# India's exports by country, US$ million, April 2025 to March 2026 (revised), from the
# Ministry of Commerce's TradeStat (DGCI&S data), Commodity-wise all Countries, read 23 Dec 2026.
# Only each code's top 10 countries were read, so None means "not in that code's top 10", and a
# country's total counts only the codes where it was in the top 10.
EXPORT_SOURCE = {
    "name": "TradeStat, Ministry of Commerce (DGCI&S data)",
    "period": "April 2025 to March 2026, revised",
    "read_on": "2026-12-23",
    "unit": "US$ million",
    "codes": {
        "8466": "Parts and accessories for machine tools (jigs, fixtures, work and tool holders)",
        "8480": "Mould boxes, mould bases and moulds for metal",
        "8487": "Machinery parts not specified elsewhere",
    },
    "totals": {"8466": 259.06, "8480": 240.32, "8487": 213.52},
}
EXPORTS: Dict[str, Dict[str, Optional[float]]] = {
    "United States": {"8466": 56.80, "8480": 29.36, "8487": 100.06},
    "Germany": {"8466": 39.51, "8480": 9.25, "8487": 13.62},
    "United Arab Emirates": {"8466": 5.97, "8480": 17.83, "8487": 9.20},
    "Netherlands": {"8466": 28.20, "8480": None, "8487": 4.43},
    "Israel": {"8466": 4.82, "8480": None, "8487": 14.11},
    "China": {"8466": 10.35, "8480": 7.86, "8487": None},
    "Russia": {"8466": 16.47, "8480": None, "8487": None},
    "France": {"8466": 5.01, "8480": 7.85, "8487": 3.01},
    "United Kingdom": {"8466": 6.08, "8480": None, "8487": 8.45},
    "Mexico": {"8466": 4.34, "8480": 9.89, "8487": None},
    "Japan": {"8466": 4.02, "8480": 9.57, "8487": None},
    "South Africa": {"8466": None, "8480": 11.10, "8487": None},
    "Nigeria": {"8466": None, "8480": 9.14, "8487": None},
    "Singapore": {"8466": 5.25, "8480": None, "8487": 3.09},
    "Italy": {"8466": 7.79, "8480": None, "8487": None},
    "Turkey": {"8466": None, "8480": 6.48, "8487": None},
    "South Korea": {"8466": 6.01, "8480": None, "8487": None},
    "Saudi Arabia": {"8466": None, "8480": None, "8487": 5.37},
    "Australia": {"8466": None, "8480": None, "8487": 5.06},
    "Belgium": {"8466": 4.07, "8480": None, "8487": None},
    "Canada": {"8466": 3.95, "8480": None, "8487": None},
}
TARGET_PICKS = 8   # how many of the ranked countries the Find dialog ticks to start with


def find_country(name: Any) -> Optional[str]:
    s = str(name or "").strip().lower()
    if not s:
        return None
    for country, names in COUNTRIES.items():
        if s == country.lower() or s in (n.lower() for n in names):
            return country
    return None


def is_overseas(country: Any) -> bool:
    s = str(country or "").strip()
    return bool(s) and s.lower() not in ("india", "in", "bharat")


def target_countries() -> List[Dict[str, Any]]:
    """Countries ranked by India's exports of machine-tool parts, moulds and machined parts."""
    out = []
    for country, vals in EXPORTS.items():
        known = [v for v in vals.values() if v is not None]
        out.append({"country": country, "values": vals, "total": round(sum(known), 2)})
    out.sort(key=lambda r: -r["total"])
    for i, r in enumerate(out):
        r["rank"] = i + 1
        r["picked"] = i < TARGET_PICKS
    return out


def country_clause(countries: List[str]) -> Optional[Dict[str, Any]]:
    names = [n for c in countries for n in COUNTRIES.get(find_country(c) or "", [])]
    if not names:
        return None
    return {"bool": {"should": _any_phrase("location_country", names), "minimum_should_match": 1}}


def _month_text(s: Any) -> str:
    d = _parse_month(s)
    return d.strftime("%Y-%m") if d else ""


def from_coresignal(raw: Dict[str, Any], kind: str) -> Dict[str, Any]:
    """A Coresignal multi-source employee record -> the directory's fields (business data only)."""
    exp = []
    current = None
    for e in raw.get("experience") or []:
        row = {"title": (e.get("position_title") or "").strip()[:160],
               "company": (e.get("company_name") or "").strip()[:160],
               "industry": (e.get("company_industry") or "")[:80],
               "from": _month_text(e.get("date_from")), "to": _month_text(e.get("date_to"))}
        exp.append(row)
        if e.get("active_experience") == 1 and current is None:
            current = {**row, "description": (e.get("description") or "")[:600]}
    exp.sort(key=lambda r: (r["to"] == "", r["to"] or r["from"], r["from"]), reverse=True)
    if current is None:
        cur = next((r for r in exp if not r["to"]), None)
        current = dict(cur) if cur else {}
    closed = raw.get("experience_recently_closed") or []
    started = raw.get("experience_recently_started") or []
    company = raw.get("company_name") or current.get("company") or ""
    rec = {
        "kind": kind,
        "full_name": (raw.get("full_name") or "").strip()[:120],
        "headline": (raw.get("headline") or "")[:300],
        "summary": (raw.get("summary") or "")[:1200],
        "title": (raw.get("active_experience_title") or current.get("title") or "")[:160],
        "company": str(company)[:160],
        "industry": current.get("industry") or "",
        "about_role": current.get("description") or "",
        "level": raw.get("active_experience_management_level") or "",
        "department": raw.get("active_experience_department") or "",
        "decision_maker": raw.get("is_decision_maker") == 1,
        "is_working": raw.get("is_working"),
        "experience_months": raw.get("total_experience_duration_months"),
        "experience": exp[:8],
        "location": raw.get("location_full") or "",
        "city": raw.get("location_city") or "",
        "state": raw.get("location_state") or "",
        "country": raw.get("location_country") or "",
        "lat": raw.get("location_latitude"),
        "lng": raw.get("location_longitude"),
        "linkedin_url": clean_linkedin(raw.get("linkedin_url") or raw.get("professional_network_url")),
        "last_role_ended": _month_text((closed[0] or {}).get("date_to")) if closed else "",
        "current_role_started": _month_text((started[0] or {}).get("date_from")) if started else current.get("from", ""),
        "source": "coresignal",
        "source_ids": {"coresignal": raw.get("id")},
    }
    return rec


def search_ids(payload: Any) -> List[int]:
    """Coresignal's search answers with a list of ids; tolerate a wrapped list too."""
    if isinstance(payload, dict):
        payload = payload.get("ids") or payload.get("data") or payload.get("results") or []
    out = []
    for x in payload or []:
        if isinstance(x, dict):
            x = x.get("id")
        try:
            out.append(int(x))
        except (TypeError, ValueError):
            continue
    return out


# ── Apollo ────────────────────────────────────────────────────────────────────────────────────

APOLLO_MATCH_URL = "https://api.apollo.io/api/v1/people/match"
APOLLO_RESULT_URL = "https://api.apollo.io/api/v1/webhook_result/{request_id}"
# Apollo's published rates: 1 credit when it returns an email (or other profile data),
# 8 more when it returns a mobile number, nothing when it finds nothing.
APOLLO_EMAIL_CREDITS = 1
APOLLO_PHONE_CREDITS = 8


def apollo_params(rec: Dict[str, Any], phone: bool) -> Dict[str, Any]:
    p: Dict[str, Any] = {"reveal_personal_emails": "false"}
    if rec.get("linkedin_url"):
        p["linkedin_url"] = rec["linkedin_url"]
    if rec.get("full_name"):
        p["name"] = rec["full_name"]
    if rec.get("company"):
        p["organization_name"] = rec["company"]
    if phone:
        p["reveal_phone_number"] = "true"
        p["poll_only"] = "true"
    return p


def from_apollo_match(body: Dict[str, Any]) -> Dict[str, Any]:
    """What the enrichment answer gives us: email, any phone it already holds, and a poll id."""
    person = (body or {}).get("person") or {}
    out: Dict[str, Any] = {"found": bool(person), "apollo_id": person.get("id") or ""}
    em = (person.get("email") or "").strip()
    if em and "email_not_unlocked" not in em and "@" in em:
        out["email"] = em.lower()
        out["email_status"] = person.get("email_status") or ""
    phones = phones_from((person.get("contact") or {}).get("phone_numbers") or person.get("phone_numbers") or [])
    if phones:
        out["phone"] = phones[0]
    pe = (body or {}).get("phone_enrichment") or {}
    if pe.get("status") == "pending" and body.get("request_id_str"):
        out["phone_request_id"] = str(body["request_id_str"])
    if not out.get("linkedin_url") and person.get("linkedin_url"):
        out["linkedin_url"] = clean_linkedin(person.get("linkedin_url"))
    return out


def phones_from(rows: List[Dict[str, Any]]) -> List[str]:
    out = []
    for p in rows or []:
        n = (p.get("sanitized_number") or p.get("raw_number") or "").strip()
        if n and n not in out:
            out.append(n)
    return out


def phone_from_poll(body: Dict[str, Any]) -> Tuple[str, str]:
    """(state, phone). state: done | pending | none | failed."""
    st = (body or {}).get("webhook_status")
    if st == "in_progress":
        return "pending", ""
    if st == "failed":
        return "failed", ""
    res = (body or {}).get("webhook_result") or {}
    for person in res.get("people") or []:
        ph = phones_from(person.get("phone_numbers") or [])
        if ph:
            return "done", ph[0]
    return "none", ""


# ── Files ─────────────────────────────────────────────────────────────────────────────────────

_HEADERS = {
    "full_name": ["name", "full name", "full_name"],
    "first_name": ["first name", "first_name"],
    "last_name": ["last name", "last_name"],
    "title": ["title", "job title", "current title", "position", "designation", "active_experience_title"],
    "company": ["company", "company name", "company name for emails", "organization", "current company", "company_name"],
    "headline": ["headline"],
    "email": ["email", "work email", "email address"],
    "phone": ["mobile phone", "mobile", "phone", "work direct phone", "corporate phone", "phone number"],
    "linkedin_url": ["person linkedin url", "linkedin url", "linkedin", "linkedin_url", "profile url"],
    "city": ["city", "location_city"],
    "state": ["state", "location_state"],
    "country": ["country", "location_country"],
    "location": ["location", "location_full"],
    "industry": ["industry"],
    "list": ["list", "kind", "type", "directory"],
}


def parse_csv(data: bytes, kind: str) -> List[Dict[str, Any]]:
    """Rows from an Apollo or Coresignal CSV export (or any sheet with the usual headings)."""
    text = data.decode("utf-8-sig", "replace")
    reader = csv.DictReader(io.StringIO(text))
    heads = {h.strip().lower(): h for h in (reader.fieldnames or []) if h}
    col = {k: next((heads[a] for a in alts if a in heads), None) for k, alts in _HEADERS.items()}
    out = []
    for row in reader:
        g = lambda k: (row.get(col[k]) or "").strip() if col.get(k) else ""  # noqa: E731
        name = g("full_name") or " ".join(x for x in (g("first_name"), g("last_name")) if x)
        if not name:
            continue
        own = g("list").lower()
        own = "candidate" if own.startswith("cand") else "buyer" if own.startswith("buy") else ""
        rec = {"kind": own or (kind if kind in KINDS else ""), "full_name": name[:120], "title": g("title")[:160],
               "company": g("company")[:160], "headline": g("headline")[:300], "industry": g("industry")[:80],
               "city": g("city")[:60], "state": g("state")[:60], "country": g("country")[:60],
               "location": g("location")[:120], "linkedin_url": clean_linkedin(g("linkedin_url")),
               "experience": [], "source": "file", "source_ids": {}}
        em = g("email").lower()
        if re.match(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", em):
            rec["email"] = em
            rec["email_source"] = "file"
        ph = re.sub(r"[^\d+]", "", g("phone"))
        if len(re.sub(r"\D", "", ph)) >= 10:
            rec["phone"] = ph
            rec["phone_source"] = "file"
        out.append(rec)
    return out


# ── Small helpers ─────────────────────────────────────────────────────────────────────────────

def clean_linkedin(url: Any) -> str:
    u = (str(url or "")).strip()
    m = re.search(r"linkedin\.com/in/([A-Za-z0-9\-_%]+)", u)
    return f"https://www.linkedin.com/in/{m.group(1)}" if m else ""


def dedupe_key(rec: Dict[str, Any]) -> str:
    """One row per person: LinkedIn handle first, else provider id, else name + company."""
    li = clean_linkedin(rec.get("linkedin_url"))
    if li:
        return "li:" + li.rsplit("/", 1)[-1].lower()
    cs = (rec.get("source_ids") or {}).get("coresignal")
    if cs:
        return f"cs:{cs}"
    base = re.sub(r"\W+", " ", f"{rec.get('full_name', '')}|{rec.get('company', '')}".lower()).strip()
    return "nc:" + base


def clean_key(s: Any) -> str:
    """A pasted API key without the wrapping people copy by accident: quotes, a header name, Bearer."""
    k = str(s or "").strip()
    for _ in range(3):
        k = k.strip().strip('"\'`\u201c\u201d\u2018\u2019').strip()
        low = k.lower()
        for pre in ("apikey:", "api key:", "x-api-key:", "authorization:", "bearer "):
            if low.startswith(pre):
                k = k[len(pre):]
                break
    return k.strip()


def mask_secret(s: str) -> str:
    s = (s or "").strip()
    return ("•" * 4 + s[-4:]) if len(s) > 4 else ""
