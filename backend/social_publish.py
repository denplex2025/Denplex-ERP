"""Social posting for the Marketing section: one video, photo or carousel in, every platform out.

How a post moves:

    draft ──(captions written, platforms picked)──> approved by an admin in the ERP
          ──> each platform gets its own time (now, its best slot, or a chosen time)
          ──> the background loop in server.py publishes each platform when its time comes
          ──> results (views, likes, comments, shares, saves) are read back every few hours

Two routes to the platforms, picked per platform in Settings, Social posting:

* Meta direct (Instagram and Facebook). The ERP already holds the Page token from
  "Connect with Facebook"; posting needs two more permissions on it, instagram_content_publish
  and pages_manage_posts. Free.
* Windsor.ai (LinkedIn, YouTube, Google Business, and Instagram/Facebook as a fallback). One API
  key, pasted in Settings. Windsor runs the platform APIs, so LinkedIn and YouTube work without
  LinkedIn's Community Management review or Google's upload audit (an unaudited YouTube API
  project can only upload private videos).

Every platform downloads the media from a URL, so the server publishes each uploaded file at an
unguessable public link (see server.py, /api/public/social-media/...). Nothing in this module
touches the database: server.py owns storage, locking and the loop, so these functions can be
tested with fake HTTP clients.
"""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

import httpx

import meta_marketing as mm

IST = timezone(timedelta(hours=5, minutes=30))
WINDSOR_BASE = "https://connectors.windsor.ai"

PLATFORMS = ["instagram", "facebook", "linkedin", "youtube", "google_business"]
PLATFORM_LABEL = {
    "instagram": "Instagram", "facebook": "Facebook", "linkedin": "LinkedIn",
    "youtube": "YouTube", "google_business": "Google Business",
}
# Windsor's connector id for each platform.
WINDSOR_CONNECTOR = {
    "instagram": "instagram", "facebook": "facebook_organic", "linkedin": "linkedin_organic",
    "youtube": "youtube", "google_business": "google_my_business",
}
# Which routes a platform can take. The first is the default.
ROUTES = {
    "instagram": ["meta", "windsor"],
    "facebook": ["meta", "windsor"],
    "linkedin": ["windsor"],
    "youtube": ["windsor"],
    "google_business": ["windsor"],
}

KINDS = ("video", "image", "carousel")


def supports(platform: str, kind: str) -> bool:
    """YouTube takes only videos. Google Business posts take one photo, so a carousel goes out
    with its first photo and a video is left out (its posts can't carry a video)."""
    if platform == "youtube":
        return kind == "video"
    if platform == "google_business":
        return kind in ("image", "carousel")
    return kind in KINDS


# ------------------------------------------------------------------------------------------------
# The plan's defaults: posting slots and hashtag sets (all editable in Settings)
# ------------------------------------------------------------------------------------------------

# Weekdays use Python's numbering: Monday 0 ... Sunday 6. Times are India time.
DEFAULT_SLOTS: Dict[str, Dict[str, Any]] = {
    "linkedin": {"days": [1, 2, 3], "time": "09:45"},
    "instagram": {"days": [0, 1, 2, 3, 4, 5], "time": "19:45"},
    "facebook": {"days": [0, 1, 2, 3, 4, 5], "time": "19:45"},
    "youtube": {"days": [0, 1, 2, 3, 4, 5, 6], "time": "18:30"},
    "google_business": {"days": [0, 1, 2, 3, 4], "time": "10:30"},
}

DEFAULT_HASHTAGS: Dict[str, List[str]] = {
    "brand": ["#DenplexEngineering"],
    "fixtures": ["#hydraulicfixture", "#pneumaticfixture", "#jigsandfixtures", "#workholding", "#fixturedesign"],
    "machining": ["#cncmachining", "#5axismachining", "#vmc", "#precisionmachining", "#machinist"],
    "industries": ["#aerospacemanufacturing", "#defencemanufacturing", "#automotiveparts", "#mouldmaking"],
    "local": ["#ahmedabad", "#gandhinagar", "#gujaratindustry", "#makeinindia"],
    "export": ["#contractmanufacturing", "#madeinindia", "#manufacturingindia", "#outsourcing"],
}

TOPICS = ["fixtures", "machining", "industries"]

