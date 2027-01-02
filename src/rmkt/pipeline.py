"""Alur harian: buat konten -> render video -> terbitkan sesuai jadwal."""
from __future__ import annotations

import json
import logging
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

from .config import get_settings
from .content.generator import (CHANNEL_PLATFORM, MORNING_CHANNELS, NOON_CHANNELS, NOON_SCRIPT,
                                THREADS_CHANNELS, THREADS_EXTRA, VIDEO_CHANNELS, VIDEO_NOON, generate_daily,
                                generate_threads_extra, threads_topic, video_caption)
from .content.image import ensure_image, ensure_portrait, image_path, load_brief, public_url, render_image, save_brief
from .db import DB
from .notify import telegram
from .publish import website
from .tracking import tag_caption, tag_posts
from .publish.meta import FacebookClient, InstagramClient, ThreadsClient
from .publish.oauth import NotLoggedIn
from .publish.tiktok import TikTokClient
from .publish.x import XClient
from .publish.youtube import YouTubeClient
from .video.render import render_day

log = logging.getLogger(__name__)

CHANNEL_LABEL = {
    "article": "Artikel", "x_thread": "Thread X", "tiktok": "Video TikTok", "threads": "Threads malam",
    "threads_pagi": "Threads pagi", "threads_siang": "Threads siang",
    "instagram": "Post Instagram", "facebook": "Post Facebook", "youtube": "YouTube Shorts",
    "instagram_pagi": "Instagram pagi", "facebook_pagi": "Facebook pagi",
    "video_siang": "Naskah video siang", "instagram_siang": "Instagram siang", "facebook_siang": "Facebook siang",
}


ARTICLE_CHANNELS = frozenset({"article"})
SOCIAL_CHANNELS = frozenset(CHANNEL_LABEL) - ARTICLE_CHANNELS - set(THREADS_EXTRA + MORNING_CHANNELS + VIDEO_NOON)
MORNING_IMAGE_CHANNELS = frozenset(MORNING_CHANNELS)
NOON_VIDEO_CHANNELS = frozenset(NOON_CHANNELS)


# Kanal berisi skrip yang dirender menjadi video.
SCRIPT_CHANNELS = ("tiktok", NOON_SCRIPT)


def publish_time(channel: str) -> str:
    """Jam terbit otomatis (WIB): artikel pagi, sosmed malam, Threads juga pagi dan siang."""
    s = get_settings()
    special = {"article": s.article_publish_at, "threads_pagi": s.threads_morning_at,
               "threads_siang": s.threads_noon_at, **{ch: s.video_noon_at for ch in VIDEO_NOON},
               **{ch: s.image_morning_at for ch in MORNING_CHANNELS}}
    return special.get(channel, s.content_publish_at)


def upcoming(ch: str, day: date, now: datetime) -> bool:
    """Jam terbit kanal ini belum lewat."""
    hh, mm = map(int, publish_time(ch).split(":"))
    return (day.isoformat(), hh, mm) > (now.date().isoformat(), now.hour, now.minute)


def threads_slots(db: DB, day: date, now: datetime) -> list[str]:
    """Postingan Threads tambahan yang masih perlu dibuat: Threads login, jamnya belum lewat, belum terbit."""
    if not get_settings().threads_extra_posts or not db.load_token("threads"):
        return []
    done = {r["channel"] for r in db.content_for_day(day.isoformat(), "published")}
    return [ch for ch in THREADS_EXTRA if ch not in done and upcoming(ch, day, now)]


def today() -> date:
    return datetime.now(get_settings().tz).date()


def video_path(day: str, channel: str = "tiktok") -> Path:
    """Video malam dipakai bersama semua kanal video; kanal siang punya videonya sendiri."""
    return get_settings().output_dir / "videos" / f"{day}{'-siang' if channel in VIDEO_NOON else ''}.mp4"


def clean_videos() -> int:
    """Hapus video harian yang lebih tua dari VIDEO_KEEP_DAYS. Hanya file bernama tanggal; yang lain dibiarkan."""
    limit = today() - timedelta(days=get_settings().video_keep_days)
    removed = 0
    for path in (get_settings().output_dir / "videos").glob("*.mp4"):
        try:
            day = date.fromisoformat(path.stem.removesuffix("-siang"))
        except ValueError:
            continue
        if day < limit:
            path.unlink()
            removed += 1
    if removed:
        log.info("%s video lama dihapus", removed)
    return removed


