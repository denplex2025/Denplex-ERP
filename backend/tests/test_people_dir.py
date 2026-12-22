"""People directory: lists, Coresignal query, normalising, the looking signal and distances.
Run: cd backend && python -m pytest tests/test_people_dir.py"""
import json
import os
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import people_dir as P  # noqa: E402

# Shape of a Coresignal multi-source employee record (fields trimmed, made-up person).
CS = {
    "id": 111, "full_name": "Ravi Patel", "linkedin_url": "https://in.linkedin.com/in/ravi-patel-123?trk=x",
    "headline": "Senior Production Engineer | Fixture design | VMC",
    "summary": "11 years in machining. Seeking challenging opportunities in production management.",
    "active_experience_title": "Senior Production Engineer", "active_experience_management_level": "Senior",
    "active_experience_department": "Engineering and Technical", "is_working": 1, "is_decision_maker": 0,
    "total_experience_duration_months": 172, "location_full": "Greater Vadodara Area", "location_city": "Vadodara",
    "location_state": None, "location_country": "India",
    "experience": [
        {"position_title": "Senior Production Engineer", "company_name": "Acme Cooling", "date_from": "January 2020",
         "date_to": None, "active_experience": 1, "company_industry": "Machinery", "description": "Tooling and fixture design"},
        {"position_title": "Production Engineer", "company_name": "Thermo Ltd", "date_from": "February 2019",
         "date_to": "January 2020", "active_experience": 0, "company_industry": "Industrial Machinery Manufacturing"},
    ],
}


def test_from_coresignal_and_enrich():
    r = P.enrich(P.from_coresignal(CS, "candidate"), today=date(2026, 12, 22))
    assert r["full_name"] == "Ravi Patel"
    assert r["linkedin_url"] == "https://www.linkedin.com/in/ravi-patel-123"
    assert r["title"] == "Senior Production Engineer" and r["company"] == "Acme Cooling"
    assert r["city"] == "Vadodara" and r["state"] == "Gujarat"
    assert 90 < r["distance_km"] < 110            # Vatva to Vadodara, straight line
    assert "jigs_fixtures" in r["fields"] and "precision" in r["fields"]
    assert r["roles"] == ["manufacturing"]
    assert r["looking"]["level"] == "says"
    assert "14 years' experience" in r["highlights"] and "Ex-Thermo Ltd" in r["highlights"]
    assert r["experience"][0]["company"] == "Acme Cooling"   # current role first
    assert "email" not in r and "phone" not in r


def test_looking_levels():
    base = {"headline": "Purchase Manager", "title": "Purchase Manager", "is_working": 1}
    assert P.looking_signal(base)["level"] == ""
    assert P.looking_signal({**base, "is_working": 0})["level"] == "between"
    assert P.looking_signal({**base, "last_role_ended": "2026-11"}, date(2026, 12, 22))["level"] == "recent"
    assert P.looking_signal({**base, "last_role_ended": "2026-11", "current_role_started": "2026-11"},
                            date(2026, 12, 22))["level"] == ""
    assert P.looking_signal({**base, "headline": "CNC programmer #OpenToWork"})["level"] == "says"


def test_buyer_roles():
    assert P.match_roles("buyer", "Deputy General Manager Purchase") == ["purchase"]
    assert set(P.match_roles("buyer", "Manager - Vendor Development & Sourcing")) == {"sourcing", "vendor_dev"}
    assert P.match_roles("buyer", "Assistant Manager Supply Chain Management") == ["scm"]
    assert P.match_roles("candidate", "Area Sales Manager") == ["sales"]


def test_cities_and_distance():
    assert P.find_city("Greater Vadodara Area") == "Vadodara"
    assert P.find_city("Baroda, Gujarat") == "Vadodara"
    assert P.find_city("Bangalore Urban") == "Bengaluru"
    assert P.find_city("Ahmedabad, Gujarat, India") == "Ahmedabad"
    assert P.find_city("Somewhere") is None
    assert P.distance_km("Ahmedabad") < 15
    assert P.distance_km(None) is None
    near = P.cities_within(25)
    assert "Ahmedabad" in near and "Gandhinagar" in near and "Vadodara" not in near
    assert "Vadodara" in P.cities_within(120)


