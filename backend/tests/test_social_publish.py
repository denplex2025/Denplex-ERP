"""Tests for social_publish.py: slots, hashtags, captions, Windsor answers, the Meta publish flow
and metric matching. No Mongo and no network: HTTP is a fake client."""

import asyncio
import json
from datetime import datetime, timezone

import pytest

import social_publish as sp

# Saturday 19 Dec 2026, 12:00 UTC = 17:30 India time.
NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)


class _Resp:
    def __init__(self, d, status=200):
        self._d, self.status_code, self.text = d, status, json.dumps(d)

    def json(self):
        return self._d


# ---------------- slots and hashtags ----------------

def test_next_slot_same_day_when_still_ahead():
    t = sp.next_slot("instagram", None, NOW)  # Mon-Sat 19:45 IST
    assert t.astimezone(sp.IST).strftime("%Y-%m-%d %H:%M") == "2026-12-19 19:45"


def test_next_slot_skips_to_an_allowed_weekday():
    t = sp.next_slot("linkedin", None, NOW)  # Tue-Thu 09:45 IST; Saturday evening -> next Tuesday
    assert t.astimezone(sp.IST).strftime("%Y-%m-%d %a %H:%M") == "2026-12-22 Tue 09:45"


def test_next_slot_respects_settings_and_gap():
    slots = {"youtube": {"days": [5], "time": "17:35"}}  # Saturday 17:35, only 5 min ahead of NOW
    t = sp.next_slot("youtube", slots, NOW, min_gap_minutes=10)
    assert t.astimezone(sp.IST).strftime("%Y-%m-%d %H:%M") == "2026-12-26 17:35"


def test_hashtags_brand_first_no_duplicates_and_capped():
    tags = sp.pick_hashtags("instagram", "fixtures", extra=["DenplexEngineering", "#cnc"])
    assert tags[0] == "#DenplexEngineering" and tags[1] == "#cnc"
    assert len(tags) == 12 and len({t.lower() for t in tags}) == 12
    assert "#hydraulicfixture" in tags
    assert len(sp.pick_hashtags("youtube", "fixtures")) == 3


# ---------------- captions ----------------

def test_template_captions_fill_every_field():
    caps = sp.template_captions("Hydraulic fixture parts", "Power pack, swing clamp, work support.", "fixtures", "video",
                                {"whatsapp": "+91 70410 65333"})
    for k in sp.CAPTION_FIELDS:
        assert caps[k]
    assert caps["youtube_title"].endswith("#Shorts")
    assert "WhatsApp +91 70410 65333" in caps["instagram"]
    assert "#" not in caps["google_business"]


def test_parse_caption_json_from_fenced_answer():
    raw = "```json\n" + json.dumps({"instagram": "a", "facebook": "b", "linkedin": "c", "youtube_title": "t" * 150,
                                    "youtube_description": "d", "youtube_tags": "cnc, #vmc ,fixtures",
                                    "google_business": "g"}) + "\n```"
    caps = sp.parse_caption_json(raw)
    assert caps["youtube_tags"] == ["cnc", "vmc", "fixtures"]
    assert len(caps["youtube_title"]) == 100


def test_check_ready():
    vid = [{"mime": "video/mp4"}]
    img = [{"mime": "image/jpeg"}]
    caps = sp.template_captions("T", "N", "machining", "video")
    assert sp.check_ready("youtube", "video", caps, vid) == ""
    assert "doesn't take" in sp.check_ready("youtube", "image", caps, img)
    assert "doesn't take" in sp.check_ready("google_business", "video", caps, vid)
    assert "at least 2" in sp.check_ready("instagram", "carousel", caps, img)
    assert "Add a video" in sp.check_ready("linkedin", "image", caps, [])
    assert "empty" in sp.check_ready("linkedin", "image", {**caps, "linkedin": " "}, img)


# ---------------- Windsor ----------------

class FakeWindsor:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    async def post(self, url, params=None, json=None, headers=None):
        self.calls.append((url, params, json))
        return self.answers.pop(0)


def test_windsor_youtube_upload_sends_short_metadata():
    cl = FakeWindsor([_Resp({"result": {"video_id": "abc123", "url": "https://youtu.be/abc123"}})])
    caps = sp.template_captions("Jig vs fixture", "", "fixtures", "video")
    res = asyncio.run(sp.windsor_publish(cl, "KEY", "youtube", "220", "video",
                                         [{"url": "https://x/v.mp4", "mime": "video/mp4"}], caps, "Jig vs fixture"))
    url, params, body = cl.calls[0]
    assert url.endswith("/youtube/actions") and params == {"api_key": "KEY"}
    assert body["action"] == "upload_video" and body["params"]["made_for_kids"] is False
    assert body["params"]["privacy_status"] == "public" and body["params"]["title"].endswith("#Shorts")
    assert res == {"post_id": "abc123", "url": "https://youtu.be/abc123"}


