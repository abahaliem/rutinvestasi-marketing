"""Metrik performa postingan kita lewat API resmi tiap platform, plus ringkasan untuk AI.

Angka yang diambil (bila platform menyediakannya): tayangan, suka, komentar, bagikan, simpan.
- X        : /2/tweets public_metrics (post pertama thread).
- Threads  : /{media}/insights (izin threads_manage_insights).
- Instagram: /{media}/insights (izin instagram_manage_insights).
- Facebook : jumlah reaksi, komentar, dan bagikan postingan (tayangan tidak dibaca).
- YouTube  : videos.statistics.
- TikTok   : /v2/video/query (izin video.list).
- Artikel  : tidak di sini; kunjungan dibaca dari analitik web lewat parameter UTM.
"""
from __future__ import annotations

import json
import logging
from datetime import timedelta
from statistics import median
from typing import Callable

import httpx

from .config import get_settings
from .db import DB
from .publish import youtube
from .publish.meta import _check
from .publish.oauth import TH_GRAPH, facebook_token, instagram_token, meta_graph, threads_token, youtube_token
from .publish.tiktok import TikTokClient
from .publish.x import XClient

log = logging.getLogger(__name__)

Metric = dict[str, int | None]


def _insights(data: dict) -> dict[str, int]:
    """Format insights Meta: {"data": [{"name", "values": [{"value"}]} | {"name", "total_value": {"value"}}]}."""
    out = {}
    for d in data.get("data", []):
        if "total_value" in d:
            out[d["name"]] = int(d["total_value"].get("value") or 0)
        elif d.get("values"):
            out[d["name"]] = int(d["values"][-1].get("value") or 0)
    return out


def x_metrics(db: DB, post_id: str) -> Metric:
    data = XClient(db)._req("GET", "/tweets", params={"ids": post_id, "tweet.fields": "public_metrics"})
    items = data.get("data") or []
    if not items:
        raise RuntimeError("post X tidak ditemukan (mungkin dihapus)")
    m = items[0]["public_metrics"]
    return {"views": m.get("impression_count"), "likes": m.get("like_count", 0),
            "comments": m.get("reply_count", 0), "shares": m.get("retweet_count", 0) + m.get("quote_count", 0),
            "saves": m.get("bookmark_count", 0)}


def _threads_comments(tok: dict, media_id: str) -> int:
    """Komentar dari orang lain. Insight `replies` ikut menghitung sambungan thread dan balasan kita sendiri."""
    n, after = 0, None
    for _ in range(20):  # batas aman
        r = httpx.get(f"{TH_GRAPH}/v1.0/{media_id}/conversation", params={
            "fields": "id,username,is_reply_owned_by_me", "limit": 100, "access_token": tok["access_token"],
            **({"after": after} if after else {}),
        }, timeout=30)
        data = _check(r, "Threads baca percakapan")
        n += sum(not c.get("is_reply_owned_by_me") and c.get("username") != tok.get("username")
                 for c in data.get("data", []))
        paging = data.get("paging") or {}
        after = (paging.get("cursors") or {}).get("after")
        if not paging.get("next") or not after:
            break
    return n


def threads_metrics(db: DB, media_id: str) -> Metric:
    tok = threads_token(db)
    r = httpx.get(f"{TH_GRAPH}/v1.0/{media_id}/insights", params={
        "metric": "views,likes,replies,reposts,quotes,shares", "access_token": tok["access_token"],
    }, timeout=30)
    i = _insights(_check(r, "Threads insights"))
    return {"views": i.get("views"), "likes": i.get("likes", 0),
            "comments": _threads_comments(tok, media_id) if i.get("replies") else 0,
            "shares": i.get("reposts", 0) + i.get("quotes", 0) + i.get("shares", 0), "saves": 0}


def instagram_metrics(db: DB, media_id: str) -> Metric:
    tok = instagram_token(db)
    r = httpx.get(f"{meta_graph()}/{media_id}/insights", params={"metric": "views,likes,comments,shares,saved"},
                  headers={"Authorization": f"OAuth {tok['access_token']}"}, timeout=30)
    i = _insights(_check(r, "Instagram insights"))
    return {"views": i.get("views"), "likes": i.get("likes", 0), "comments": i.get("comments", 0),
            "shares": i.get("shares", 0), "saves": i.get("saved", 0)}