# How many hashtags each platform gets.
HASHTAG_COUNT = {"instagram": 12, "facebook": 5, "linkedin": 5, "youtube": 3}

DEFAULT_PROFILE = {
    "company": "Denplex Engineering Company",
    "website": "denplex.co",
    "whatsapp": "",
    "cta_line": "Contact Denplex Engineering for engineering solutions.",
    "email": "contact@denplex.co",      # given in comment replies to people who ask how to reach us
}


def _parse_hhmm(v: str) -> Tuple[int, int]:
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", str(v or ""))
    if not m:
        return 10, 0
    return max(0, min(23, int(m.group(1)))), max(0, min(59, int(m.group(2))))


def next_slot(platform: str, slots: Optional[Dict[str, Any]] = None, now: Optional[datetime] = None,
              min_gap_minutes: int = 10) -> datetime:
    """The next posting slot for a platform, in UTC, at least min_gap_minutes from now."""
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    cfg = (slots or {}).get(platform) or DEFAULT_SLOTS.get(platform) or {"days": list(range(7)), "time": "10:00"}
    days = [int(d) for d in (cfg.get("days") or list(range(7))) if 0 <= int(d) <= 6] or list(range(7))
    hh, mm_ = _parse_hhmm(cfg.get("time"))
    earliest = now + timedelta(minutes=min_gap_minutes)
    for add in range(0, 15):
        day = (now + timedelta(days=add)).date()
        cand = datetime(day.year, day.month, day.day, hh, mm_, tzinfo=IST)
        if cand.weekday() in days and cand >= earliest:
            return cand.astimezone(timezone.utc)
    return earliest.astimezone(timezone.utc)


def pick_hashtags(platform: str, topic: str, sets: Optional[Dict[str, List[str]]] = None,
                  extra: Iterable[str] = ()) -> List[str]:
    """Brand tag, then the topic set, then local and export reach tags, cut to the platform's count."""
    sets = sets or DEFAULT_HASHTAGS
    order: List[str] = []
    for t in list(extra) + sets.get("brand", []) + sets.get(topic if topic in sets else "machining", []) \
            + sets.get("local", []) + sets.get("export", []):
        t = t.strip()
        if not t:
            continue
        if not t.startswith("#"):
            t = "#" + t
        if t.lower() not in {o.lower() for o in order}:
            order.append(t)
    return order[: HASHTAG_COUNT.get(platform, 5)]


# ------------------------------------------------------------------------------------------------
# Captions
# ------------------------------------------------------------------------------------------------

CAPTION_FIELDS = ["instagram", "facebook", "linkedin", "youtube_title", "youtube_description",
                  "youtube_tags", "google_business"]


def template_captions(title: str, notes: str, topic: str, kind: str,
                      profile: Optional[Dict[str, str]] = None,
                      sets: Optional[Dict[str, List[str]]] = None) -> Dict[str, Any]:
    """Plain captions built from the title and notes, used when no AI key is set or the AI call
    fails. Good enough to approve; meant to be edited."""
    p = {**DEFAULT_PROFILE, **{k: v for k, v in (profile or {}).items() if v}}
    title = (title or "").strip() or "Denplex Engineering"
    notes = (notes or "").strip()
    contact = []
    if p.get("whatsapp"):
        contact.append(f"WhatsApp {p['whatsapp']}")
    if p.get("website"):
        contact.append(p["website"])
    contact_line = " · ".join(contact)
    tags = lambda pl: " ".join(pick_hashtags(pl, topic, sets))  # noqa: E731
    body = notes or title
    ig = f"{title}\n\n{body}\n\n{p['cta_line']}" + (f"\n{contact_line}" if contact_line else "") + f"\n\n{tags('instagram')}"
    fb = f"{title}\n\n{body}\n\n{p['cta_line']}" + (f"\n{contact_line}" if contact_line else "") + f"\n\n{tags('facebook')}"
    li = (f"{title}\n\n{body}\n\n{p['company']} designs and builds jigs, fixtures and precision machined parts. "
          f"Send us your drawing" + (f": {p['website']}" if p.get("website") else ".") + f"\n\n{tags('linkedin')}")
    yt_title = (title[:90] + " #Shorts") if kind == "video" else title[:100]
    yt_desc = (f"{body}\n\n{p['cta_line']}" + (f"\n{contact_line}" if contact_line else "") + f"\n\n{tags('youtube')}")
    yt_tags = [t.lstrip("#") for t in pick_hashtags("instagram", topic, sets)][:12]
    gb = f"{title}. {p['cta_line']}"[:1400]
    return {"instagram": ig[:2200], "facebook": fb, "linkedin": li[:3000], "youtube_title": yt_title[:100],
            "youtube_description": yt_desc[:5000], "youtube_tags": yt_tags, "google_business": gb}