def test_windsor_linkedin_video_still_processing_then_done():
    cl = FakeWindsor([_Resp({"result": {"status": "processing", "video_urn": "urn:li:video:9"}}),
                      _Resp({"result": {"post_id": "urn:li:share:77"}})])
    caps = {"linkedin": "Post text"}
    media = [{"url": "https://x/v.mp4", "mime": "video/mp4"}]
    with pytest.raises(sp.StillProcessing) as e:
        asyncio.run(sp.windsor_publish(cl, "KEY", "linkedin", "108", "video", media, caps, "T"))
    assert e.value.resume == {"video_urn": "urn:li:video:9"}
    res = asyncio.run(sp.windsor_publish(cl, "KEY", "linkedin", "108", "video", media, caps, "T", resume=e.value.resume))
    assert cl.calls[1][2]["params"]["video_urn"] == "urn:li:video:9" and "video_url" not in cl.calls[1][2]["params"]
    assert res["post_id"] == "urn:li:share:77" and res["url"] == "https://www.linkedin.com/feed/update/urn:li:share:77/"


def test_windsor_error_hides_the_key():
    cl = FakeWindsor([_Resp({"error": "bad request for https://connectors.windsor.ai/x?api_key=SECRETKEY"}, 400)])
    with pytest.raises(sp.PublishError) as e:
        asyncio.run(sp.windsor_publish(cl, "SECRETKEY", "linkedin", "108", "image",
                                       [{"url": "https://x/a.jpg", "mime": "image/jpeg"}], {"linkedin": "t"}, "T"))
    assert "SECRETKEY" not in str(e.value)


def test_windsor_needs_key_and_account():
    with pytest.raises(sp.PublishError, match="API key"):
        asyncio.run(sp.windsor_action(None, "", "youtube", "1", "upload_video", {}))
    with pytest.raises(sp.PublishError, match="account"):
        asyncio.run(sp.windsor_action(None, "K", "youtube", "", "upload_video", {}))


def test_linkedin_and_youtube_metrics_match_posts():
    li = sp.linkedin_metrics([
        {"post_id": "urn:li:share:77", "share_impression_count": 100, "share_like_count": 4, "share_comment_count": 1,
         "share_count": 0, "share_clicks_count": 3, "share_video_views": 40},
        {"post_id": "77", "share_impression_count": 50, "share_like_count": 1},
    ])
    assert sp.match_metrics("linkedin", "urn:li:share:77", li)["impressions"] == 150
    yt = sp.youtube_metrics([{"video": "abc", "video_view_count": 8, "video_like_count": 1},
                             {"video": "abc", "video_view_count": 12}])
    assert sp.match_metrics("youtube", "abc", yt) == {"views": 12, "likes": 1, "comments": 0}
    assert sp.match_metrics("youtube", "zzz", yt) is None


# ---------------- Meta direct ----------------

class FakeGraph:
    """Instagram: container creation, status polling, publish and permalink."""

    def __init__(self, statuses=("IN_PROGRESS", "FINISHED")):
        self.statuses = list(statuses)
        self.posts = []

    async def get(self, url, params=None):
        path = url.split("/v", 1)[1].split("/", 1)[1]
        if path == "C1":
            return _Resp({"status_code": self.statuses.pop(0)})
        if path == "M1":
            return _Resp({"permalink": "https://www.instagram.com/reel/XYZ/"})
        return _Resp({"error": {"message": "unknown"}}, 400)

    async def post(self, url, data=None, headers=None):
        path = url.split("/v", 1)[1].split("/", 1)[1]
        self.posts.append((path, dict(data or {})))
        if path == "IG1/media":
            return _Resp({"id": "C1"})
        if path == "IG1/media_publish":
            return _Resp({"id": "M1"})
        return _Resp({"error": {"message": "unexpected"}}, 400)


def test_instagram_reel_publish_waits_for_processing():
    g = FakeGraph()
    res = asyncio.run(sp.meta_publish_instagram(g, "IG1", "PT", "video",
                                                [{"url": "https://x/v.mp4", "mime": "video/mp4"}], "cap", pause=0))
    assert res == {"post_id": "M1", "url": "https://www.instagram.com/reel/XYZ/"}
    assert g.posts[0][1]["media_type"] == "REELS" and g.posts[0][1]["video_url"] == "https://x/v.mp4"
    assert g.posts[1] == ("IG1/media_publish", {"creation_id": "C1", "access_token": "PT"})


def test_instagram_processing_error_is_reported():
    g = FakeGraph(statuses=("ERROR",))
    with pytest.raises(sp.PublishError, match="couldn't process"):
        asyncio.run(sp.meta_publish_instagram(g, "IG1", "PT", "image",
                                              [{"url": "https://x/a.jpg", "mime": "image/jpeg"}], "cap", pause=0))


# ---------------- roll-up ----------------

def test_overall_status():
    base = {"approved_at": "x"}
    t = lambda **kw: {"targets": {p: {"enabled": True, "status": s} for p, s in kw.items()}, **base}  # noqa: E731
    assert sp.overall_status({"targets": {"instagram": {"enabled": True, "status": "draft"}}}) == "draft"
    assert sp.overall_status(t(instagram="published", youtube="published")) == "published"
    assert sp.overall_status(t(instagram="published", youtube="failed")) == "partly_published"
    assert sp.overall_status(t(instagram="scheduled", youtube="scheduled")) == "scheduled"
    assert sp.overall_status(t(instagram="published", youtube="scheduled")) == "publishing"
    assert sp.overall_status(t(instagram="failed")) == "failed"
