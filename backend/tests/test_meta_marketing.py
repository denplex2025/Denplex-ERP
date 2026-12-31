"""Tests for meta_marketing.py: webhook parsing, WhatsApp counts, lead mapping and the Graph
snapshot. No Mongo and no network: the Graph API is a fake client that answers from a dict.

Payload shapes follow Meta's documented webhook examples for WhatsApp Cloud API ("messages",
"statuses", "smb_message_echoes"), Page "feed"/"leadgen" and Instagram "comments"."""

import asyncio
from datetime import datetime, timezone

import meta_marketing as mm

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
TS = str(int(datetime(2026, 12, 17, 9, 30, tzinfo=timezone.utc).timestamp()))


def wa_body(field, value):
    return {"object": "whatsapp_business_account",
            "entry": [{"id": "WABA", "changes": [{"field": field, "value": value}]}]}


def test_whatsapp_message_received_keeps_no_text_and_masks_number():
    body = wa_body("messages", {
        "contacts": [{"wa_id": "919812345678", "profile": {"name": "Ramesh"}}],
        "messages": [{"from": "919812345678", "id": "wamid.A", "timestamp": TS, "type": "text",
                      "text": {"body": "Need 200 pcs of flange, price?"}}],
    })
    [ev] = mm.normalize_webhook(body)
    assert ev["channel"] == "whatsapp" and ev["kind"] == "wa_in" and ev["who"] == "Ramesh"
    assert ev["extra"]["phone_tail"] == "…5678"
    assert "flange" not in str(ev)  # message text is never stored for marketing
    assert ev["at"].startswith("2026-12-17T09:30")


def test_whatsapp_status_receipts_each_kept_once():
    body = wa_body("messages", {"statuses": [
        {"id": "wamid.B", "status": "sent", "timestamp": TS},
        {"id": "wamid.B", "status": "delivered", "timestamp": TS},
        {"id": "wamid.B", "status": "read", "timestamp": TS},
    ]})
    evs = mm.normalize_webhook(body)
    assert [e["ref"] for e in evs] == ["wamid.B:sent", "wamid.B:delivered", "wamid.B:read"]


def test_business_app_echo_counts_as_sent():
    body = wa_body("smb_message_echoes", {"message_echoes": [
        {"from": "917041065333", "to": "919812345678", "id": "wamid.C", "timestamp": TS, "type": "text",
         "text": {"body": "PO: 50 pcs"}}]})
    [ev] = mm.normalize_webhook(body)
    assert ev["kind"] == "wa_out" and ev["extra"]["phone_tail"] == "…5678"


def test_page_comment_lead_and_own_reply():
    body = {"object": "page", "entry": [{"id": "PAGE1", "time": 1, "changes": [
        {"field": "feed", "value": {"item": "comment", "verb": "add", "comment_id": "c1", "post_id": "p1",
                                    "from": {"id": "u9", "name": "Mehul Shah"}, "message": "Do you make fixtures?",
                                    "created_time": TS}},
        {"field": "feed", "value": {"item": "comment", "verb": "add", "comment_id": "c2", "post_id": "p1",
                                    "from": {"id": "PAGE1", "name": "Denplex"}, "message": "Yes!", "created_time": TS}},
        {"field": "feed", "value": {"item": "comment", "verb": "remove", "comment_id": "c3"}},
        {"field": "leadgen", "value": {"leadgen_id": "L1", "page_id": "PAGE1", "form_id": "F1", "ad_id": "A1",
                                       "created_time": int(TS)}},
    ]}]}
    evs = mm.normalize_webhook(body)
    assert [(e["kind"], e["ref"]) for e in evs] == [("comment", "c1"), ("lead", "L1")]
    assert evs[0]["who"] == "Mehul Shah" and evs[0]["detail"] == "Do you make fixtures?"
    assert evs[1]["extra"]["leadgen_id"] == "L1"


def test_instagram_comment_and_unknown_payloads():
    body = {"object": "instagram", "entry": [{"id": "IG1", "time": int(TS), "changes": [
        {"field": "comments", "value": {"id": "ic1", "text": "Lead time?", "from": {"username": "buyer"},
                                        "media": {"id": "m1"}}}]}]}
    [ev] = mm.normalize_webhook(body)
    assert ev["channel"] == "instagram" and ev["who"] == "buyer" and ev["ref"] == "ic1"
    assert mm.normalize_webhook(None) == [] and mm.normalize_webhook({"object": "x", "entry": [1, {"changes": [2]}]}) == []


def test_whatsapp_summary_counts_and_skips_suppliers():
    evs = []
    for ref, frm in (("a", "919800000001"), ("b", "919800000001"), ("c", "919800000002")):
        evs += mm.normalize_webhook(wa_body("messages", {"messages": [
            {"from": frm, "id": ref, "timestamp": TS, "type": "text"}]}))
    evs += mm.normalize_webhook(wa_body("messages", {"statuses": [
        {"id": "x", "status": "delivered", "timestamp": TS}, {"id": "y", "status": "read", "timestamp": TS},
        {"id": "z", "status": "sent", "timestamp": TS}]}))
    s = mm.whatsapp_summary(evs, 7, NOW, supplier_keys={"9800000002"})
    assert s["received"] == 3 and s["chats"] == 2 and s["enquiry_chats"] == 1
    assert s["delivered_rate"] == round(100 * 2 / 3, 1) and s["read_rate"] == round(100 / 3, 1)
    assert s["series"][-1] == {"date": "2026-12-17", "received": 3, "sent": 0}