def run_generate(db: DB, day: date | None = None) -> None:
    day = day or today()
    now = datetime.now(get_settings().tz)
    ids = generate_daily(db, day, morning=upcoming(MORNING_CHANNELS[0], day, now),
                         noon=upcoming(NOON_SCRIPT, day, now))
    slots = threads_slots(db, day, now)
    if slots:
        try:
            ids += generate_threads_extra(db, day, slots)
        except Exception as e:  # tambahan saja: konten utama hari ini tetap jalan
            log.exception("postingan Threads tambahan gagal dibuat")
            telegram.send(f"⚠️ Postingan Threads tambahan {day.isoformat()} gagal dibuat: {str(e)[:200]}")
    rows = [db.content(i) for i in ids]

    for r in rows:
        if r["channel"] in SCRIPT_CHANNELS and r["status"] != "blocked":
            try:
                p = video_path(r["day"], r["channel"])
                p.parent.mkdir(parents=True, exist_ok=True)
                render_day(json.loads(r["payload"]), r["day"], p, noon=r["channel"] == NOON_SCRIPT)
            except Exception as e:
                log.exception("render video gagal")
                db.update_content(r["id"], status="failed", error=f"render: {e}")

    brief = load_brief(db, day.isoformat())
    if brief:
        try:
            for portrait in (False, True):
                image_path(day.isoformat(), portrait).unlink(missing_ok=True)
            save_brief(db, day.isoformat(), render_image(brief, image_path(day.isoformat())))
            if any(r["channel"] in ("instagram", "instagram_pagi") for r in rows):
                ensure_portrait(db, day.isoformat())
        except Exception:
            log.exception("render gambar gagal; konten terbit tanpa gambar")

    s = get_settings()
    for r in [db.content(i) for i in ids]:
        label = CHANNEL_LABEL[r["channel"]]
        issues = json.loads(r["issues"])
        if r["status"] == "blocked":
            telegram.send(f"⛔ {label} {r['day']} diblokir pemeriksa:\n- " + "\n- ".join(issues),
                          buttons=[("Terbitkan tetap", f"content:ok:{r['id']}"), ("Buang", f"content:no:{r['id']}")])
        elif r["status"] == "draft":
            telegram.send(f"📝 {label} {r['day']} menunggu persetujuan\nTopik: {r['topic']}\n\n{_preview(r)}",
                          buttons=[("✅ Setujui", f"content:ok:{r['id']}"), ("🗑 Buang", f"content:no:{r['id']}")])
    if s.content_auto_publish:
        telegram.send(f"✅ Konten {day.isoformat()} siap. Terbit otomatis: artikel {s.article_publish_at}, "
                      f"sosmed {s.content_publish_at} WIB"
                      + (f", Threads juga {' dan '.join(publish_time(c) for c in slots)}" if slots else "") + ".\n"
                      f"Topik: {rows[0]['topic']}")


# Jeda coba ulang (menit setelah CONTENT_GENERATE_AT) bila pembuatan konten gagal, mis. AI sedang mati.
RETRY_MINUTES = (20, 45, 75)
_generate_lock = threading.Lock()


def generate_attempts(start: str, article_at: str) -> list[str]:
    """Jam percobaan membuat konten; coba ulang hanya yang masih sebelum artikel terbit."""
    def minutes(t: str) -> int:
        hh, mm = map(int, t.split(":"))
        return hh * 60 + mm
    first = minutes(start)
    times = [first] + [first + m for m in RETRY_MINUTES if first + m < minutes(article_at)]
    return [f"{t // 60:02d}:{t % 60:02d}" for t in times]


def ensure_generated(db: DB, last: bool) -> None:
    """Buat konten hari ini bila artikelnya belum ada. Kegagalan baru dilaporkan di percobaan terakhir."""
    with _generate_lock:  # percobaan sebelumnya bisa masih menunggu AI
        day = today()
        if any(r["channel"] == "article" for r in db.content_for_day(day.isoformat())):
            return
        try:
            run_generate(db, day)
        except Exception as e:
            if last:
                # Tanggal ikut di pesan: kegagalan yang sama besok tetap dilaporkan.
                raise RuntimeError(f"konten {day.isoformat()} belum dibuat setelah semua percobaan: {e}") from e
            log.warning("pembuatan konten gagal, dicoba lagi nanti", exc_info=True)


