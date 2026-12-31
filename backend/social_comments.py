"""Comments on the Denplex Facebook Page and Instagram account, and replies to them.

Added Dec 2026. Reads recent comments with the Page's own token, writes a suggested reply, and
posts a reply that a person pressed Reply on in the ERP. No database here: storage and the routes
are in server.py, under "Marketing: comments".

Meta permissions: pages_read_user_content (read who commented and what), pages_manage_engagement
(reply as the Page), instagram_manage_comments (read and reply on Instagram).
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

import httpx

from meta_marketing import graph_get, graph_post, _ts_to_iso

MAX_REPLY = 2000          # Facebook takes more; Instagram stops at 2,200. Keep replies short anyway.
PLATFORMS = ("facebook", "instagram")
NEEDS = {
    "facebook": ("pages_read_user_content", "pages_manage_engagement"),
    "instagram": ("instagram_manage_comments",),
}


def _short(v: Any, n: int) -> str:
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def clean_reply(text: str) -> str:
    t = (text or "").strip()
    if not t:
        raise ValueError("Write a reply first.")
    if len(t) > MAX_REPLY:
        raise ValueError(f"Keep the reply under {MAX_REPLY} characters.")
    return t


def _fb_row(c: Dict[str, Any], post: Dict[str, Any], page_id: str) -> Optional[Dict[str, Any]]:
    who = c.get("from") or {}
    if str(who.get("id") or "") == page_id:           # the Page's own comment
        return None
    replies = []
    for r in ((c.get("comments") or {}).get("data") or []):
        rw = r.get("from") or {}
        replies.append({"id": str(r.get("id") or ""), "author": str(rw.get("name") or "Someone"),
                        "text": _short(r.get("message"), 600), "at": _ts_to_iso(r.get("created_time")),
                        "by_us": str(rw.get("id") or "") == page_id})
    return {
        "platform": "facebook", "id": str(c.get("id") or ""), "post_id": str(post.get("id") or ""),
        "post_text": _short(post.get("message"), 160), "post_link": str(post.get("permalink_url") or ""),
        "link": str(c.get("permalink_url") or post.get("permalink_url") or ""),
        "author": str(who.get("name") or "Someone"), "text": _short(c.get("message"), 1000),
        "at": _ts_to_iso(c.get("created_time")), "replies": replies,
        "answered": any(r["by_us"] for r in replies),
    }


def _ig_row(c: Dict[str, Any], media: Dict[str, Any], username: str) -> Optional[Dict[str, Any]]:
    me = (username or "").lower()
    if me and str(c.get("username") or "").lower() == me:
        return None
    replies = []
    for r in ((c.get("replies") or {}).get("data") or []):
        u = str(r.get("username") or "")
        replies.append({"id": str(r.get("id") or ""), "author": u or "Someone", "text": _short(r.get("text"), 600),
                        "at": _ts_to_iso(r.get("timestamp")), "by_us": bool(me) and u.lower() == me})
    return {
        "platform": "instagram", "id": str(c.get("id") or ""), "post_id": str(media.get("id") or ""),
        "post_text": _short(media.get("caption"), 160), "post_link": str(media.get("permalink") or ""),
        "link": str(media.get("permalink") or ""),
        "author": str(c.get("username") or "Someone"), "text": _short(c.get("text"), 1000),
        "at": _ts_to_iso(c.get("timestamp")), "replies": replies,
        "answered": any(r["by_us"] for r in replies),
    }


async def facebook_comments(client: httpx.AsyncClient, page_id: str, page_token: str, posts: int = 15) -> List[Dict[str, Any]]:
    d = await graph_get(
        client, f"{page_id}/published_posts", page_token, limit=posts,
        fields=("id,message,permalink_url,created_time,"
                "comments.limit(25).order(reverse_chronological).filter(toplevel)"
                "{id,message,from,created_time,permalink_url,comments.limit(10){id,message,from,created_time}}"))
    rows = []
    for p in d.get("data") or []:
        for c in ((p.get("comments") or {}).get("data") or []):
            row = _fb_row(c, p, page_id)
            if row and row["id"]:
                rows.append(row)
    return rows


async def instagram_comments(client: httpx.AsyncClient, ig_user_id: str, page_token: str, posts: int = 15) -> List[Dict[str, Any]]:
    me = await graph_get(client, ig_user_id, page_token, fields="username")
    username = str(me.get("username") or "")
    d = await graph_get(
        client, f"{ig_user_id}/media", page_token, limit=posts,
        fields="id,caption,permalink,timestamp,comments.limit(25){id,text,username,timestamp,replies{id,text,username,timestamp}}")
    rows = []
    for m in d.get("data") or []:
        for c in ((m.get("comments") or {}).get("data") or []):
            row = _ig_row(c, m, username)
            if row and row["id"]:
                rows.append(row)
    return rows


async def post_reply(client: httpx.AsyncClient, platform: str, comment_id: str, page_token: str, text: str) -> str:
    """Posts the reply publicly as the Page or the Instagram account. Returns the new reply's id."""
    text = clean_reply(text)
    if platform == "facebook":
        r = await graph_post(client, f"{comment_id}/comments", page_token, message=text)
    elif platform == "instagram":
        r = await graph_post(client, f"{comment_id}/replies", page_token, message=text)
    else:
        raise ValueError("Replies work on Facebook and Instagram.")
    return str(r.get("id") or "")


def sort_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Unanswered first, then newest first."""
    newest = sorted(rows, key=lambda r: r.get("at") or "", reverse=True)
    return sorted(newest, key=lambda r: bool(r.get("answered")))


def reply_prompt(row: Dict[str, Any], profile: Dict[str, Any], contact_email: str) -> str:
    company = profile.get("company") or "Denplex Engineering Company"
    website = profile.get("website") or ""
    contact = []
    if contact_email:
        contact.append(f"email {contact_email}")
    if website:
        contact.append(f"website {website}")
    earlier = "\n".join(f"- {r['author']}{' (us)' if r.get('by_us') else ''}: {r['text']}" for r in row.get("replies") or [])
    return f"""You write replies to comments on {company}'s {row['platform'].title()} posts. {company} is an Indian engineering company in Ahmedabad-Gandhinagar: CNC machining (3, 4 and 5 axis), jig and fixture design and manufacture, design engineering and 3D printing.

Write one reply, in the company's voice ("we"), professional and warm.
Rules:
- Reply in the same language and style as the comment (English, Hindi, Gujarati or Hinglish).
- One to three short sentences. No hashtags. At most one emoji, and only if the comment is casual.
- Never give prices, lead times, discounts or promises. Never claim a certification, client or machine that isn't named above.
- If they ask how to reach us, ask for a quote, or describe a job, invite them to send details{' to ' + ' or '.join(contact) if contact else ''}.
- A thank-you or praise gets a short thanks. A question gets a direct answer only if it's general knowledge about jigs, fixtures or machining.
- If the comment is spam, abusive or needs no reply, answer exactly: NO_REPLY

The post said: {row.get('post_text') or '(no caption)'}
{row['author']} commented: {row['text']}
{('Replies so far:' + chr(10) + earlier) if earlier else ''}

Answer with the reply text only."""


def parse_reply(raw: str) -> str:
    t = (raw or "").strip().strip('"').strip()
    if t.startswith("{"):
        try:
            t = str(json.loads(t).get("reply") or "")
        except Exception:
            pass
    if "NO_REPLY" in t:
        return ""
    return t[:MAX_REPLY]
