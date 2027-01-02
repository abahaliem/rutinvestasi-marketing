"""Pencarian lead di Threads, YouTube, dan Instagram (X ada di `hunter.scan_search`).

Mencari orang yang curhat soal mencatat/memantau investasi, menilai dengan AI, lalu menulis
draft balasan. Balasan ke orang asing TIDAK PERNAH dikirim otomatis: draft masuk menu Lead dan
Telegram, lalu manusia yang menekan Kirim. Aturan otomasi platform melarang balasan otomatis
ke orang yang tidak berinteraksi dengan akun kita.

- Threads : Keyword Search API (izin `threads_keyword_search`, perlu App Review). Balas lewat API.
- YouTube : cari video bertema keuangan yang komentarnya ramai, saring kata kunci. Balas lewat API.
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
YOUTUBE_MAX_VIDEOS = 15  # video dengan komentar terbanyak yang dibaca per putaran
MAX_ALERTS = 3           # pesan Telegram per platform per putaran; sisanya diringkas satu pesan
MAX_SCORED = 20          # penilaian AI per platform per putaran; sisanya dinilai putaran berikutnya
BLUESKY_QUERIES = [
    "catat investasi", "portofolio investasi", "reksa dana", "total aset", "investasi pemula",
]
INSTAGRAM_HASHTAGS = ["investasipemula", "reksadana", "sahampemula", "catatkeuangan", "keuanganpribadi"]

# Saringan lokal sebelum AI (hemat biaya): komentar/caption harus menyinggung pencatatan/keresahan.
_PREFILTER = re.compile(
    r"\b(catat|nyatet|nyatat|rekap|total|portofolio|portfolio|bingung|ribet|pusing|excel|spreadsheet|"
    r"aplikasi|berantakan|lupa|tersebar|kepencar)\w*", re.IGNORECASE)
# Pertanyaan pemula: kata tanya + topik uang. Komentar berisi tautan hampir selalu promosi.
_ASK = re.compile(r"\?|\b(gimana|gmn|bagaimana|caranya|mending|sebaiknya|saran|aman|mulai dari|pemula)\b", re.IGNORECASE)
MONEY = re.compile(
    r"\b(invest\w*|saham|reksa ?dana|rdpu|obligasi|sbn|emas|etf|deposito|nabung|menabung|tabungan|dana darurat|"
    r"portofolio|keuangan|finansial|gaji|uang|dividen|ihsg|inflasi|suku bunga|rupiah)\b", re.IGNORECASE)
_LINK = re.compile(r"https?://|www\.", re.IGNORECASE)


def is_candidate(text: str) -> bool:
    """Saringan lokal tanpa AI: curhat soal mencatat, atau pertanyaan pemula soal uang."""
    if _LINK.search(text):
        return False
    return bool(_PREFILTER.search(text) or (_ASK.search(text) and MONEY.search(text)))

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
    after = (datetime.now(timezone.utc) - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ids: dict[str, None] = {}
    for q in YOUTUBE_QUERIES:  # 100 unit kuota per pencarian (kuota gratis 10.000/hari)
        r = httpx.get(f"{youtube.API}/search", params={
            "part": "id", "q": q, "type": "video", "regionCode": "ID", "relevanceLanguage": "id",
            "publishedAfter": after, "order": "relevance", "maxResults": 12,
        }, headers=auth, timeout=30)
        if r.status_code >= 400:
            raise RuntimeError(f"YouTube search gagal: {r.text[:300]}")
        for item in r.json().get("items", []):
            if vid := item["id"].get("videoId"):
                ids[vid] = None
    if not ids:
        return []
    # Video terbaru hampir selalu belum berkomentar: pilih yang paling ramai (1 unit untuk 50 video).
    r = httpx.get(f"{youtube.API}/videos", params={"part": "statistics", "id": ",".join(list(ids)[:50])},
                  headers=auth, timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(f"YouTube videos gagal: {r.text[:300]}")
    counts = {v["id"]: int(v["statistics"].get("commentCount", 0)) for v in r.json().get("items", [])}
    busy = sorted((v for v, n in counts.items() if n), key=lambda v: -counts[v])[:YOUTUBE_MAX_VIDEOS]
    out = []
    for vid in busy:
        try:
            found = youtube.youtube_comments(db, vid)  # 1 unit kuota
        except Exception as e:  # mis. komentar dimatikan; video lain tetap dibaca
            log.warning("baca komentar YouTube %s gagal: %s", vid, e)
            continue
        out += [{"id": c["id"], "author": c["author"], "text": c["text"], "url": c["url"]}
                for c in found if not c["own"] and is_candidate(c["text"])]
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
            if cap and is_candidate(cap):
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
        out += [p for p in bs.search(q, since) if is_candidate(p["text"])]
    return out


FINDERS: dict[str, tuple[str, Callable[[DB], list[dict]]]] = {
    "threads": ("threads_lead_search_enabled", find_threads),
    "youtube": ("youtube_lead_search_enabled", find_youtube),
    "instagram": ("instagram_lead_search_enabled", find_instagram),
    "bluesky": ("bluesky_lead_search_enabled", find_bluesky),
}


# ------------------------------------------------------------ penilaian & draft

def process(db: DB, platform: str, post: dict, *, min_score: int = 7, alert: bool = True) -> str | None:
    """Nilai satu postingan, buat draft bila layak ("pending"), selain itu "skipped". None bila sudah pernah
    diproses (tanpa AI). alert=False: tanpa pesan Telegram."""
    lead_id = db.add_lead(platform, post["id"], "search", post["url"], post["author"], post["text"])
    if lead_id is None:
        return None  # sudah pernah diproses
    sc = hunter.score_post(post["text"])
    if not sc.relevant or sc.score < min_score:
        db.update_lead(lead_id, status="skipped", score=sc.score, reason=sc.reason)
        return "skipped"
    reply = hunter.draft_reply(post["author"], post["text"], "search")
    text = reply.text.strip()[:REPLY_LIMIT[platform]]
    issues = guardrails.check_text(text)
    db.update_lead(lead_id, status="pending", score=sc.score, reason=sc.reason, draft=text)
    if not alert:
        return "pending"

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
    return "pending"


def scan(db: DB, platform: str, *, min_score: int = 7) -> int:
    """Jalankan satu pencari bila diaktifkan dan akunnya sudah login. Mengembalikan jumlah kandidat."""
    flag, finder = FINDERS[platform]
    if not getattr(get_settings(), flag) or not db.load_token(platform):
        return 0
    posts = finder(db)
    scored = found = 0
    for p in posts:
        if scored >= MAX_SCORED:
            break
        try:
            result = process(db, platform, p, min_score=min_score, alert=found < MAX_ALERTS)
            scored += result is not None
            found += result == "pending"
        except Exception:
            log.exception("proses lead %s gagal", platform)
    if found > MAX_ALERTS:
        telegram.send(f"🎯 {found - MAX_ALERTS} lead lain dari {PLATFORM_LABEL[platform]} menunggu di menu Lead.")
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
    db.set(LAST_SEARCH, datetime.now(timezone.utc).isoformat(timespec="seconds"))


# ------------------------------------------------------------ status untuk dashboard

LAST_SEARCH = "lead_search_at"
NEEDS = {
    "x": "Butuh paket API X berbayar",
    "threads": "Butuh App Review Meta (threads_keyword_search)",
    "instagram": "Butuh App Review Meta (Public Content Access)",
    "youtube": "Dimatikan di pengaturan server",
    "bluesky": "Dimatikan di pengaturan server",
}
# Channel edukasi keuangan Indonesia yang aktif (dicek lewat YouTube API, 2 Januari 2027).
SUGGESTED = [("@NgomonginUang", "Ngomongin Uang"), ("@felicia.tjiasaka", "Felicia Putri Tjiasaka"),
             ("@sahamdarinol", "Saham dari Nol"), ("@RivanKurniawan", "Rivan Kurniawan"),
             ("@andryhakim", "Andry Hakim")]


def sources(db: DB) -> list[dict]:
    """Keadaan pencarian tiap platform: active, login (belum login), atau off beserta alasannya."""
    out = []
    for platform in ("youtube", "bluesky", "threads", "instagram", "x"):
        if not db.load_token(platform):
            state, note = "login", NEEDS[platform] if platform in ("x", "threads", "instagram") else ""
        elif getattr(get_settings(), f"{platform}_lead_search_enabled"):
            state, note = "active", ""
        else:
            state, note = "off", NEEDS[platform]
        out.append({"platform": platform, "state": state, "note": note})
    return out


def suggestions(db: DB) -> list[dict]:
    have = {w["handle"].lower() for w in db.watchlist() if w["platform"] == "youtube"}
    return [{"platform": "youtube", "handle": h, "label": n} for h, n in SUGGESTED if h.lower() not in have]