def caption_prompt(title: str, notes: str, topic: str, kind: str, profile: Dict[str, str],
                   sets: Dict[str, List[str]]) -> str:
    p = {**DEFAULT_PROFILE, **{k: v for k, v in (profile or {}).items() if v}}
    tagsets = {pl: pick_hashtags(pl, topic, sets) for pl in ("instagram", "facebook", "linkedin", "youtube")}
    what = {"video": "a short vertical video (reel)", "image": "a single photo or graphic",
            "carousel": "a carousel of several photos or slides"}.get(kind, "a post")
    return (
        f"You write social media captions for {p['company']}, a precision engineering company in "
        "Ahmedabad-Gandhinagar, Gujarat, India: 3-, 4- and 5-axis CNC machining, jigs and fixtures "
        "(including hydraulic and pneumatic fixtures), design engineering and 3D printing. Buyers are "
        "purchase heads, design engineers and OEMs in India and abroad. Build the company's name through "
        "what it makes and delivers, not through a founder. Never invent prices, lead times, customer "
        "names, certifications or capabilities that the notes don't give.\n\n"
        f"The post is {what}.\nTitle: {title}\nWhat it shows (notes): {notes or '(none given)'}\n"
        f"Closing line to use: {p['cta_line']}\n"
        f"Website: {p.get('website') or '(none)'}\nWhatsApp: {p.get('whatsapp') or '(none)'}\n\n"
        "Write one text per platform:\n"
        f"- instagram: a hook line, two or three short lines, the closing line and contact, then these hashtags: {' '.join(tagsets['instagram'])}. Hinglish is fine. Under 2,000 characters.\n"
        f"- facebook: the Instagram text with only these hashtags: {' '.join(tagsets['facebook'])}, plus the website.\n"
        f"- linkedin: plain professional English, 4 to 6 short lines: the problem, what the post shows, one takeaway, then that {p['company']} designs and builds jigs, fixtures and precision parts and invites a drawing via the website. End with: {' '.join(tagsets['linkedin'])}. No emoji.\n"
        "- youtube_title: under 60 characters, search words first" + (", ending with #Shorts" if kind == "video" else "") + ".\n"
        f"- youtube_description: 3 short lines with keywords, the closing line, contact and website, then {' '.join(tagsets['youtube'])}.\n"
        "- youtube_tags: 10 to 15 search tags without # (a JSON list of strings).\n"
        "- google_business: two plain sentences for a Google Maps post, no hashtags, under 300 characters.\n\n"
        "Respond with ONLY strict JSON, no markdown fencing, with exactly these keys: "
        "instagram, facebook, linkedin, youtube_title, youtube_description, youtube_tags, google_business."
    )


def parse_caption_json(raw: str) -> Dict[str, Any]:
    raw = (raw or "").strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:]
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object in the answer")
    data = json.loads(raw[start:end + 1])
    out: Dict[str, Any] = {}
    for k in CAPTION_FIELDS:
        v = data.get(k)
        if k == "youtube_tags":
            if isinstance(v, str):
                v = [t.strip().lstrip("#") for t in v.split(",")]
            out[k] = [str(t).strip().lstrip("#") for t in (v or []) if str(t).strip()][:20]
        else:
            out[k] = str(v or "").strip()
    out["instagram"] = out["instagram"][:2200]
    out["linkedin"] = out["linkedin"][:3000]
    out["youtube_title"] = out["youtube_title"][:100]
    out["youtube_description"] = out["youtube_description"][:5000]
    out["google_business"] = out["google_business"][:1500]
    return out


def caption_for(platform: str, captions: Dict[str, Any]) -> str:
    if platform == "youtube":
        return captions.get("youtube_description") or ""
    return captions.get(platform) or ""