def test_lead_fields_mapping():
    lead = {"field_data": [
        {"name": "full_name", "values": ["Asha Patel"]}, {"name": "phone_number", "values": ["+919811111111"]},
        {"name": "email", "values": ["asha@example.com"]}, {"name": "company_name", "values": ["Patel Pumps"]},
        {"name": "what_do_you_need?", "values": ["CNC job work"]}], "ad_name": "Fixtures Dec"}
    f = mm.lead_fields(lead)
    assert (f["name"], f["phone"], f["email"], f["company"]) == ("Asha Patel", "+919811111111", "asha@example.com", "Patel Pumps")
    assert "CNC job work" in f["requirement"] and "Fixtures Dec" in f["notes"]


class _Resp:
    def __init__(self, data, code=200):
        self._d, self.status_code = data, code

    def json(self):
        return self._d


class FakeGraph:
    """Answers GETs by path; a metric listed in `refuse` comes back as a Graph error."""

    def __init__(self, refuse=()):
        self.refuse = set(refuse)

    async def get(self, url, params=None):
        path = url.split("/v", 1)[1].split("/", 1)[1]
        metric = (params or {}).get("metric")
        if metric in self.refuse:
            return _Resp({"error": {"message": f"(#100) The value must be a valid insights metric: {metric}"}}, 400)
        day = [{"value": 10, "end_time": "2026-12-17T08:00:00+0000"}]
        table = {
            "me/accounts": {"data": [{"id": "PAGE1", "name": "Denplex", "access_token": "PT",
                                      "instagram_business_account": {"id": "IG1"}}]},
            "PAGE1": {"name": "Denplex", "followers_count": 1200},
            "PAGE1/insights": {"data": [{"name": metric, "values": day}]},
            "PAGE1/posts": {"data": [{"id": "p", "message": "hi", "reactions": {"summary": {"total_count": 3}}}]},
            "IG1": {"username": "denplex", "followers_count": 900, "media_count": 40},
            "IG1/insights": {"data": [{"name": metric, "total_value": {"value": 77}, "values": day}]},
            "IG1/media": {"data": []},
        }
        return _Resp(table[path])

    async def post(self, url, data=None):
        return _Resp({"success": True})


def test_snapshot_survives_a_retired_metric(monkeypatch):
    monkeypatch.setenv("META_ACCESS_TOKEN", "T")
    monkeypatch.delenv("META_FB_PAGE_ID", raising=False)
    snap = asyncio.run(mm.fetch_snapshot(7, client=FakeGraph(refuse={"page_total_media_view_unique", "views"}), now=NOW))
    fb, ig = snap["facebook"], snap["instagram"]
    assert fb["connected"] and fb["followers"] == 1200
    assert fb["metrics_used"]["reach"] == "page_impressions_unique"  # fell back to the next metric
    assert any(u["metric"] == "page_total_media_view_unique" for u in fb["unavailable"])
    assert fb["series"][-1] == {"date": "2026-12-16", "reach": 10, "engagement": 10} and fb["posts"][0]["likes"] == 3
    assert ig["followers"] == 900 and ig["totals"]["reach"] == 77 and "views" not in ig["totals"]


def test_sample_dashboard_is_labelled():
    d = mm.sample_dashboard(28, NOW)
    assert d["sample"] is True and len(d["facebook"]["series"]) == 28


def test_oauth_dialog_url_scopes_or_config():
    u = mm.oauth_dialog_url("123", "https://erp.example/api/marketing/meta/oauth/callback", "st8")
    assert u.startswith("https://www.facebook.com/v")
    assert "client_id=123" in u and "state=st8" in u and "scope=pages_show_list" in u
    u2 = mm.oauth_dialog_url("123", "https://erp.example/cb", "st8", config_id="999")
    assert "config_id=999" in u2 and "scope=" not in u2


def test_resolve_ids_uses_stored_page_token():
    class G:
        def __init__(self):
            self.calls = []

        async def get(self, url, params=None):
            self.calls.append((url, dict(params or {})))
            class R:
                status_code = 200
                def json(self_inner):
                    return {"name": "Denplex", "instagram_business_account": {"id": "17841"}}
            return R()

    g = G()
    env = {"token": "", "page_token": "PT", "page_id": "55", "ig_user_id": "", "version": "v23.0"}
    ids = asyncio.run(mm.resolve_ids(g, env))
    assert ids == {"page_id": "55", "page_token": "PT", "page_name": "Denplex", "ig_user_id": "17841"}
    assert g.calls[0][1]["access_token"] == "PT" and "me/accounts" not in g.calls[0][0]


def test_missing_permissions_lists_what_meta_left_out():
    rows = [{"permission": p, "status": "granted"} for p in
            ("pages_show_list", "pages_read_engagement", "leads_retrieval", "business_management", "public_profile")]
    rows.append({"permission": "read_insights", "status": "declined"})
    missing = mm.missing_permissions(rows)
    names = [m["permission"] for m in missing]
    assert names == ["read_insights", "pages_manage_metadata", "instagram_basic",
                     "instagram_manage_insights", "instagram_manage_comments",
                     "pages_manage_posts", "instagram_content_publish",
                     "pages_read_user_content", "pages_manage_engagement"]
    assert missing[0]["use_case"] == "Manage everything on your Page"
    assert "Facebook Login" in missing[2]["use_case"]
    assert mm.missing_permissions([{"permission": p, "status": "granted"} for p in mm.OAUTH_SCOPES]) == []