def _preview(row) -> str:
    p = json.loads(row["payload"])
    if row["channel"] == "article":
        return f"{p['title']}\n{p['meta_description']}"
    if row["channel"] == "x_thread" or row["channel"] in THREADS_CHANNELS:
        return "\n\n".join(p["posts"][:3]) + ("\n…" if len(p["posts"]) > 3 else "")
    if row["channel"] in SCRIPT_CHANNELS:
        return p["hook"] + "\n" + p["caption"]
    return (p.get("title", "") + "\n" + p["caption"]).strip()


def publish_one(db: DB, row) -> str:
    payload = json.loads(row["payload"])
    ch = row["channel"]
    day = row["day"]
    if ch == "article":
        return website.publish_article(payload, day, image=_image_or_none(db, day))
    if ch == "x_thread":
        # X menghitung setiap URL 23 karakter, jadi UTM tidak membuat post melebihi batas.
        posts = tag_posts(payload["posts"], ch, day)
        ids = XClient(db).post_thread(posts, image=_image_or_none(db, day))
        return ids[0]
    if ch == "tiktok":
        return TikTokClient(db).publish_video(ensure_video(db, day), video_caption(payload))
    if ch in THREADS_CHANNELS:
        # Threads hanya menerima gambar lewat URL publik (dashboard harus https).
        # Postingan pendek tambahan tanpa gambar: gambar harian milik topik utama.
        img = _image_or_none(db, day) if ch == "threads" else None
        image_url = public_url(db, day) if img else None
        posts = tag_posts(payload["posts"], ch, day, limit=ThreadsClient.LIMIT)
        return ThreadsClient(db).post_thread(posts, image_url=image_url,
                                             alt=img["alt"] if img else "",
                                             topic_tag=threads_topic(row["topic"]))[0]
    if ch in VIDEO_CHANNELS + MORNING_CHANNELS:
        slot, ch = ch, ch.removesuffix("_pagi")
        if ch == "facebook":
            payload = {**payload, "caption": _with_article_link(db, day, payload["caption"])}
        if ch in ("facebook", "youtube"):  # link di caption Instagram tidak bisa diklik
            payload = {**payload, "caption": tag_caption(payload["caption"], slot, day)}
        caption = video_caption(payload)
        path = None
        if ch == "youtube" or payload.get("format", "image") == "video":
            try:
                path = ensure_video(db, day)
            except Exception:
                morning = {r["channel"] for r in db.content_for_day(day, "published")}
                if ch == "youtube" or f"{ch}_pagi" in morning:  # gambar yang sama sudah terbit pagi
                    raise
                log.exception("video %s tidak tersedia; %s memakai gambar harian", day, ch)
        if path is None:
            img = _image_or_none(db, day)
            if not img:
                raise RuntimeError(f"gambar harian {day} tidak tersedia")
            if ch == "facebook":
                return FacebookClient(db).publish_photo(img, caption)
            image_url = public_url(db, day, portrait=ensure_portrait(db, day) is not None)
            if not image_url:
                raise RuntimeError("gambar Instagram butuh DASHBOARD_PUBLIC_URL https")
            return InstagramClient(db).publish_photo(image_url, caption, alt=img["alt"])
        if ch == "instagram":
            return InstagramClient(db).publish_reel(path, caption)
        if ch == "facebook":
            return FacebookClient(db).publish_video(path, payload["caption"][:255], caption)
        tags = [h.lstrip("#") for h in payload.get("hashtags", [])]
        return YouTubeClient(db).publish_short(path, payload["title"], caption, tags)
    if ch == "instagram_siang":
        return InstagramClient(db).publish_reel(ensure_video(db, day, NOON_SCRIPT), video_caption(payload))
    if ch == "facebook_siang":
        payload = {**payload, "caption": tag_caption(payload["caption"], ch, day)}
        return FacebookClient(db).publish_video(ensure_video(db, day, NOON_SCRIPT), payload["caption"][:255],
                                                video_caption(payload))
    raise ValueError(ch)