def check_ready(platform: str, kind: str, captions: Dict[str, Any], media: List[Dict[str, Any]]) -> str:
    """Why this platform can't go out as it stands ('' when it can)."""
    if not media:
        return "Add a video or photo first."
    if not supports(platform, kind):
        return f"{PLATFORM_LABEL[platform]} doesn't take this kind of post."
    if kind == "video" and not any(m.get("mime", "").startswith("video/") for m in media):
        return "The video file is missing."
    if kind == "carousel" and platform in ("instagram", "linkedin", "facebook") and len(media) < 2:
        return "A carousel needs at least 2 photos."
    if kind == "carousel" and platform == "instagram" and len(media) > 10:
        return "Instagram takes at most 10 slides."
    if platform == "youtube" and not (captions.get("youtube_title") or "").strip():
        return "The YouTube title is empty."
    if platform == "google_business" and not (captions.get("google_business") or "").strip():
        return "The Google Business text is empty."
    if platform in ("instagram", "facebook", "linkedin") and not caption_for(platform, captions).strip():
        return f"The {PLATFORM_LABEL[platform]} text is empty."
    return ""


# ------------------------------------------------------------------------------------------------
# Windsor.ai
# ------------------------------------------------------------------------------------------------

class PublishError(Exception):
    """A platform refused or failed. The message is safe to show (no tokens, no keys)."""


class StillProcessing(Exception):
    """The platform took the media but hasn't finished with it; try again later with `resume`."""

    def __init__(self, resume: Dict[str, Any], message: str = "Still processing"):
        super().__init__(message)
        self.resume = resume


def _clean_error(text: Any, secret: str = "") -> str:
    s = str(text or "")
    if secret:
        s = s.replace(secret, "***")
    s = re.sub(r"(api_key|access_token)=[^&\s\"']+", r"\1=***", s)
    return s[:300]


async def windsor_action(client: httpx.AsyncClient, api_key: str, platform: str, account: str,
                         action: str, params: Dict[str, Any]) -> Dict[str, Any]:
    """POST /{connector}/actions?api_key=... with {account, action, params}."""
    if not api_key:
        raise PublishError("Windsor.ai isn't connected. Paste its API key in Settings, Social posting.")
    if not account:
        raise PublishError(f"No Windsor.ai account is saved for {PLATFORM_LABEL[platform]} in Settings, Social posting.")
    connector = WINDSOR_CONNECTOR[platform]
    body = {"account": str(account), "action": action, "params": {k: v for k, v in params.items() if v not in (None, "")}}
    try:
        r = await client.post(f"{WINDSOR_BASE}/{connector}/actions", params={"api_key": api_key}, json=body)
    except httpx.HTTPError as e:
        raise PublishError(f"Could not reach Windsor.ai: {_clean_error(e, api_key)}")
    try:
        data = r.json()
    except Exception:
        data = {"raw": r.text[:300]}
    if r.status_code >= 400 or (isinstance(data, dict) and (data.get("error") or data.get("detail"))
                                and not data.get("result")):
        if isinstance(data, dict):
            err = data.get("error") or data.get("detail") or data.get("message") or f"HTTP {r.status_code}"
        else:
            err = r.text
        if isinstance(err, dict):
            err = err.get("message") or json.dumps(err)[:300]
        raise PublishError(f"Windsor.ai: {_clean_error(err, api_key)}")
    return data if isinstance(data, dict) else {"result": data}


def _walk(obj: Any) -> Iterable[Tuple[str, Any]]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k, v
            yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v)


def _first(obj: Any, *keys: str) -> str:
    want = set(keys)
    for k, v in _walk(obj):
        if k in want and isinstance(v, (str, int)) and str(v):
            return str(v)
    return ""


def windsor_result(platform: str, data: Dict[str, Any]) -> Dict[str, str]:
    """Post id and link from a Windsor action answer, whatever shape it comes back in."""
    post_id = _first(data, "post_id", "media_id", "video_id", "id", "urn", "share_urn", "ugc_post_id", "name")
    url = _first(data, "url", "permalink", "post_url", "video_url_public", "link", "search_url")
    if not url and post_id:
        if platform == "youtube":
            url = f"https://www.youtube.com/shorts/{post_id}"
        elif platform == "linkedin" and post_id.startswith("urn:li:"):
            url = f"https://www.linkedin.com/feed/update/{post_id}/"
    return {"post_id": post_id, "url": url}


