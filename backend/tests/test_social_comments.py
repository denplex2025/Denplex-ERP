"""Tests for social_comments.py: reading Facebook and Instagram comments, replies, the prompt.
No network: HTTP goes to an httpx MockTransport."""

import asyncio
import json
from urllib.parse import parse_qs

import httpx
import pytest

import social_comments as sc

PAGE = "1490"
IG = "1784"


def _client(calls):
    def handler(req: httpx.Request):
        calls.append(req)
        path = req.url.path.split("/", 2)[-1]       # drop the version segment
        if req.method == "GET" and path == f"{PAGE}/published_posts":
            return httpx.Response(200, json={"data": [{
                "id": f"{PAGE}_1", "message": "Assembly fixture explainer", "permalink_url": "https://fb.example/p1",
                "comments": {"data": [
                    {"id": "11_1", "message": "Fixture banana hai", "from": {"id": "77", "name": "Ravi"},
                     "created_time": "2026-12-30T10:00:00+0000",
                     "comments": {"data": []}},
                    {"id": "11_2", "message": "Nice work", "from": {"id": "78", "name": "Asha"},
                     "created_time": "2026-12-29T10:00:00+0000",
                     "comments": {"data": [{"id": "11_3", "message": "Thank you!", "from": {"id": PAGE, "name": "Denplex"},
                                            "created_time": "2026-12-29T11:00:00+0000"}]}},
                    {"id": "11_4", "message": "Our own note", "from": {"id": PAGE, "name": "Denplex"},
                     "created_time": "2026-12-30T12:00:00+0000"},
                ]}}]})
        if req.method == "GET" and path == IG:
            return httpx.Response(200, json={"username": "denplex.co", "id": IG})
        if req.method == "GET" and path == f"{IG}/media":
            return httpx.Response(200, json={"data": [{
                "id": "m1", "caption": "Poka yoke reel", "permalink": "https://ig.example/m1",
                "comments": {"data": [
                    {"id": "c1", "text": "🔥🔥", "username": "buyer1", "timestamp": "2026-12-28T09:00:00+0000",
                     "replies": {"data": [{"id": "r1", "text": "🙏", "username": "Denplex.co", "timestamp": "2026-12-28T09:01:00+0000"}]}},
                    {"id": "c2", "text": "Price?", "username": "buyer2", "timestamp": "2026-12-30T08:00:00+0000"},
                    {"id": "c3", "text": "us", "username": "denplex.co", "timestamp": "2026-12-30T08:00:00+0000"},
                ]}}]})
        if req.method == "POST" and path == "11_1/comments":
            return httpx.Response(200, json={"id": "11_9"})
        if req.method == "POST" and path == "c2/replies":
            return httpx.Response(200, json={"id": "r9"})
        if req.method == "POST" and path == "bad/comments":
            return httpx.Response(403, json={"error": {"message": "(#200) Requires pages_manage_engagement"}})
        return httpx.Response(404, json={"error": {"message": f"unexpected {req.method} {path}"}})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def run(coro):
    return asyncio.run(coro)


def test_facebook_comments_skip_own_and_mark_answered():
    calls = []

    async def go():
        async with _client(calls) as cl:
            return await sc.facebook_comments(cl, PAGE, "PT")
    rows = run(go())
    assert [r["id"] for r in rows] == ["11_1", "11_2"]
    assert rows[0]["author"] == "Ravi" and rows[0]["answered"] is False
    assert rows[1]["answered"] is True and rows[1]["replies"][0]["by_us"] is True
    assert rows[0]["post_text"] == "Assembly fixture explainer"
    assert calls[0].url.params["access_token"] == "PT"
    assert "filter(toplevel)" in calls[0].url.params["fields"]


def test_instagram_comments_case_insensitive_own_username():
    calls = []

    async def go():
        async with _client(calls) as cl:
            return await sc.instagram_comments(cl, IG, "PT")
    rows = run(go())
    assert [r["id"] for r in rows] == ["c1", "c2"]
    assert rows[0]["answered"] is True
    assert rows[1]["answered"] is False and rows[1]["author"] == "buyer2"


def test_sort_unanswered_first_then_newest():
    rows = [{"id": "a", "answered": True, "at": "2026-12-30T00:00:00+00:00"},
            {"id": "b", "answered": False, "at": "2026-12-28T00:00:00+00:00"},
            {"id": "c", "answered": False, "at": "2026-12-29T00:00:00+00:00"}]
    assert [r["id"] for r in sc.sort_rows(rows)] == ["c", "b", "a"]


def test_post_reply_facebook_and_instagram():
    calls = []

    async def go():
        async with _client(calls) as cl:
            a = await sc.post_reply(cl, "facebook", "11_1", "PT", "  Thanks, please email us  ")
            b = await sc.post_reply(cl, "instagram", "c2", "PT", "Please email contact@denplex.co")
            return a, b
    a, b = run(go())
    assert (a, b) == ("11_9", "r9")
    body = parse_qs(calls[0].content.decode())
    assert body["message"] == ["Thanks, please email us"] and body["access_token"] == ["PT"]


def test_post_reply_errors():
    async def go(platform, cid, text):
        async with _client([]) as cl:
            return await sc.post_reply(cl, platform, cid, "PT", text)
    with pytest.raises(ValueError):
        run(go("facebook", "11_1", "   "))
    with pytest.raises(ValueError):
        run(go("facebook", "11_1", "x" * (sc.MAX_REPLY + 1)))
    with pytest.raises(ValueError):
        run(go("linkedin", "11_1", "hi"))
    from meta_marketing import GraphError
    with pytest.raises(GraphError) as e:
        run(go("facebook", "bad", "hi"))
    assert "pages_manage_engagement" in str(e.value)


def test_prompt_and_parse():
    row = {"platform": "facebook", "author": "Ravi", "text": "Fixture banana hai", "post_text": "Assembly fixture explainer",
           "replies": [{"author": "Denplex", "text": "Hi", "by_us": True}]}
    p = sc.reply_prompt(row, {"company": "Denplex Engineering Company", "website": "denplex.co"}, "contact@denplex.co")
    assert "contact@denplex.co" in p and "Fixture banana hai" in p and "NO_REPLY" in p and "Never give prices" in p
    assert "Denplex (us): Hi" in p
    assert sc.parse_reply("NO_REPLY") == ""
    assert sc.parse_reply('"Zaroor, details bhejiye."') == "Zaroor, details bhejiye."
    assert sc.parse_reply(json.dumps({"reply": "Thanks!"})) == "Thanks!"
