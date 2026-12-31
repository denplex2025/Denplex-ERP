"""Meta data for the Marketing section: Facebook Page, Instagram and WhatsApp Business.

Kept out of server.py on purpose: everything here is pure (no database, no auth), so it can be
tested without Mongo and read in one sitting. server.py owns the routes, the cache and storage.

Two kinds of data, because Meta delivers them in two different ways:

* Events (pushed, near real time). Meta POSTs a webhook within seconds when a WhatsApp message
  arrives or is delivered/read, when someone comments on a Page or Instagram post, mentions the
  account, or fills a Lead Ad form. These come in on the SAME callback URL the WhatsApp purchase
  order capture already uses (/api/webhooks/meta/{secret}); normalize_webhook() turns each one into
  a small row for db.marketing_events.

* Numbers (pulled). Followers, reach, views and engagement are NOT pushed by Meta at all; the
  only way to get them is to ask the Graph API. fetch_snapshot() does that, and server.py caches
  the result (default 15 minutes) so the dashboard stays fast and well inside Meta's rate limits.

Credentials come from environment variables on Railway, never from the database or the browser:

    META_ACCESS_TOKEN   a System User token from Meta Business Settings (does not expire),
                        with the Page, the Instagram account and the WhatsApp account assigned
    META_FB_PAGE_ID     optional; if unset, the first Page the token can see is used
    META_IG_USER_ID     optional; if unset, the Instagram account linked to that Page is used
    META_GRAPH_VERSION  optional; Graph API version, default below

Meta renames and retires insight metrics every year or so. Every metric is therefore requested on
its own and a metric Meta refuses is listed under "unavailable" instead of breaking the page; the
lists can be changed from Railway (META_FB_PAGE_METRICS / META_IG_METRICS) without a code deploy.
"""
from __future__ import annotations

import os
import random
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

import httpx

DEFAULT_GRAPH_VERSION = "v23.0"

# First metric in each list that Meta answers is used as the headline series.
DEFAULT_FB_REACH_METRICS = ["page_total_media_view_unique", "page_impressions_unique"]
DEFAULT_FB_ENGAGE_METRICS = ["page_post_engagements"]
DEFAULT_IG_METRICS = ["reach", "views", "accounts_engaged", "total_interactions", "profile_links_taps"]

# Page webhook fields the "Subscribe Page" button asks for. feed = posts/comments/reactions,
# leadgen = Lead Ad forms, mention = the Page being tagged.
PAGE_WEBHOOK_FIELDS = ["feed", "leadgen", "mention"]


def _csv_env(name: str, default: List[str]) -> List[str]:
    raw = os.environ.get(name, "")
    vals = [v.strip() for v in raw.split(",") if v.strip()]
    return vals or list(default)


def meta_env() -> Dict[str, str]:
    return {
        "token": os.environ.get("META_ACCESS_TOKEN", "").strip(),
        "page_id": os.environ.get("META_FB_PAGE_ID", "").strip(),
        "ig_user_id": os.environ.get("META_IG_USER_ID", "").strip(),
        "version": os.environ.get("META_GRAPH_VERSION", "").strip() or DEFAULT_GRAPH_VERSION,
    }


def graph_base(version: Optional[str] = None) -> str:
    return f"https://graph.facebook.com/{version or meta_env()['version']}"


class GraphError(Exception):
    pass


async def graph_get(client: httpx.AsyncClient, path: str, token: str, **params) -> Dict[str, Any]:
    params = {k: v for k, v in params.items() if v is not None}
    params["access_token"] = token
    r = await client.get(f"{graph_base()}/{path.lstrip('/')}", params=params)
    try:
        data = r.json()
    except Exception:
        data = {}
    if r.status_code >= 400 or (isinstance(data, dict) and data.get("error")):
        err = (data or {}).get("error") or {}
        # Meta's message, never the request URL: the URL carries the access token.
        raise GraphError(str(err.get("message") or f"HTTP {r.status_code}")[:300])
    return data