async def windsor_publish(client: httpx.AsyncClient, api_key: str, platform: str, account: str, kind: str,
                          media_urls: List[Dict[str, str]], captions: Dict[str, Any], title: str,
                          resume: Optional[Dict[str, Any]] = None,
                          is_ai_generated: bool = False) -> Dict[str, str]:
    """Publish one post on one platform through Windsor.ai. media_urls: [{url, mime}] in order."""
    text = caption_for(platform, captions)
    videos = [m["url"] for m in media_urls if m.get("mime", "").startswith("video/")]
    images = [m["url"] for m in media_urls if m.get("mime", "").startswith("image/")]

    if platform == "linkedin":
        if kind == "video":
            if resume and resume.get("video_urn"):
                params = {"video_urn": resume["video_urn"], "commentary": text, "title": title[:200] or None}
            else:
                params = {"video_url": videos[0], "commentary": text, "title": title[:200] or None}
            data = await windsor_action(client, api_key, platform, account, "create_video_post", params)
            urn = _first(data, "video_urn")
            res = windsor_result(platform, data)
            pid = res["post_id"]
            if urn and (not pid or pid == urn or pid.startswith("urn:li:video")):
                raise StillProcessing({"video_urn": urn}, "LinkedIn is still processing the video")
            return res
        if kind == "carousel" and len(images) >= 2:
            data = await windsor_action(client, api_key, platform, account, "create_multi_image_post",
                                        {"images": [{"image_url": u} for u in images[:20]], "commentary": text})
        else:
            data = await windsor_action(client, api_key, platform, account, "create_image_post",
                                        {"image_url": images[0], "commentary": text})
        return windsor_result(platform, data)

    if platform == "youtube":
        params = {"video_url": videos[0], "title": (captions.get("youtube_title") or title)[:100],
                  "description": (captions.get("youtube_description") or "")[:5000],
                  "tags": list(captions.get("youtube_tags") or [])[:30] or None,
                  "category_id": "28", "made_for_kids": False, "privacy_status": "public"}
        data = await windsor_action(client, api_key, platform, account, "upload_video", params)
        return windsor_result(platform, data)

    if platform == "google_business":
        params = {"summary": (captions.get("google_business") or title)[:1500], "photo_url": images[0] if images else None,
                  "cta_type": "CALL"}
        data = await windsor_action(client, api_key, platform, account, "create_local_post", params)
        return windsor_result(platform, data)

    if platform == "instagram":
        if kind == "video":
            data = await windsor_action(client, api_key, platform, account, "create_video_post",
                                        {"video_url": videos[0], "caption": text, "share_to_feed": True,
                                         "is_ai_generated": True if is_ai_generated else None})
        elif kind == "carousel":
            data = await windsor_action(client, api_key, platform, account, "create_carousel_post",
                                        {"image_urls": images[:10], "caption": text,
                                         "is_ai_generated": True if is_ai_generated else None})
        else:
            data = await windsor_action(client, api_key, platform, account, "create_image_post",
                                        {"image_url": images[0], "caption": text,
                                         "is_ai_generated": True if is_ai_generated else None})
        return windsor_result(platform, data)

    if platform == "facebook":
        if kind == "video":
            try:
                data = await windsor_action(client, api_key, platform, account, "create_reel",
                                            {"video_url": videos[0], "description": text})
            except PublishError:
                data = await windsor_action(client, api_key, platform, account, "create_video_post",
                                            {"video_url": videos[0], "description": text, "title": title[:200]})
        elif kind == "carousel":
            data = await windsor_action(client, api_key, platform, account, "create_multi_photo_post",
                                        {"photos": [{"image_url": u} for u in images], "message": text})
        else:
            data = await windsor_action(client, api_key, platform, account, "create_photo_post",
                                        {"image_url": images[0], "caption": text})
        return windsor_result(platform, data)

    raise PublishError(f"Unknown platform {platform}")


