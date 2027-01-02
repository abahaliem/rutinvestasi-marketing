"""Pantau postingan influencer/akun investasi dan siapkan draft balasan untuk disetujui manusia.

Untuk tiap akun di daftar pantauan (menu Lead di dashboard):
1. Ambil postingan baru (WATCH_DAYS hari terakhir).
2. Opsional: draft SATU komentar dari akun kita di postingan itu (tambah tips yang berguna).
3. Baca komentar orang di postingan itu, saring yang relevan (curhat/tanya soal mencatat atau
   memantau investasi), nilai dengan AI, lalu tulis draft balasan.
Semua draft masuk menu Lead sebagai "Pantauan"; TIDAK ADA yang dikirim otomatis. Membalas orang
asing di postingan orang lain secara otomatis melanggar aturan X, Threads, dan YouTube.

Sumber resmi:
- YouTube: channels (forHandle) -> playlist uploads -> commentThreads.
- Threads : profile_posts (izin threads_profile_discovery, App Review) -> replies.
- X       : users/by/username -> users/:id/tweets -> search `conversation_id:` (paket berbayar).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Callable

import httpx

from .. import guardrails
from ..config import get_settings
from ..db import DB
from ..notify import telegram
from ..publish import meta, youtube
from ..publish.bluesky import BlueskyClient
from ..publish.oauth import TH_GRAPH, threads_token, youtube_token
from ..publish.x import XClient
from . import hunter
from .search import MONEY, is_candidate

log = logging.getLogger(__name__)

PLATFORMS = ("x", "threads", "youtube", "bluesky")
PLATFORM_LABEL = {"x": "X", "threads": "Threads", "youtube": "YouTube", "bluesky": "Bluesky"}
REPLY_LIMIT = {"x": 260, "threads": 480, "youtube": 600, "bluesky": 300}
MIN_SCORE = 6
MAX_POSTS_PER_ACCOUNT = 3


def _since() -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=get_settings().watch_days)


# ------------------------------------------------------------ postingan per platform
# post: {"id", "text", "url", "author"}; komentar: {"id", "author", "text", "url"}

def youtube_posts(db: DB, handle: str) -> list[dict]:
    tok = youtube_token(db)
    auth = {"Authorization": f"Bearer {tok['access_token']}"}
    key = f"yt_uploads:{handle}"
    uploads = db.get(key)
    if not uploads:
        params = {"part": "contentDetails"}
        params.update({"id": handle} if handle.startswith("UC") else {"forHandle": "@" + handle.lstrip("@")})
        r = httpx.get(f"{youtube.API}/channels", params=params, headers=auth, timeout=30)
        items = r.json().get("items", []) if r.status_code < 400 else []
        if not items:
            raise RuntimeError(f"channel YouTube '{handle}' tidak ditemukan")
        uploads = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        db.set(key, uploads)
    r = httpx.get(f"{youtube.API}/playlistItems", params={
        "part": "snippet,contentDetails", "playlistId": uploads, "maxResults": MAX_POSTS_PER_ACCOUNT,
    }, headers=auth, timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(f"YouTube playlist gagal: {r.text[:300]}")
    out = []
    for it in r.json().get("items", []):
        published = it["contentDetails"].get("videoPublishedAt")
        if published and datetime.fromisoformat(published.replace("Z", "+00:00")) < _since():
            continue
        vid = it["contentDetails"]["videoId"]
        sn = it["snippet"]
        out.append({"id": vid, "text": f"{sn.get('title', '')}\n{sn.get('description', '')[:500]}",
                    "url": f"https://www.youtube.com/watch?v={vid}", "author": sn.get("channelTitle", handle)})
    return out


def youtube_post_comments(db: DB, post: dict) -> list[dict]:
    return [c for c in youtube.youtube_comments(db, post["id"]) if not c["own"]]


def threads_posts(db: DB, handle: str) -> list[dict]:
    tok = threads_token(db)
    r = httpx.get(f"{TH_GRAPH}/v1.0/profile_posts", params={
        "username": handle.lstrip("@"), "fields": "id,text,permalink,username,timestamp,has_replies",
        "since": int(_since().timestamp()), "limit": MAX_POSTS_PER_ACCOUNT, "access_token": tok["access_token"],
    }, timeout=30)
    return [{"id": p["id"], "text": p.get("text", ""), "url": p.get("permalink", ""),
             "author": p.get("username", handle)}
            for p in meta._check(r, "Threads profile_posts").get("data", []) if p.get("text")]


def threads_post_comments(db: DB, post: dict) -> list[dict]:
    return [c for c in meta.threads_comments(db, post["id"]) if not c["own"] and c["author"] != post["author"]]


def x_posts(db: DB, handle: str) -> list[dict]:
    x = XClient(db)
    key = f"x_user_id:{handle}"
    uid = db.get(key)
    if not uid:
        uid = x._req("GET", f"/users/by/username/{handle.lstrip('@')}")["data"]["id"]
        db.set(key, uid)
    resp = x._req("GET", f"/users/{uid}/tweets", params={
        "max_results": 5, "exclude": "replies,retweets",
        "start_time": _since().strftime("%Y-%m-%dT%H:%M:%SZ"),
    })
    return [{"id": t["id"], "text": t["text"], "url": XClient.url(handle.lstrip("@"), t["id"]),
             "author": handle.lstrip("@")} for t in resp.get("data", [])[:MAX_POSTS_PER_ACCOUNT]]


def x_post_comments(db: DB, post: dict) -> list[dict]:
    x = XClient(db)
    replies = x.search_recent(f"conversation_id:{post['id']} -is:retweet")
    return [{"id": t["id"], "author": t["username"], "text": t["text"], "url": XClient.url(t["username"], t["id"])}
            for t in replies if t["username"].lower() not in (post["author"].lower(), x.username.lower())]


def bluesky_posts(db: DB, handle: str) -> list[dict]:
    return BlueskyClient(db).author_posts(handle, _since(), MAX_POSTS_PER_ACCOUNT)


def bluesky_post_comments(db: DB, post: dict) -> list[dict]:
    return [c for c in BlueskyClient(db).replies(post["id"]) if c["author"] != post["author"]]


SOURCES: dict[str, tuple[str, Callable[[DB, str], list[dict]], Callable[[DB, dict], list[dict]]]] = {
    "youtube": ("youtube", youtube_posts, youtube_post_comments),
    "threads": ("threads", threads_posts, threads_post_comments),
    "x": ("x", x_posts, x_post_comments),
    "bluesky": ("bluesky", bluesky_posts, bluesky_post_comments),
}


# ------------------------------------------------------------ draft

def _draft(db: DB, platform: str, kind: str, item_id: str, url: str, author: str, text: str,
           reason: str, score: int = 0) -> bool:
    """Simpan lead + draft. Kembalikan True bila draft baru dibuat."""
    lead_id = db.add_lead(platform, item_id, kind, url, author, text)
    if lead_id is None:
        return False
    reply = hunter.draft_reply(author, text, kind)
    draft = reply.text.strip()[:REPLY_LIMIT[platform]]
    issues = guardrails.check_text(draft)
    if platform == "x":
        issues += guardrails.check_x_posts([draft])
    note = (" · ditahan: " + "; ".join(issues)) if issues else ""
    db.update_lead(lead_id, status="pending", score=score, reason=reason + note, draft=draft)
    return True


def scan_account(db: DB, w: dict) -> int:
    platform = w["platform"]
    token_platform, fetch_posts, fetch_comments = SOURCES[platform]
    if not db.load_token(token_platform):
        return 0
    s = get_settings()
    new = 0
    day_ago = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
    who = w["label"] or w["handle"]
    for post in fetch_posts(db, w["handle"]):
        where = f"di postingan {who}: {post['url']}"
        # Paling banyak satu komentar kita per akun per 24 jam, hanya di postingan soal uang.
        if s.watch_post_comment and MONEY.search(post["text"]) \
                and not db.recent_lead(platform, "watch_post", post["author"], day_ago) and _draft(db, platform, "watch_post", post["id"], post["url"], post["author"],
                                           post["text"], f"Komentar kita {where}"):
            new += 1
        try:
            comments = fetch_comments(db, post)
        except Exception as e:
            log.warning("baca komentar %s %s gagal: %s", platform, post["id"], e)
            continue
        for c in comments:
            if not is_candidate(c["text"]):
                continue
            seen = f"watch_seen:{platform}:{c['id']}"
            if db.get(seen):
                continue  # sudah dinilai sebelumnya
            db.set(seen, "1")
            sc = hunter.score_post(c["text"])
            if not sc.relevant or sc.score < MIN_SCORE:
                continue
            if _draft(db, platform, "watch", c["id"], c["url"], c["author"], c["text"],
                      f"{sc.reason} ({where})", sc.score):
                new += 1
    return new


def scan_watchlist(db: DB) -> None:
    """Periksa semua akun aktif. Satu ringkasan Telegram per putaran (bukan per komentar)."""
    if not get_settings().watch_enabled:
        return
    total, per = 0, []
    for w in db.watchlist(active_only=True):
        try:
            n = scan_account(db, w)
        except Exception as e:
            log.warning("pantau %s %s gagal: %s", w["platform"], w["handle"], e)
            continue
        if n:
            total += n
            per.append(f"- {PLATFORM_LABEL[w['platform']]} {w['label'] or w['handle']}: {n}")
    if total:
        telegram.send(f"👀 {total} draft baru dari akun yang dipantau\n" + "\n".join(per)
                      + "\n\nCek dan kirim dari menu Lead di dashboard.")