async def graph_post(client: httpx.AsyncClient, path: str, token: str, **params) -> Dict[str, Any]:
    params["access_token"] = token
    r = await client.post(f"{graph_base()}/{path.lstrip('/')}", data=params)
    try:
        data = r.json()
    except Exception:
        data = {}
    if r.status_code >= 400 or (isinstance(data, dict) and data.get("error")):
        err = (data or {}).get("error") or {}
        raise GraphError(str(err.get("message") or f"HTTP {r.status_code}")[:300])
    return data


# Permissions asked for by "Connect with Facebook" in Settings. Reading, plus
# pages_manage_metadata, which is what lets the ERP subscribe the Page to the app's webhook, and
# the two posting permissions (pages_manage_posts, instagram_content_publish) that let Marketing,
# Posts publish an approved post to the Page and to Instagram. pages_read_user_content and
# pages_manage_engagement let Marketing, Comments read comments on the Page and reply as the Page.
OAUTH_SCOPES = [
    "pages_show_list", "pages_read_engagement", "read_insights", "pages_manage_metadata",
    "instagram_basic", "instagram_manage_insights", "instagram_manage_comments",
    "leads_retrieval", "business_management",
    "pages_manage_posts", "instagram_content_publish",
    "pages_read_user_content", "pages_manage_engagement",
]


# Where each permission is switched on in the Meta app dashboard (Use cases, Customize). Facebook
# answers "Invalid Scopes" at sign-in for any permission the app hasn't added, and then signs the
# user in without it, so after connecting we read back what was granted and list what's missing.
PERMISSION_HOME = {
    "pages_show_list": "Manage everything on your Page",
    "pages_read_engagement": "Manage everything on your Page",
    "read_insights": "Manage everything on your Page",
    "pages_manage_metadata": "Manage everything on your Page",
    "business_management": "Manage everything on your Page",
    "instagram_basic": "Manage messaging & content on Instagram (API setup with Facebook Login)",
    "instagram_manage_insights": "Manage messaging & content on Instagram (API setup with Facebook Login)",
    "instagram_manage_comments": "Manage messaging & content on Instagram (API setup with Facebook Login)",
    "leads_retrieval": "Capture & manage ad leads with Marketing API",
    "pages_manage_posts": "Manage everything on your Page",
    "instagram_content_publish": "Manage messaging & content on Instagram (API setup with Facebook Login)",
    "pages_read_user_content": "Manage everything on your Page",
    "pages_manage_engagement": "Manage everything on your Page",
}

PERMISSION_PURPOSE = {
    "pages_show_list": "find the Page",
    "pages_read_engagement": "read Page posts and followers",
    "read_insights": "Page reach and views",
    "pages_manage_metadata": "live comments and ad leads from the Page",
    "business_management": "Pages owned by the business portfolio",
    "instagram_basic": "find the Instagram account and its posts",
    "instagram_manage_insights": "Instagram reach and views",
    "instagram_manage_comments": "live Instagram comments",
    "leads_retrieval": "turn Lead Ads into ERP leads",
    "pages_manage_posts": "post approved videos and photos to the Page",
    "instagram_content_publish": "post approved reels, photos and carousels to Instagram",
    "pages_read_user_content": "read comments on Page posts",
    "pages_manage_engagement": "reply to Page comments from Marketing, Comments",
}