async def windsor_read(client: httpx.AsyncClient, api_key: str, platform: str, fields: List[str],
                       date_preset: str = "last_30d") -> List[Dict[str, Any]]:
    """Rows from Windsor's data API for one connector (all accounts on it)."""
    connector = WINDSOR_CONNECTOR[platform]
    try:
        r = await client.get(f"{WINDSOR_BASE}/{connector}",
                             params={"api_key": api_key, "date_preset": date_preset, "fields": ",".join(fields)})
        data = r.json()
    except Exception as e:
        raise PublishError(f"Could not read from Windsor.ai: {_clean_error(e, api_key)}")
    if r.status_code >= 400 or (isinstance(data, dict) and data.get("error")):
        raise PublishError(f"Windsor.ai: {_clean_error((data or {}).get('error') or r.status_code, api_key)}")
    rows = data.get("data") if isinstance(data, dict) else data
    return rows if isinstance(rows, list) else []


LINKEDIN_FIELDS = ["post_id", "share_impression_count", "share_like_count", "share_comment_count",
                   "share_count", "share_clicks_count", "share_video_views"]
YOUTUBE_FIELDS = ["video", "video_view_count", "video_like_count", "video_comment_count"]


def _num(v: Any) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _id_tail(v: str) -> str:
    """LinkedIn ids come as urn:li:share:123, urn:li:ugcPost:123 or plain 123."""
    return str(v or "").rsplit(":", 1)[-1]


def linkedin_metrics(rows: List[Dict[str, Any]]) -> Dict[str, Dict[str, float]]:
    """post id tail -> totals. LinkedIn rows are per day, so counts are summed per post."""
    out: Dict[str, Dict[str, float]] = {}
    for r in rows or []:
        key = _id_tail(r.get("post_id"))
        if not key:
            continue
        m = out.setdefault(key, {"impressions": 0, "likes": 0, "comments": 0, "shares": 0, "clicks": 0, "views": 0})
        for src, dst in (("share_impression_count", "impressions"), ("share_like_count", "likes"),
                         ("share_comment_count", "comments"), ("share_count", "shares"),
                         ("share_clicks_count", "clicks"), ("share_video_views", "views")):
            m[dst] += _num(r.get(src)) or 0
    return out


def youtube_metrics(rows: List[Dict[str, Any]]) -> Dict[str, Dict[str, float]]:
    """video id -> lifetime counts (these are totals already, so the largest row wins)."""
    out: Dict[str, Dict[str, float]] = {}
    for r in rows or []:
        vid = str(r.get("video") or "")
        if not vid:
            continue
        m = out.setdefault(vid, {"views": 0, "likes": 0, "comments": 0})
        for src, dst in (("video_view_count", "views"), ("video_like_count", "likes"), ("video_comment_count", "comments")):
            m[dst] = max(m[dst], _num(r.get(src)) or 0)
    return out


def match_metrics(platform: str, post_id: str, table: Dict[str, Dict[str, float]]) -> Optional[Dict[str, float]]:
    if not post_id:
        return None
    if platform == "linkedin":
        return table.get(_id_tail(post_id))
    return table.get(post_id) or table.get(_id_tail(post_id))


# ------------------------------------------------------------------------------------------------
# Meta direct (Instagram and Facebook with the ERP's own Page token)
# ------------------------------------------------------------------------------------------------

PUBLISH_SCOPES = ["instagram_content_publish", "pages_manage_posts"]


async def _ig_wait(client: httpx.AsyncClient, container_id: str, token: str, tries: int = 60,
                   pause: float = 5.0) -> None:
    for _ in range(tries):
        d = await mm.graph_get(client, container_id, token, fields="status_code,status")
        code = d.get("status_code")
        if code in ("FINISHED", "PUBLISHED"):
            return
        if code in ("ERROR", "EXPIRED"):
            raise PublishError(f"Instagram couldn't process the media: {d.get('status') or code}")
        await asyncio.sleep(pause)
    raise StillProcessing({"ig_container": container_id}, "Instagram is still processing the video")