def _with_article_link(db: DB, day: str, caption: str) -> str:
    """Tambahkan link artikel hari yang sama, hanya bila artikelnya benar-benar sudah terbit di situs."""
    url = next((r["external_id"] or "" for r in db.content_for_day(day)
                if r["channel"] == "article" and r["status"] == "published"), "")
    if not url.startswith("https://") or url in caption:
        return caption
    return f"{caption.rstrip()}\n\nBaca artikel lengkapnya: {url}"


def _image_or_none(db: DB, day: str) -> dict | None:
    """Gambar harian + alt text. Konten tetap terbit tanpa gambar bila gambar gagal dibuat."""
    try:
        path = ensure_image(db, day)
    except Exception:
        log.exception("gambar %s gagal dibuat; terbit tanpa gambar", day)
        return None
    if not path:
        return None
    return {"path": path, "alt": (load_brief(db, day) or {}).get("alt_text", "")}


def ensure_video(db: DB, day: str, script: str = "tiktok") -> Path:
    """Video dari skrip `script`. Skrip malam (TikTok) dipakai bersama TikTok, Instagram, Facebook, dan YouTube."""
    rows = [r for r in db.content_for_day(day) if r["channel"] == script]
    if not rows:
        raise RuntimeError(f"tidak ada skrip video untuk {day}")
    if rows[0]["status"] in ("blocked", "rejected"):
        raise RuntimeError(f"skrip video {day} ditahan pemeriksa atau dibuang")
    path = video_path(day, script)
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)  # mis. konten diblokir lalu disetujui manual
    render_day(json.loads(rows[0]["payload"]), day, path, noon=script == NOON_SCRIPT)
    return path


def publish_row(db: DB, row) -> str:
    """Terbitkan satu baris konten dan perbarui statusnya. Melempar ulang bila gagal."""
    try:
        ext = publish_one(db, row)
    except Exception as e:
        log.exception("publish %s gagal", row["channel"])
        db.update_content(row["id"], status="failed", error=str(e)[:500])
        if not isinstance(e, NotLoggedIn):  # belum login: cukup terlihat di dashboard, jangan spam Telegram
            telegram.send(f"❌ Gagal terbit {row['channel']} {row['day']}: {str(e)[:300]}")
        raise
    db.update_content(row["id"], status="published", external_id=ext, error=None)
    return ext


def run_publish(db: DB, day: date | None = None, *, channels: frozenset[str] | set[str] | None = None) -> None:
    """Terbitkan konten approved hari itu; `channels` membatasi kanal (artikel pagi, sosmed malam)."""
    day = day or today()
    done = []
    for row in db.content_for_day(day.isoformat(), status="approved"):
        if row["channel"] == NOON_SCRIPT or channels is not None and row["channel"] not in channels:
            continue
        platform = CHANNEL_PLATFORM.get(row["channel"])
        if platform and not db.load_token(platform):
            log.info("lewati terbit %s: %s belum login", row["channel"], platform)
            continue
        try:
            done.append(f"{row['channel']}: {publish_row(db, row)}")
        except Exception:
            continue
    if done:
        telegram.send("📣 Terbit hari ini:\n" + "\n".join(done))


def content_callback(db: DB):
    def _h(action: str, content_id: int) -> str:
        row = db.content(content_id)
        if row is None:
            return "konten tidak ditemukan"
        if action != "ok":
            db.update_content(content_id, status="rejected")
            return f"{row['channel']} {row['day']} dibuang"
        db.update_content(content_id, status="approved")
        # Jam terbit kanal ini sudah lewat? langsung terbitkan kanal ini saja.
        at = publish_time(row["channel"])
        hh, mm = map(int, at.split(":"))
        now = datetime.now(get_settings().tz)
        if row["day"] < now.date().isoformat() or (now.hour, now.minute) >= (hh, mm):
            run_publish(db, date.fromisoformat(row["day"]), channels={row["channel"]})
            return f"{row['channel']} {row['day']} disetujui dan diterbitkan"
        return f"{row['channel']} {row['day']} disetujui, terbit {at} WIB"
    return _h