def missing_permissions(perm_rows: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """From GET /me/permissions rows ({permission, status}), the ones the ERP asks for that
    weren't granted, each with where to add it in the Meta app and what it's for."""
    granted = {r.get("permission") for r in (perm_rows or []) if r.get("status") == "granted"}
    return [{"permission": p, "use_case": PERMISSION_HOME.get(p, ""), "for": PERMISSION_PURPOSE.get(p, "")}
            for p in OAUTH_SCOPES if p not in granted]


def oauth_dialog_url(app_id: str, redirect_uri: str, state: str, config_id: str = "") -> str:
    """Facebook's sign-in dialog. A Business-type app uses a Facebook Login for Business
    configuration (config_id) in place of a scope list."""
    from urllib.parse import urlencode
    q = {"client_id": app_id, "redirect_uri": redirect_uri, "state": state, "response_type": "code"}
    if config_id:
        q["config_id"] = config_id
    else:
        q["scope"] = ",".join(OAUTH_SCOPES)
    version = meta_env()["version"]
    return f"https://www.facebook.com/{version}/dialog/oauth?" + urlencode(q)


async def oauth_token(client: httpx.AsyncClient, **params) -> Dict[str, Any]:
    """GET /oauth/access_token (code exchange, or fb_exchange_token for a long-lived token)."""
    r = await client.get(f"{graph_base()}/oauth/access_token", params=params)
    try:
        data = r.json()
    except Exception:
        data = {}
    if r.status_code >= 400 or (isinstance(data, dict) and data.get("error")):
        err = (data or {}).get("error") or {}
        raise GraphError(str(err.get("message") or f"HTTP {r.status_code}")[:300])
    return data


# ------------------------------------------------------------------------------------------------
# Small helpers
# ------------------------------------------------------------------------------------------------

def mask_phone(v: Any) -> str:
    """Last four digits only. The dashboard needs to tell two chats apart, not to dial them."""
    d = "".join(ch for ch in str(v or "") if ch.isdigit())
    return f"…{d[-4:]}" if len(d) >= 4 else ""


def _ts_to_iso(v: Any) -> str:
    """Meta sends unix seconds (as int or str) on WhatsApp and Page events, ISO strings elsewhere."""
    if v is None or v == "":
        return datetime.now(timezone.utc).isoformat()
    try:
        return datetime.fromtimestamp(int(v), tz=timezone.utc).isoformat()
    except (TypeError, ValueError):
        s = str(v)
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00").replace("+0000", "+00:00")).isoformat()
        except ValueError:
            return datetime.now(timezone.utc).isoformat()


def _short(text: Any, n: int = 140) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def _day(iso: str) -> str:
    return (iso or "")[:10]


# ------------------------------------------------------------------------------------------------
# Webhooks -> events
# ------------------------------------------------------------------------------------------------

def normalize_webhook(body: Any) -> List[Dict[str, Any]]:
    """Turn one Meta webhook delivery into marketing event rows.

    Row shape: {channel, kind, at, ref, who, detail, extra}
      channel  whatsapp | facebook | instagram
      kind     wa_in (message received) | wa_out (message we sent) | wa_status (sent/delivered/
               read/failed receipt) | comment | mention | message | lead
      ref      Meta's own id for the thing, used to drop duplicates (Meta retries deliveries)

    WhatsApp message TEXT is deliberately not kept: the marketing view only needs to know that a
    chat came in and from whom, and the ERP's privacy page promises WhatsApp text is used for
    purchase orders only. Public comments on posts are kept (shortened) because they are public.
    """
    out: List[Dict[str, Any]] = []
    if not isinstance(body, dict):
        return out
    obj = str(body.get("object") or "")
    for entry in (body.get("entry") or []):
        if not isinstance(entry, dict):
            continue
        for change in (entry.get("changes") or []):
            if not isinstance(change, dict):
                continue
            field = str(change.get("field") or "")
            value = change.get("value") or {}
            if not isinstance(value, dict):
                continue
            if obj == "whatsapp_business_account":
                out.extend(_wa_events(field, value))
            elif obj == "page":
                out.extend(_page_events(field, value, entry))
            elif obj == "instagram":
                out.extend(_ig_events(field, value, entry))
        # Messenger / Instagram DMs arrive as entry.messaging[], not changes[].
        for m in (entry.get("messaging") or []):
            if not isinstance(m, dict) or not m.get("message"):
                continue
            msg = m.get("message") or {}
            if msg.get("is_echo"):
                continue
            out.append({
                "channel": "instagram" if obj == "instagram" else "facebook",
                "kind": "message",
                # Messaging timestamps are in milliseconds, unlike every other Meta event.
                "at": _ts_to_iso(int(m["timestamp"]) // 1000 if str(m.get("timestamp") or "").isdigit() else None),
                "ref": str(msg.get("mid") or ""),
                "who": "",
                "detail": "New direct message",
                "extra": {},
            })
    return out


def _wa_events(field: str, value: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    names = {}
    for c in (value.get("contacts") or []):
        if isinstance(c, dict):
            names[str(c.get("wa_id") or "")] = str(((c.get("profile") or {}).get("name")) or "")
    if field == "messages":
        for m in (value.get("messages") or []):
            if not isinstance(m, dict):
                continue
            frm = str(m.get("from") or "")
            yield {
                "channel": "whatsapp", "kind": "wa_in", "at": _ts_to_iso(m.get("timestamp")),
                "ref": str(m.get("id") or ""), "who": names.get(frm, ""),
                "detail": f"Message received ({m.get('type') or 'text'})",
                "extra": {"wa_key": frm[-10:], "phone_tail": mask_phone(frm)},
            }
        for s in (value.get("statuses") or []):
            if not isinstance(s, dict):
                continue
            st = str(s.get("status") or "")
            yield {
                "channel": "whatsapp", "kind": "wa_status", "at": _ts_to_iso(s.get("timestamp")),
                # One message gets several receipts (sent, delivered, read): the status is part of
                # the id so each receipt is kept once.
                "ref": f"{s.get('id') or ''}:{st}", "who": "",
                "detail": st, "extra": {"status": st, "message_id": str(s.get("id") or "")},
            }
    elif field in ("smb_message_echoes", "message_echoes"):
        for m in (value.get("message_echoes") or value.get("messages") or []):
            if not isinstance(m, dict):
                continue
            yield {
                "channel": "whatsapp", "kind": "wa_out", "at": _ts_to_iso(m.get("timestamp")),
                "ref": str(m.get("id") or ""), "who": "",
                "detail": "Message sent", "extra": {"phone_tail": mask_phone(m.get("to"))},
            }


def _page_events(field: str, value: Dict[str, Any], entry: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    if field == "feed":
        item = str(value.get("item") or "")
        verb = str(value.get("verb") or "")
        if verb != "add" or item not in ("comment", "post", "reaction", "share"):
            return
        frm = value.get("from") or {}
        page_id = str(entry.get("id") or "")
        if str(frm.get("id") or "") == page_id:
            return  # our own post or our own reply
        ref = str(value.get("comment_id") or value.get("post_id") or value.get("reaction_type") or "")
        if item == "reaction":
            ref = f"{value.get('post_id') or ''}:{frm.get('id') or ''}:{value.get('reaction_type') or ''}"
        yield {
            "channel": "facebook", "kind": "comment" if item == "comment" else item,
            "at": _ts_to_iso(value.get("created_time")), "ref": ref,
            "who": str(frm.get("name") or ""),
            "detail": _short(value.get("message")) or {"reaction": "Reacted to a post", "share": "Shared a post", "post": "Posted on the Page"}.get(item, ""),
            "extra": {"post_id": str(value.get("post_id") or "")},
        }
    elif field == "leadgen":
        yield {
            "channel": "facebook", "kind": "lead", "at": _ts_to_iso(value.get("created_time")),
            "ref": str(value.get("leadgen_id") or ""), "who": "",
            "detail": "Lead Ad form filled",
            "extra": {"leadgen_id": str(value.get("leadgen_id") or ""), "form_id": str(value.get("form_id") or ""),
                      "ad_id": str(value.get("ad_id") or ""), "page_id": str(value.get("page_id") or entry.get("id") or "")},
        }
    elif field == "mention":
        yield {
            "channel": "facebook", "kind": "mention", "at": _ts_to_iso(value.get("created_time")),
            "ref": str(value.get("post_id") or value.get("comment_id") or ""), "who": "",
            "detail": _short(value.get("message")) or "The Page was mentioned", "extra": {},
        }


def _ig_events(field: str, value: Dict[str, Any], entry: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    if field in ("comments", "live_comments"):
        frm = value.get("from") or {}
        yield {
            "channel": "instagram", "kind": "comment", "at": _ts_to_iso(entry.get("time")),
            "ref": str(value.get("id") or ""), "who": str(frm.get("username") or ""),
            "detail": _short(value.get("text")), "extra": {"media_id": str((value.get("media") or {}).get("id") or "")},
        }
    elif field == "mentions":
        yield {
            "channel": "instagram", "kind": "mention", "at": _ts_to_iso(entry.get("time")),
            "ref": str(value.get("media_id") or value.get("comment_id") or ""), "who": "",
            "detail": "The account was mentioned", "extra": {},
        }


def lead_fields(lead: Dict[str, Any]) -> Dict[str, str]:
    """Map a Graph API lead (field_data list) onto the ERP Lead model. Forms use free field names,
    so match loosely and keep everything else in the notes."""
    picked = {"name": "", "phone": "", "email": "", "company": ""}
    extra = []
    for f in (lead.get("field_data") or []):
        key = str(f.get("name") or "").lower()
        val = ", ".join(str(v) for v in (f.get("values") or []) if v is not None)
        if not val:
            continue
        if key in ("full_name", "name") or ("name" in key and "company" not in key and not picked["name"]):
            picked["name"] = picked["name"] or val
        elif "phone" in key or "mobile" in key or "whatsapp" in key:
            picked["phone"] = picked["phone"] or val
        elif "email" in key:
            picked["email"] = picked["email"] or val
        elif "company" in key or "business" in key or "organi" in key:
            picked["company"] = picked["company"] or val
        else:
            extra.append(f"{f.get('name')}: {val}")
    if not picked["name"]:
        first, last = "", ""
        for f in (lead.get("field_data") or []):
            if f.get("name") == "first_name":
                first = " ".join(f.get("values") or [])
            if f.get("name") == "last_name":
                last = " ".join(f.get("values") or [])
        picked["name"] = (first + " " + last).strip() or "Facebook / Instagram lead"
    picked["requirement"] = "\n".join(extra)
    src = []
    for k in ("ad_name", "campaign_name", "form_id"):
        if lead.get(k):
            src.append(f"{k.replace('_', ' ')}: {lead[k]}")
    picked["notes"] = "From a Meta Lead Ad. " + "; ".join(src)
    return picked


# ------------------------------------------------------------------------------------------------
# Graph API snapshot (followers, reach, recent posts)
# ------------------------------------------------------------------------------------------------

def _series_from(data: List[Dict[str, Any]]) -> Dict[str, float]:
    """{YYYY-MM-DD: value} from an insights response with daily values."""
    out: Dict[str, float] = {}
    for row in data or []:
        for v in (row.get("values") or []):
            val = v.get("value")
            if isinstance(val, (int, float)):
                # end_time marks the END of the day measured (midnight Pacific time, so 07:00 or
                # 08:00 UTC on the next date). The day measured is the date before it.
                try:
                    end = datetime.fromisoformat(str(v.get("end_time")).replace("+0000", "+00:00"))
                    day = (end - timedelta(days=1)).date().isoformat()
                except ValueError:
                    continue
                out[day] = out.get(day, 0) + val
    return out


def _total_from(data: List[Dict[str, Any]]) -> Optional[float]:
    for row in data or []:
        tv = row.get("total_value")
        if isinstance(tv, dict) and isinstance(tv.get("value"), (int, float)):
            return tv["value"]
    return None


async def _first_series(client, obj_id, token, metrics, since, until, unavailable) -> Tuple[str, Dict[str, float]]:
    for m in metrics:
        try:
            d = await graph_get(client, f"{obj_id}/insights", token, metric=m, period="day",
                                since=since, until=until)
            s = _series_from(d.get("data") or [])
            if s:
                return m, s
            unavailable.append({"metric": m, "reason": "no data returned"})
        except GraphError as e:
            unavailable.append({"metric": m, "reason": str(e)})
    return "", {}


async def resolve_ids(client: httpx.AsyncClient, env: Dict[str, str]) -> Dict[str, str]:
    """Page id, Page token, Instagram id.

    When the Page was connected from Settings (Connect with Facebook), env carries the Page's own
    token, which does not expire, and it is used directly. Otherwise the Page token is asked for
    with the user or system-user token on each read and never stored."""
    token = env["token"]
    page_id = env["page_id"]
    page_token = ""
    page_name = ""
    if env.get("page_token") and page_id:
        d = await graph_get(client, page_id, env["page_token"], fields="name,instagram_business_account")
        ig_id = env.get("ig_user_id") or str(((d.get("instagram_business_account") or {}).get("id")) or "")
        return {"page_id": page_id, "page_token": env["page_token"], "page_name": str(d.get("name") or ""),
                "ig_user_id": ig_id}
    if page_id:
        d = await graph_get(client, page_id, token, fields="name,access_token,instagram_business_account")
    else:
        acc = await graph_get(client, "me/accounts", token, fields="id,name,access_token,instagram_business_account", limit=5)
        rows = acc.get("data") or []
        if not rows:
            raise GraphError("The token can't see any Facebook Page. Assign the Page to the system user in Business Settings.")
        d = rows[0]
        page_id = str(d.get("id") or "")
    page_token = str(d.get("access_token") or "") or token
    page_name = str(d.get("name") or "")
    ig_id = env["ig_user_id"] or str(((d.get("instagram_business_account") or {}).get("id")) or "")
    return {"page_id": page_id, "page_token": page_token, "page_name": page_name, "ig_user_id": ig_id}


async def fetch_snapshot(days: int = 28, client: Optional[httpx.AsyncClient] = None,
                         now: Optional[datetime] = None, env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Live numbers from the Graph API. Raises GraphError only if nothing at all can be read."""
    env = env or meta_env()
    if not (env.get("token") or env.get("page_token")):
        raise GraphError("Meta is not connected yet")
    own = client is None
    client = client or httpx.AsyncClient(timeout=20)
    now = now or datetime.now(timezone.utc)
    until = int(now.timestamp())
    since = int((now - timedelta(days=min(days, 30))).timestamp())  # Meta caps a range at 30 days
    try:
        ids = await resolve_ids(client, env)
        fb: Dict[str, Any] = {"connected": False, "unavailable": []}
        ig: Dict[str, Any] = {"connected": False, "unavailable": []}

        if ids["page_id"]:
            pt = ids["page_token"]
            try:
                info = await graph_get(client, ids["page_id"], pt, fields="name,followers_count,fan_count,link")
                fb.update(connected=True, id=ids["page_id"], name=info.get("name") or ids["page_name"],
                          followers=info.get("followers_count") or info.get("fan_count") or 0,
                          link=info.get("link") or "")
            except GraphError as e:
                fb["error"] = str(e)
            if fb["connected"]:
                r_metric, reach = await _first_series(client, ids["page_id"], pt,
                    _csv_env("META_FB_REACH_METRICS", DEFAULT_FB_REACH_METRICS), since, until, fb["unavailable"])
                e_metric, engage = await _first_series(client, ids["page_id"], pt,
                    _csv_env("META_FB_ENGAGE_METRICS", DEFAULT_FB_ENGAGE_METRICS), since, until, fb["unavailable"])
                fb["metrics_used"] = {"reach": r_metric, "engagement": e_metric}
                fb["series"] = _merge_series({"reach": reach, "engagement": engage}, since_days=days, now=now)
                fb["reach"] = sum(reach.values()) if reach else None
                fb["engagement"] = sum(engage.values()) if engage else None
                try:
                    posts = await graph_get(client, f"{ids['page_id']}/posts", pt, limit=6,
                        fields="id,message,created_time,permalink_url,full_picture,comments.summary(true).limit(0),reactions.summary(true).limit(0),shares")
                    fb["posts"] = [{
                        "id": p.get("id"), "text": _short(p.get("message"), 120), "at": p.get("created_time"),
                        "link": p.get("permalink_url") or "", "image": p.get("full_picture") or "",
                        "likes": ((p.get("reactions") or {}).get("summary") or {}).get("total_count", 0),
                        "comments": ((p.get("comments") or {}).get("summary") or {}).get("total_count", 0),
                        "shares": (p.get("shares") or {}).get("count", 0),
                    } for p in (posts.get("data") or [])]
                except GraphError as e:
                    fb["unavailable"].append({"metric": "posts", "reason": str(e)})

        if ids["ig_user_id"]:
            pt = ids["page_token"]
            try:
                info = await graph_get(client, ids["ig_user_id"], pt, fields="username,followers_count,media_count")
                ig.update(connected=True, id=ids["ig_user_id"], username=info.get("username") or "",
                          followers=info.get("followers_count") or 0, media_count=info.get("media_count") or 0)
            except GraphError as e:
                ig["error"] = str(e)
            if ig["connected"]:
                totals = {}
                for m in _csv_env("META_IG_METRICS", DEFAULT_IG_METRICS):
                    try:
                        d = await graph_get(client, f"{ids['ig_user_id']}/insights", pt, metric=m, period="day",
                                            metric_type="total_value", since=since, until=until)
                        totals[m] = _total_from(d.get("data") or [])
                    except GraphError as e:
                        ig["unavailable"].append({"metric": m, "reason": str(e)})
                ig["totals"] = totals
                _, reach = await _first_series(client, ids["ig_user_id"], pt, ["reach"], since, until, ig["unavailable"])
                ig["series"] = _merge_series({"reach": reach}, since_days=days, now=now)
                try:
                    media = await graph_get(client, f"{ids['ig_user_id']}/media", pt, limit=6,
                        fields="id,caption,media_type,permalink,timestamp,like_count,comments_count,thumbnail_url,media_url")
                    ig["posts"] = [{
                        "id": p.get("id"), "text": _short(p.get("caption"), 120), "at": p.get("timestamp"),
                        "link": p.get("permalink") or "", "type": p.get("media_type") or "",
                        "image": p.get("thumbnail_url") or (p.get("media_url") if p.get("media_type") != "VIDEO" else "") or "",
                        "likes": p.get("like_count") or 0, "comments": p.get("comments_count") or 0,
                    } for p in (media.get("data") or [])]
                except GraphError as e:
                    ig["unavailable"].append({"metric": "posts", "reason": str(e)})

        if not fb["connected"] and not ig["connected"]:
            raise GraphError(fb.get("error") or ig.get("error") or "No Page or Instagram account found for this token")
        return {"facebook": fb, "instagram": ig, "fetched_at": now.isoformat(), "days": days}
    finally:
        if own:
            await client.aclose()


def _merge_series(named: Dict[str, Dict[str, float]], since_days: int, now: datetime) -> List[Dict[str, Any]]:
    days = [(now - timedelta(days=i)).date().isoformat() for i in range(since_days, 0, -1)]
    return [{"date": d, **{k: (v or {}).get(d, 0) for k, v in named.items()}} for d in days]


# ------------------------------------------------------------------------------------------------
# WhatsApp numbers from stored events
# ------------------------------------------------------------------------------------------------

def whatsapp_summary(events: List[Dict[str, Any]], days: int, now: Optional[datetime] = None,
                     supplier_keys: Optional[set] = None) -> Dict[str, Any]:
    """Counts for the last `days` days from db.marketing_events rows of channel whatsapp.
    supplier_keys: last-10-digit numbers of known suppliers, so supplier replies to purchase
    orders aren't counted as customer enquiries."""
    now = now or datetime.now(timezone.utc)
    start = (now - timedelta(days=days)).isoformat()
    supplier_keys = supplier_keys or set()
    day_list = [(now - timedelta(days=i)).date().isoformat() for i in range(days - 1, -1, -1)]
    per_day = {d: {"date": d, "received": 0, "sent": 0} for d in day_list}
    chats, enquiry_chats, received, sent = set(), set(), 0, 0
    sent_ids, delivered, read, failed = set(), set(), set(), set()
    for e in events:
        if e.get("channel") != "whatsapp" or (e.get("at") or "") < start:
            continue
        k, d = e.get("kind"), _day(e.get("at"))
        if k == "wa_in":
            received += 1
            key = (e.get("extra") or {}).get("wa_key") or ""
            chats.add(key)
            if key and key not in supplier_keys:
                enquiry_chats.add(key)
            if d in per_day:
                per_day[d]["received"] += 1
        elif k == "wa_out":
            sent += 1
            if d in per_day:
                per_day[d]["sent"] += 1
        elif k == "wa_status":
            ex = e.get("extra") or {}
            mid, st = ex.get("message_id"), ex.get("status")
            if st == "sent":
                sent_ids.add(mid)
            elif st == "delivered":
                delivered.add(mid); sent_ids.add(mid)
            elif st == "read":
                read.add(mid); delivered.add(mid); sent_ids.add(mid)
            elif st == "failed":
                failed.add(mid)
    base = len(sent_ids) or 0
    return {
        "received": received, "sent": sent, "chats": len(chats), "enquiry_chats": len(enquiry_chats),
        "delivered_rate": round(100 * len(delivered) / base, 1) if base else None,
        "read_rate": round(100 * len(read) / base, 1) if base else None,
        "failed": len(failed), "series": list(per_day.values()),
    }


# ------------------------------------------------------------------------------------------------
# Sample data, shown (and labelled) until Meta is connected
# ------------------------------------------------------------------------------------------------

def sample_dashboard(days: int = 28, now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    rnd = random.Random(42)
    dates = [(now - timedelta(days=i)).date().isoformat() for i in range(days, 0, -1)]
    fb_series = [{"date": d, "reach": rnd.randint(180, 900), "engagement": rnd.randint(8, 60)} for d in dates]
    ig_series = [{"date": d, "reach": rnd.randint(250, 1400)} for d in dates]
    wa_series = [{"date": d, "received": rnd.randint(3, 22), "sent": rnd.randint(2, 18)} for d in dates[-7:]]
    post = lambda i, t, l, c: {"id": f"s{i}", "text": t, "at": (now - timedelta(days=i * 3)).isoformat(),
                               "link": "", "image": "", "likes": l, "comments": c}
    return {
        "sample": True,
        "facebook": {"connected": True, "name": "Denplex Engineering (sample)", "followers": 1240,
                     "reach": sum(r["reach"] for r in fb_series), "engagement": sum(r["engagement"] for r in fb_series),
                     "series": fb_series, "unavailable": [],
                     "posts": [post(1, "5-axis machining of an aluminium manifold block", 46, 7),
                               post(2, "Hydraulic fixture for a pump housing, ready for dispatch", 31, 4),
                               post(3, "Inside the Santej shop: our new trunnion setup", 58, 12)]},
        "instagram": {"connected": True, "username": "denplex.sample", "followers": 2310, "media_count": 84,
                      "totals": {"reach": sum(r["reach"] for r in ig_series), "views": 41200,
                                 "accounts_engaged": 612, "total_interactions": 1890, "profile_links_taps": 74},
                      "series": ig_series, "unavailable": [],
                      "posts": [post(1, "Reel: roughing to finish in 40 seconds", 212, 19),
                                post(2, "Carousel: 6 fixture design rules we follow", 148, 11),
                                post(4, "Before and after deburring", 96, 5)]},
        "whatsapp": {"connected": True, "received": sum(r["received"] for r in wa_series),
                     "sent": sum(r["sent"] for r in wa_series), "chats": 23, "enquiry_chats": 14,
                     "delivered_rate": 97.4, "read_rate": 81.2, "failed": 1, "series": wa_series},
        "activity": [
            {"channel": "instagram", "kind": "comment", "at": (now - timedelta(minutes=4)).isoformat(), "who": "cnc_buyer_pune", "detail": "What is your lead time for 200 pcs?"},
            {"channel": "whatsapp", "kind": "wa_in", "at": (now - timedelta(minutes=11)).isoformat(), "who": "Ramesh", "detail": "Message received (text)", "extra": {"phone_tail": "…4417"}},
            {"channel": "facebook", "kind": "lead", "at": (now - timedelta(minutes=38)).isoformat(), "who": "", "detail": "Lead Ad form filled"},
            {"channel": "facebook", "kind": "comment", "at": (now - timedelta(hours=2)).isoformat(), "who": "Mehul Shah", "detail": "Do you do jig and fixture design?"},
            {"channel": "instagram", "kind": "mention", "at": (now - timedelta(hours=5)).isoformat(), "who": "", "detail": "The account was mentioned"},
        ],
        "leads": {"meta_ads": 9, "recent": [
            {"name": "Sample lead A", "company": "Sample Pumps Pvt Ltd", "created_at": (now - timedelta(minutes=38)).isoformat(), "status": "new"},
            {"name": "Sample lead B", "company": "", "created_at": (now - timedelta(days=2)).isoformat(), "status": "contacted"},
        ]},
        "days": days, "fetched_at": now.isoformat(),
    }