async def meta_publish_instagram(client: httpx.AsyncClient, ig_id: str, token: str, kind: str,
                                 media_urls: List[Dict[str, str]], caption: str,
                                 resume: Optional[Dict[str, Any]] = None, pause: float = 5.0) -> Dict[str, str]:
    if not ig_id:
        raise PublishError("No Instagram account is linked to the connected Facebook Page.")
    try:
        if resume and resume.get("ig_container"):
            container = resume["ig_container"]
        elif kind == "video":
            v = next(m["url"] for m in media_urls if m.get("mime", "").startswith("video/"))
            c = await mm.graph_post(client, f"{ig_id}/media", token, media_type="REELS", video_url=v,
                                    caption=caption, share_to_feed="true")
            container = c["id"]
        elif kind == "carousel":
            children = []
            for m in media_urls[:10]:
                if m.get("mime", "").startswith("video/"):
                    ch = await mm.graph_post(client, f"{ig_id}/media", token, media_type="VIDEO",
                                             video_url=m["url"], is_carousel_item="true")
                else:
                    ch = await mm.graph_post(client, f"{ig_id}/media", token, image_url=m["url"], is_carousel_item="true")
                children.append(ch["id"])
            for ch in children:
                await _ig_wait(client, ch, token, pause=pause)
            c = await mm.graph_post(client, f"{ig_id}/media", token, media_type="CAROUSEL",
                                    children=",".join(children), caption=caption)
            container = c["id"]
        else:
            img = next(m["url"] for m in media_urls if m.get("mime", "").startswith("image/"))
            c = await mm.graph_post(client, f"{ig_id}/media", token, image_url=img, caption=caption)
            container = c["id"]
        await _ig_wait(client, container, token, pause=pause)
        pub = await mm.graph_post(client, f"{ig_id}/media_publish", token, creation_id=container)
        media_id = str(pub.get("id") or "")
        url = ""
        try:
            url = (await mm.graph_get(client, media_id, token, fields="permalink")).get("permalink", "")
        except mm.GraphError:
            pass
        return {"post_id": media_id, "url": url}
    except mm.GraphError as e:
        raise PublishError(f"Instagram: {e}")
    except StopIteration:
        raise PublishError("The file Instagram needs is missing from the post.")


async def meta_publish_facebook(client: httpx.AsyncClient, page_id: str, token: str, kind: str,
                                media_urls: List[Dict[str, str]], caption: str, title: str = "") -> Dict[str, str]:
    if not page_id:
        raise PublishError("No Facebook Page is connected.")
    try:
        if kind == "video":
            v = next(m["url"] for m in media_urls if m.get("mime", "").startswith("video/"))
            try:
                return await _fb_reel(client, page_id, token, v, caption)
            except (mm.GraphError, PublishError):
                # Not a vertical 3-90 s clip, or Reels refused: post it as a normal Page video.
                d = await mm.graph_post(client, f"{page_id}/videos", token, file_url=v, description=caption,
                                        title=title[:200] or None)
                vid = str(d.get("id") or "")
                return {"post_id": vid, "url": f"https://www.facebook.com/{page_id}/videos/{vid}" if vid else ""}
        images = [m["url"] for m in media_urls if m.get("mime", "").startswith("image/")]
        if kind == "carousel" and len(images) >= 2:
            ids = []
            for u in images:
                ph = await mm.graph_post(client, f"{page_id}/photos", token, url=u, published="false")
                ids.append(str(ph["id"]))
            d = await mm.graph_post(client, f"{page_id}/feed", token, message=caption,
                                    attached_media=json.dumps([{"media_fbid": i} for i in ids]))
            pid = str(d.get("id") or "")
            return {"post_id": pid, "url": f"https://www.facebook.com/{pid}" if pid else ""}
        d = await mm.graph_post(client, f"{page_id}/photos", token, url=images[0], caption=caption)
        pid = str(d.get("post_id") or d.get("id") or "")
        return {"post_id": pid, "url": f"https://www.facebook.com/{pid}" if pid else ""}
    except mm.GraphError as e:
        raise PublishError(f"Facebook: {e}")
    except (StopIteration, IndexError):
        raise PublishError("The file Facebook needs is missing from the post.")


async def _fb_reel(client: httpx.AsyncClient, page_id: str, token: str, video_url: str, caption: str) -> Dict[str, str]:
    start = await mm.graph_post(client, f"{page_id}/video_reels", token, upload_phase="start")
    video_id = str(start.get("video_id") or "")
    upload_url = start.get("upload_url") or f"https://rupload.facebook.com/video-upload/{mm.meta_env()['version']}/{video_id}"
    r = await client.post(upload_url, headers={"Authorization": f"OAuth {token}", "file_url": video_url})
    try:
        ok = r.json().get("success")
    except Exception:
        ok = False
    if r.status_code >= 400 or not ok:
        raise PublishError("Facebook didn't accept the video for a Reel")
    await mm.graph_post(client, f"{page_id}/video_reels", token, upload_phase="finish", video_id=video_id,
                        video_state="PUBLISHED", description=caption)
    return {"post_id": video_id, "url": f"https://www.facebook.com/reel/{video_id}"}