def test_coresignal_query():
    q = P.build_coresignal_query("buyer", ["purchase", "vendor_dev"], [], {"city": "Vadodara"})
    s = json.dumps(q)
    assert '"is_working": 1' in s and "purchase" in s and "vendor development" in s
    assert "Vadodara" in s and "baroda" in s
    assert "experience.company_industry" in s
    c = P.build_coresignal_query("candidate", [], ["five_axis"], {"radius_km": 50})
    s = json.dumps(c)
    assert "5-axis" in s and "Gandhinagar" in s and "Vadodara" not in s
    assert "is_working" not in s       # candidates may be between jobs
    assert P.place_clause({}) is None


def test_search_ids():
    assert P.search_ids([1, "2", None]) == [1, 2]
    assert P.search_ids({"ids": [{"id": 5}]}) == [5]


def test_apollo_parsing():
    p = P.apollo_params({"linkedin_url": "https://www.linkedin.com/in/x", "full_name": "A B", "company": "C"}, True)
    assert p["reveal_phone_number"] == "true" and p["poll_only"] == "true" and "webhook_url" not in p
    got = P.from_apollo_match({"person": {"id": "ap1", "email": "a.b@c.com", "email_status": "verified"},
                               "phone_enrichment": {"status": "pending"}, "request_id_str": "123"})
    assert got["email"] == "a.b@c.com" and got["phone_request_id"] == "123"
    assert "email" not in P.from_apollo_match({"person": {"email": "email_not_unlocked@domain.com"}})
    assert P.phone_from_poll({"webhook_status": "in_progress"}) == ("pending", "")
    done = {"webhook_status": "skipped", "webhook_result": {"people": [{"phone_numbers": [{"sanitized_number": "+919800000000"}]}]}}
    assert P.phone_from_poll(done) == ("done", "+919800000000")
    assert P.phone_from_poll({"webhook_status": "skipped", "webhook_result": {"people": [{}]}}) == ("none", "")


def test_csv_import():
    data = ("First Name,Last Name,Title,Company,Email,Mobile Phone,Person Linkedin Url,City,State\n"
            "Asha,Shah,Purchase Manager,Acme Valves,asha@acme.in,+91 98250 00000,http://linkedin.com/in/asha-s,Ahmedabad,Gujarat\n"
            ",,,,,,,,\n").encode()
    rows = P.parse_csv(data, "buyer")
    assert len(rows) == 1
    r = P.enrich(rows[0])
    assert r["full_name"] == "Asha Shah" and r["email"] == "asha@acme.in" and r["phone"] == "+919825000000"
    assert r["roles"] == ["purchase"] and r["city"] == "Ahmedabad"
    assert P.dedupe_key(r) == "li:asha-s"


def test_csv_list_column_wins():
    data = b"Name,Title,List\nRavi,VMC Programmer,candidate\nAsha,Purchase Manager,\n"
    a, b = [P.enrich(r) for r in P.parse_csv(data, "buyer")]
    assert a["kind"] == "candidate" and a["roles"] == ["manufacturing"]
    assert b["kind"] == "buyer"


def test_clean_key_drops_pasted_wrapping():
    assert P.clean_key('  "abcDEF123456789"  ') == "abcDEF123456789"
    assert P.clean_key("apikey: abcDEF123456789") == "abcDEF123456789"
    assert P.clean_key("Bearer eyJhbGciOi.x.y") == "eyJhbGciOi.x.y"
    assert P.clean_key("\u201cabcDEF123456789\u201d") == "abcDEF123456789"
    assert P.clean_key("abcDEF123456789") == "abcDEF123456789"
def test_overseas_query_swaps_india_for_countries():
    q = P.build_coresignal_query("buyer", ["purchase"], [], {"countries": ["Germany", "usa"], "city": "Vadodara"})
    text = json.dumps(q)
    assert '"India"' not in text
    assert "Germany" in text and "United States" in text
    assert "Vadodara" not in text          # countries stand in for the city
    home = json.dumps(P.build_coresignal_query("buyer", [], [], {"city": "Vadodara"}))
    assert '"India"' in home and "Vadodara" in home


def test_target_countries_ranked_from_trade_figures():
    t = P.target_countries()
    assert t[0]["country"] == "United States" and t[0]["total"] == 186.22
    assert t[1]["country"] == "Germany"
    assert [r["rank"] for r in t] == list(range(1, len(t) + 1))
    assert sum(r["picked"] for r in t) == P.TARGET_PICKS
    assert all(c in P.COUNTRIES for c in P.EXPORTS)


def test_country_names():
    assert P.find_country("UAE") == "United Arab Emirates"
    assert P.find_country("the netherlands") == "Netherlands"
    assert P.find_country("Narnia") is None
    assert P.is_overseas("Germany") and not P.is_overseas("India") and not P.is_overseas("")