def facebook_metrics(db: DB, object_id: str) -> Metric:
    tok = facebook_token(db)
    fields = "reactions.summary(total_count).limit(0),comments.summary(total_count).limit(0)"
    if "_" in object_id:  # id postingan Page (foto); video memakai id video tanpa jumlah bagikan
        fields += ",shares"
    r = httpx.get(f"{meta_graph()}/{object_id}", params={"fields": fields, "access_token": tok["access_token"]},
                  timeout=30)
    d = _check(r, "Facebook metrik")
    total = lambda k: int(((d.get(k) or {}).get("summary") or {}).get("total_count") or 0)  # noqa: E731
    return {"views": None, "likes": total("reactions"), "comments": total("comments"),
            "shares": int((d.get("shares") or {}).get("count") or 0), "saves": 0}


def youtube_metrics(db: DB, video_id: str) -> Metric:
    tok = youtube_token(db)
    r = httpx.get(f"{youtube.API}/videos", params={"part": "statistics", "id": video_id},
                  headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(f"YouTube statistik gagal: {r.text[:300]}")
    items = r.json().get("items", [])
    if not items:
        raise RuntimeError("video YouTube tidak ditemukan")
    st = items[0]["statistics"]
    return {"views": int(st.get("viewCount", 0)), "likes": int(st.get("likeCount", 0)),
            "comments": int(st.get("commentCount", 0)), "shares": 0, "saves": 0}


def tiktok_metrics(db: DB, video_id: str) -> Metric:
    if not video_id.isdigit():
        raise RuntimeError("TikTok belum memberi id video publik (video privat atau masih diproses)")
    data = TikTokClient(db)._post("/video/query/?fields=id,view_count,like_count,comment_count,share_count",
                                  {"filters": {"video_ids": [video_id]}})
    videos = data.get("videos") or []
    if not videos:
        raise RuntimeError("video TikTok tidak ditemukan")
    v = videos[0]
    return {"views": v.get("view_count"), "likes": v.get("like_count", 0), "comments": v.get("comment_count", 0),
            "shares": v.get("share_count", 0), "saves": 0}


# kanal -> (platform token, pengambil metrik)
FETCHERS: dict[str, tuple[str, Callable[[DB, str], Metric]]] = {
    "x_thread": ("x", x_metrics),
    "threads": ("threads", threads_metrics),
    "threads_pagi": ("threads", threads_metrics),
    "threads_siang": ("threads", threads_metrics),
    "instagram": ("instagram", instagram_metrics),
    "facebook": ("facebook", facebook_metrics),
    "instagram_pagi": ("instagram", instagram_metrics),
    "facebook_pagi": ("facebook", facebook_metrics),
    "instagram_siang": ("instagram", instagram_metrics),
    "facebook_siang": ("facebook", facebook_metrics),
    "youtube": ("youtube", youtube_metrics),
    "tiktok": ("tiktok", tiktok_metrics),
}


def _since(db: DB, days: int) -> str:
    from .pipeline import today  # impor di sini: pipeline mengimpor banyak modul berat
    return (today() - timedelta(days=days)).isoformat()


def refresh(db: DB) -> dict[str, int]:
    """Perbarui metrik semua postingan dalam METRICS_DAYS hari terakhir. Kembalikan jumlah ok/gagal."""
    ok = failed = 0
    for row in db.published_since(_since(db, get_settings().metrics_days)):
        if row["channel"] not in FETCHERS:
            continue
        platform, fn = FETCHERS[row["channel"]]
        if not db.load_token(platform):
            continue
        try:
            db.save_metrics(row["id"], fn(db, row["external_id"]))
            ok += 1
        except Exception as e:
            log.warning("metrik %s %s gagal: %s", row["channel"], row["external_id"], e)
            db.save_metrics(row["id"], None, str(e)[:300])
            failed += 1
    return {"ok": ok, "failed": failed}


# ------------------------------------------------------------ ringkasan

def engagement(m: dict) -> int:
    """Interaksi berbobot: komentar, bagikan, dan simpan lebih berarti daripada suka."""
    return (m.get("likes") or 0) + 2 * (m.get("comments") or 0) + 3 * ((m.get("shares") or 0) + (m.get("saves") or 0))


def _hook(channel: str, payload: dict) -> str:
    if channel == "x_thread" or channel.startswith("threads"):
        return (payload.get("posts") or [""])[0]
    if channel == "tiktok":
        return payload.get("hook", "")
    if channel == "youtube":
        return payload.get("title", "")
    return payload.get("caption", "")


def topic_scores(rows: list[dict]) -> list[dict]:
    """Skor relatif per hari/topik: interaksi tiap kanal dibagi median kanal itu, lalu dirata-rata.

    Membandingkan kanal dengan dirinya sendiri, jadi X dengan ribuan tayangan tidak menenggelamkan
    Facebook yang angkanya kecil."""
    measured = [r for r in rows if r.get("measured_at")]
    by_channel: dict[str, list[int]] = {}
    for r in measured:
        by_channel.setdefault(r["channel"], []).append(engagement(r))
    med = {ch: max(median(v), 1) for ch, v in by_channel.items()}
    days: dict[tuple[str, str], dict] = {}  # postingan Threads tambahan punya topik sendiri di hari yang sama
    for r in measured:
        d = days.setdefault((r["day"], r["topic"]), {"day": r["day"], "topic": r["topic"], "ratios": [], "hooks": {},
                                       "views": 0, "engagement": 0})
        d["ratios"].append(engagement(r) / med[r["channel"]])
        d["views"] += r.get("views") or 0
        d["engagement"] += engagement(r)
        d["hooks"][r["channel"]] = _hook(r["channel"], json.loads(r["payload"]))
    out = [{**d, "score": round(sum(d["ratios"]) / len(d["ratios"]), 2)} for d in days.values()]
    for d in out:
        del d["ratios"]
    return sorted(out, key=lambda d: (d["score"], d["views"]), reverse=True)


MIN_DAYS_FOR_FEEDBACK = 4


def prompt_insight(db: DB) -> str:
    """Catatan performa untuk prompt AI. Kosong bila data belum cukup atau fitur dimatikan."""
    if not get_settings().metrics_feedback:
        return ""
    scores = topic_scores(db.metrics_since(_since(db, get_settings().metrics_days)))
    if len({d["day"] for d in scores}) < MIN_DAYS_FOR_FEEDBACK:
        return ""
    n = min(3, len(scores) // 2)
    seen = [d for d in scores[:n] if d["score"] > 0 or d["views"] > 0]
    if not seen:  # belum ada yang melihat apa pun: tidak ada yang bisa dipelajari
        return ""

    def line(d: dict) -> str:
        hook = d["hooks"].get("x_thread") or d["hooks"].get("threads") or next(iter(d["hooks"].values()), "")
        return f'- {d["topic"]} (skor {d["score"]}): pembuka "{hook[:200]}"'

    best = "\n".join(line(d) for d in seen)
    worst = "\n".join(line(d) for d in scores[-n:])
    return (
        "Catatan performa konten kita sebelumnya (skor 1 = rata-rata; di atas 1 lebih banyak direspons):\n"
        f"Paling banyak direspons:\n{best}\nPaling sedikit direspons:\n{worst}\n"
        "Pelajari pola pembuka dan sudut pandang yang berhasil, tapi jangan menyalin kalimatnya. "
        "Tetap patuhi semua aturan konten."
    )


def summary(db: DB, days: int = 30) -> dict:
    rows = db.metrics_since(_since(db, days))
    channels: dict[str, dict] = {}
    for r in rows:
        c = channels.setdefault(r["channel"], {"posts": 0, "measured": 0, "views": 0, "likes": 0, "comments": 0,
                                               "shares": 0, "saves": 0, "has_views": False})
        c["posts"] += 1
        if r.get("measured_at"):
            c["measured"] += 1
            for k in ("likes", "comments", "shares", "saves"):
                c[k] += r.get(k) or 0
            if r.get("views") is not None:
                c["views"] += r["views"]
                c["has_views"] = True
    posts = [{k: r[k] for k in ("id", "day", "channel", "topic", "external_id", "views", "likes", "comments",
                                "shares", "saves", "error", "measured_at")} for r in rows]
    return {"days": days, "channels": channels, "posts": posts, "topics": topic_scores(rows)[:10],
            "feedback_active": bool(prompt_insight(db))}