IG_POST_METRICS = ["views", "reach", "likes", "comments", "shares", "saved", "total_interactions"]


async def meta_post_metrics(client: httpx.AsyncClient, platform: str, post_id: str, token: str) -> Dict[str, float]:
    """Counts for one Instagram media or Facebook post/video. Metrics Meta refuses are skipped."""
    out: Dict[str, float] = {}
    if platform == "instagram":
        for metric in IG_POST_METRICS:
            try:
                d = await mm.graph_get(client, f"{post_id}/insights", token, metric=metric)
            except mm.GraphError:
                continue
            for row in d.get("data") or []:
                vals = row.get("values") or [{}]
                v = _num((row.get("total_value") or {}).get("value"))
                if v is None:
                    v = _num(vals[-1].get("value"))
                if v is not None:
                    out["saves" if metric == "saved" else metric] = v
        if "likes" not in out or "comments" not in out:
            try:
                d = await mm.graph_get(client, post_id, token, fields="like_count,comments_count")
                out.setdefault("likes", _num(d.get("like_count")) or 0)
                out.setdefault("comments", _num(d.get("comments_count")) or 0)
            except mm.GraphError:
                pass
        return out
    # Facebook: reactions, comments and shares from the object itself; views for videos.
    try:
        d = await mm.graph_get(client, post_id, token,
                               fields="reactions.summary(total_count).limit(0),comments.summary(total_count).limit(0),shares")
        out["likes"] = _num(((d.get("reactions") or {}).get("summary") or {}).get("total_count")) or 0
        out["comments"] = _num(((d.get("comments") or {}).get("summary") or {}).get("total_count")) or 0
        out["shares"] = _num((d.get("shares") or {}).get("count")) or 0
    except mm.GraphError:
        try:  # a video id rather than a post id
            d = await mm.graph_get(client, post_id, token, fields="likes.summary(total_count).limit(0),comments.summary(total_count).limit(0),views")
            out["likes"] = _num(((d.get("likes") or {}).get("summary") or {}).get("total_count")) or 0
            out["comments"] = _num(((d.get("comments") or {}).get("summary") or {}).get("total_count")) or 0
            if d.get("views") is not None:
                out["views"] = _num(d.get("views")) or 0
        except mm.GraphError:
            pass
    for edge, metric, key in (("video_insights", "blue_reels_play_count", "views"),
                              ("video_insights", "total_video_views", "views"),
                              ("insights", "post_impressions_unique", "reach")):
        try:
            d = await mm.graph_get(client, f"{post_id}/{edge}", token, metric=metric)
        except mm.GraphError:
            continue
        for row in d.get("data") or []:
            v = _num(((row.get("values") or [{}])[-1]).get("value"))
            if v is not None:
                out[key] = max(out.get(key, 0), v)
    return out


def engagement(m: Optional[Dict[str, float]]) -> float:
    m = m or {}
    return sum(m.get(k, 0) or 0 for k in ("likes", "comments", "shares", "saves"))


# ------------------------------------------------------------------------------------------------
# Status roll-up
# ------------------------------------------------------------------------------------------------

def overall_status(post: Dict[str, Any]) -> str:
    """draft, scheduled, publishing, published, partly_published or failed, from the platforms."""
    states = [(p.get("status") or "") for p in (post.get("targets") or {}).values() if p.get("enabled")]
    if not post.get("approved_at") or not states:
        return "draft"
    if all(s == "published" for s in states):
        return "published"
    if any(s in ("publishing", "processing") for s in states):
        return "publishing"
    if any(s == "scheduled" for s in states):
        return "scheduled" if not any(s == "published" for s in states) else "publishing"
    if any(s == "published" for s in states):
        return "partly_published"
    if all(s in ("failed", "cancelled") for s in states):
        return "failed" if any(s == "failed" for s in states) else "cancelled"
    return "draft"
