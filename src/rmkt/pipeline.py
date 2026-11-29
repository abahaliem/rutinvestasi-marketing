"""Alur harian: buat konten -> render video -> terbitkan sesuai jadwal."""
from __future__ import annotations

import json
import logging
from datetime import date, datetime
from pathlib import Path

from .config import get_settings
from .content.generator import generate_daily
from .db import DB
from .notify import telegram
from .publish import website
from .publish.tiktok import TikTokClient
from .publish.x import XClient
from .video.render import render_video

log = logging.getLogger(__name__)


def today() -> date:
    return datetime.now(get_settings().tz).date()


def video_path(day: str) -> Path:
    return get_settings().output_dir / "videos" / f"{day}.mp4"


def run_generate(db: DB, day: date | None = None) -> None:
    day = day or today()
    ids = generate_daily(db, day)
    rows = [db.content(i) for i in ids]

    for r in rows:
        if r["channel"] == "tiktok" and r["status"] != "blocked":
            try:
                p = video_path(r["day"])
                p.parent.mkdir(parents=True, exist_ok=True)
                render_video(json.loads(r["payload"]), p)
            except Exception as e:
                log.exception("render video gagal")
                db.update_content(r["id"], status="failed", error=f"render: {e}")

    s = get_settings()
    for r in [db.content(i) for i in ids]:
        label = {"article": "Artikel", "x_thread": "Thread X", "tiktok": "Video TikTok"}[r["channel"]]
        issues = json.loads(r["issues"])
        if r["status"] == "blocked":
            telegram.send(f"⛔ {label} {r['day']} diblokir pemeriksa:\n- " + "\n- ".join(issues),
                          buttons=[("Terbitkan tetap", f"content:ok:{r['id']}"), ("Buang", f"content:no:{r['id']}")])
        elif r["status"] == "draft":
            telegram.send(f"📝 {label} {r['day']} menunggu persetujuan\nTopik: {r['topic']}\n\n{_preview(r)}",
                          buttons=[("✅ Setujui", f"content:ok:{r['id']}"), ("🗑 Buang", f"content:no:{r['id']}")])
    if s.content_auto_publish:
        telegram.send(f"✅ Konten {day.isoformat()} siap, terbit otomatis pukul {s.content_publish_at} WIB.\n"
                      f"Topik: {rows[0]['topic']}")


def _preview(row) -> str:
    p = json.loads(row["payload"])
    if row["channel"] == "article":
        return f"{p['title']}\n{p['meta_description']}"
    if row["channel"] == "x_thread":
        return "\n\n".join(p["posts"][:3]) + ("\n…" if len(p["posts"]) > 3 else "")
    return p["hook"] + "\n" + p["caption"]


def publish_one(db: DB, row) -> str:
    payload = json.loads(row["payload"])
    ch = row["channel"]
    if ch == "article":
        return website.publish_article(payload, row["day"])
    if ch == "x_thread":
        ids = XClient(db).post_thread(payload["posts"])
        return ids[0]
    if ch == "tiktok":
        caption = payload["caption"] + " " + " ".join("#" + h.lstrip("#") for h in payload["hashtags"])
        path = video_path(row["day"])
        if not path.exists():  # mis. konten diblokir lalu disetujui manual
            path.parent.mkdir(parents=True, exist_ok=True)
            render_video(payload, path)
        return TikTokClient(db).publish_video(path, caption)
    raise ValueError(ch)


def publish_row(db: DB, row) -> str:
    """Terbitkan satu baris konten dan perbarui statusnya. Melempar ulang bila gagal."""
    try:
        ext = publish_one(db, row)
    except Exception as e:
        log.exception("publish %s gagal", row["channel"])
        db.update_content(row["id"], status="failed", error=str(e)[:500])
        telegram.send(f"❌ Gagal terbit {row['channel']} {row['day']}: {str(e)[:300]}")
        raise
    db.update_content(row["id"], status="published", external_id=ext, error=None)
    return ext


def run_publish(db: DB, day: date | None = None) -> None:
    day = day or today()
    done = []
    for row in db.content_for_day(day.isoformat(), status="approved"):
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
        # Jam terbit sudah lewat? langsung terbitkan.
        s = get_settings()
        hh, mm = map(int, s.content_publish_at.split(":"))
        now = datetime.now(s.tz)
        if row["day"] < now.date().isoformat() or (now.hour, now.minute) >= (hh, mm):
            run_publish(db, date.fromisoformat(row["day"]))
            return f"{row['channel']} {row['day']} disetujui dan diterbitkan"
        return f"{row['channel']} {row['day']} disetujui, terbit {s.content_publish_at} WIB"
    return _h
