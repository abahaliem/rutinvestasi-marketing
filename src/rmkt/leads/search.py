"""Pencarian lead di Threads, YouTube, dan Instagram (X ada di `hunter.scan_search`).

Mencari orang yang curhat soal mencatat/memantau investasi, menilai dengan AI, lalu menulis
draft balasan. Balasan ke orang asing TIDAK PERNAH dikirim otomatis: draft masuk menu Lead dan
Telegram, lalu manusia yang menekan Kirim. Aturan otomasi platform melarang balasan otomatis
ke orang yang tidak berinteraksi dengan akun kita.

- Threads : Keyword Search API (izin `threads_keyword_search`, perlu App Review). Balas lewat API.
- YouTube : cari video bertema keuangan, baca komentarnya, saring kata kunci. Balas lewat API.
- Instagram: Hashtag Search (fitur Instagram Public Content Access, perlu App Review), maks 30
  hashtag unik per 7 hari. Instagram tidak mengizinkan komentar ke postingan orang lain lewat API,
  jadi balasan dikirim MANUAL: buka tautannya, tempel draft, lalu tandai "sudah dibalas".
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Callable

import httpx

from .. import guardrails
from ..config import get_settings
from ..db import DB
from ..notify import telegram
from ..publish import meta, youtube
from ..publish.bluesky import BlueskyClient
from ..publish.oauth import TH_GRAPH, instagram_token, meta_graph, threads_token, youtube_token
from . import hunter

log = logging.getLogger(__name__)

THREADS_QUERIES = [
    "catat investasi", "nyatet investasi", "bingung portofolio", "total aset berapa",
    "excel investasi ribet", "aplikasi catat saham", "aplikasi catat reksa dana",
]
YOUTUBE_QUERIES = [
    "cara mencatat investasi", "investasi pemula reksa dana", "cara mengatur portofolio saham pemula",
    "mengatur keuangan gaji umr investasi",
]
BLUESKY_QUERIES = [
    "catat investasi", "portofolio investasi", "reksa dana", "total aset", "investasi pemula",
]
INSTAGRAM_HASHTAGS = ["investasipemula", "reksadana", "sahampemula", "catatkeuangan", "keuanganpribadi"]

# Saringan lokal sebelum AI (hemat biaya): komentar/caption harus menyinggung pencatatan/keresahan.
_PREFILTER = re.compile(
    r"\b(catat|nyatet|nyatat|rekap|total|portofolio|portfolio|bingung|ribet|pusing|excel|spreadsheet|"
    r"aplikasi|berantakan|lupa|tersebar|kepencar)\w*", re.IGNORECASE)

REPLY_LIMIT = {"threads": 480, "youtube": 600, "instagram": 600, "bluesky": 300}
PLATFORM_LABEL = {"threads": "Threads", "youtube": "YouTube", "instagram": "Instagram", "bluesky": "Bluesky"}


# ------------------------------------------------------------ pencari per platform
# Setiap fungsi mengembalikan [{"id", "author", "text", "url"}].

def find_threads(db: DB) -> list[dict]:
    tok = threads_token(db)
    since = int((datetime.now(timezone.utc) - timedelta(days=2)).timestamp())
    out = []
    for q in THREADS_QUERIES:
        r = httpx.get(f"{TH_GRAPH}/v1.0/keyword_search", params={
            "q": q, "search_type": "RECENT", "since": since, "limit": 25,
            "fields": "id,text,username,permalink,is_reply", "access_token": tok["access_token"],
        }, timeout=30)
        for p in meta._check(r, "Threads keyword search").get("data", []):
            if p.get("text") and p.get("username") != tok.get("username"):
                out.append({"id": p["id"], "author": p.get("username", ""), "text": p["text"],
                            "url": p.get("permalink", "")})
    return out


def find_youtube(db: DB) -> list[dict]:
    tok = youtube_token(db)
    auth = {"Authorization": f"Bearer {tok['access_token']}"}
    after = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = []
    for q in YOUTUBE_QUERIES:  # 100 unit kuota per pencarian (kuota gratis 10.000/hari)
        r = httpx.get(f"{youtube.API}/search", params={
            "part": "id", "q": q, "type": "video", "regionCode": "ID", "relevanceLanguage": "id",
            "publishedAfter": after, "order": "date", "maxResults": 5,
        }, headers=auth, timeout=30)
        if r.status_code >= 400:
            raise RuntimeError(f"YouTube search gagal: {r.text[:300]}")
        for item in r.json().get("items", []):
            vid = item["id"].get("videoId")
            if not vid:
                continue
            for c in youtube.youtube_comments(db, vid):  # 1 unit kuota
                if not c["own"] and _PREFILTER.search(c["text"]):
                    out.append({"id": c["id"], "author": c["author"], "text": c["text"], "url": c["url"]})
    return out


def find_instagram(db: DB) -> list[dict]:
    tok = instagram_token(db)
    g, ig = meta_graph(), tok["user_id"]
    out = []
    for tag in INSTAGRAM_HASHTAGS:
        tag_id = db.get(f"ig_hashtag:{tag}")
        if not tag_id:  # ID hashtag statis; simpan supaya tidak memakai kuota 30 hashtag/7 hari lagi
            r = httpx.get(f"{g}/ig_hashtag_search", params={"user_id": ig, "q": tag,
                                                          "access_token": tok["access_token"]}, timeout=30)
            res = meta._check(r, "Instagram hashtag search")
            tag_id = (res.get("data") or [res])[0]["id"]
            db.set(f"ig_hashtag:{tag}", tag_id)
        r = httpx.get(f"{g}/{tag_id}/recent_media", params={
            "user_id": ig, "fields": "id,caption,permalink", "limit": 30, "access_token": tok["access_token"],
        }, timeout=30)
        for m in meta._check(r, "Instagram recent media").get("data", []):
            cap = m.get("caption") or ""
            if cap and _PREFILTER.search(cap):
                # API hashtag tidak memberi nama akun; nama terlihat saat tautan dibuka.
                out.append({"id": m["id"], "author": "akun Instagram", "text": cap[:1500],
                            "url": m.get("permalink", "")})
    return out


def find_bluesky(db: DB) -> list[dict]:
    """Pencarian Bluesky (gratis). Kata kunci umum, jadi disaring lokal sebelum dinilai AI."""
    bs = BlueskyClient(db)
    since = datetime.now(timezone.utc) - timedelta(days=2)
    out = []
    for q in BLUESKY_QUERIES:
        out += [p for p in bs.search(q, since) if _PREFILTER.search(p["text"])]
    return out


FINDERS: dict[str, tuple[str, Callable[[DB], list[dict]]]] = {
    "threads": ("threads_lead_search_enabled", find_threads),
    "youtube": ("youtube_lead_search_enabled", find_youtube),
    "instagram": ("instagram_lead_search_enabled", find_instagram),
    "bluesky": ("bluesky_lead_search_enabled", find_bluesky),
}


# ------------------------------------------------------------ penilaian & draft

def process(db: DB, platform: str, post: dict, *, min_score: int = 7) -> None:
    lead_id = db.add_lead(platform, post["id"], "search", post["url"], post["author"], post["text"])
    if lead_id is None:
        return  # sudah pernah diproses
    sc = hunter.score_post(post["text"])
    if not sc.relevant or sc.score < min_score:
        db.update_lead(lead_id, status="skipped", score=sc.score, reason=sc.reason)
        return
    reply = hunter.draft_reply(post["author"], post["text"], "search")
    text = reply.text.strip()[:REPLY_LIMIT[platform]]
    issues = guardrails.check_text(text)
    db.update_lead(lead_id, status="pending", score=sc.score, reason=sc.reason, draft=text)

    label = PLATFORM_LABEL[platform]
    how = ("Instagram tidak mengizinkan balasan lewat API: buka tautan, tempel draft, lalu tandai sudah dibalas."
           if platform == "instagram" else "")
    note = ("\n⚠️ " + "; ".join(issues)) if issues else ""
    buttons = ([("✅ Sudah dibalas manual", f"lead:done:{lead_id}"), ("⏭ Lewati", f"lead:no:{lead_id}")]
               if platform == "instagram" else
               [("✅ Kirim", f"lead:ok:{lead_id}"), ("⏭ Lewati", f"lead:no:{lead_id}")])
    telegram.send(
        f"🎯 Lead {label} · skor {sc.score}/10\n{post['url']}\n{sc.reason}\n\n«{post['text'][:500]}»\n\n"
        f"Draft balasan:\n{text}{note}" + (f"\n\n{how}" if how else ""),
        buttons=buttons,
    )


def scan(db: DB, platform: str, *, min_score: int = 7) -> int:
    """Jalankan satu pencari bila diaktifkan dan akunnya sudah login. Mengembalikan jumlah kandidat."""
    flag, finder = FINDERS[platform]
    if not getattr(get_settings(), flag) or not db.load_token(platform):
        return 0
    posts = finder(db)
    for p in posts:
        try:
            process(db, platform, p, min_score=min_score)
        except Exception:
            log.exception("proses lead %s gagal", platform)
    return len(posts)


def scan_all(db: DB) -> None:
    """X + Threads + YouTube + Instagram + akun pantauan. Yang gagal tidak menghentikan yang lain."""
    from .watch import scan_watchlist  # watch mengimpor search; impor di sini mencegah impor melingkar
    for name, fn in [("x", hunter.scan_search), *[(p, lambda db, p=p: scan(db, p)) for p in FINDERS],
                     ("pantauan", scan_watchlist)]:
        try:
            fn(db)
        except Exception as e:
            log.warning("pencarian lead %s gagal: %s", name, e)
