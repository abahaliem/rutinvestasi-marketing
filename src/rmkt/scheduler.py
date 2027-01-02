"""Proses yang berjalan terus di server (systemd) dan menjalankan semua jadwal."""
from __future__ import annotations

import json
import logging
import time

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from . import backup, followers, metrics, pipeline
from .config import get_settings
from .content.generator import THREADS_EXTRA
from .db import DB
from .leads import comments, hunter, search
from .notify import telegram
from .publish.oauth import NotLoggedIn

log = logging.getLogger(__name__)


# Error yang sama dari job yang sama hanya dikirim ulang ke Telegram setelah selang ini.
ALERT_REPEAT_SECONDS = 24 * 3600
# Job yang gagalnya tidak dikirim ke Telegram (job telegram sendiri: koneksinya yang bermasalah).
NO_ALERT_JOBS = {"telegram"}


def _now() -> float:
    return time.time()


def _safe(db: DB, name: str, fn, *args):
    """Jalankan job; peringatan Telegram tanpa spam.

    - Platform yang belum login (NotLoggedIn) tidak pernah dilaporkan: statusnya sudah ada di dashboard.
    - Error yang sama hanya dilaporkan sekali per ALERT_REPEAT_SECONDS; error lain langsung dilaporkan.
    - Setelah job berhasil lagi, catatannya dihapus sehingga kegagalan berikutnya dilaporkan.
    """
    key = f"alert:{name}"

    def run():
        try:
            fn(*args)
        except NotLoggedIn as e:
            log.info("job %s dilewati: %s", name, e)
            return
        except Exception as e:
            log.exception("job %s gagal", name)
            if name in NO_ALERT_JOBS:
                return
            msg = str(e)[:300]
            now = _now()
            last = json.loads(db.get(key) or "{}")
            if last.get("msg") == msg and now - last.get("at", 0) < ALERT_REPEAT_SECONDS:
                return
            db.set(key, json.dumps({"msg": msg, "at": now}))
            telegram.send(f"⚠️ Job {name} gagal: {msg}")
            return
        if db.get(key):
            db.pop(key)
    return run


def _publish(db: DB, channels: frozenset[str]) -> None:
    pipeline.run_publish(db, channels=channels)


def main() -> None:
    s = get_settings()
    db = DB(s.db_path)
    sched = BlockingScheduler(timezone=s.tz)

    ph, pm = map(int, s.content_publish_at.split(":"))
    ah, am = map(int, s.article_publish_at.split(":"))
    attempts = pipeline.generate_attempts(s.content_generate_at, s.article_publish_at)
    for n, at in enumerate(attempts, 1):
        gh, gm = map(int, at.split(":"))
        sched.add_job(_safe(db, "generate", pipeline.ensure_generated, db, n == len(attempts)),
                      CronTrigger(hour=gh, minute=gm), id="generate" if n == 1 else f"generate_{n}",
                      misfire_grace_time=3600, coalesce=True)
    sched.add_job(_safe(db, "backup", backup.run), CronTrigger(hour=3, minute=0), id="backup",
                  misfire_grace_time=6 * 3600, coalesce=True)
    sched.add_job(_safe(db, "bersih_video", pipeline.clean_videos), CronTrigger(hour=3, minute=10), id="bersih_video",
                  misfire_grace_time=6 * 3600, coalesce=True)
    fh, fm = map(int, s.follower_report_at.split(":"))
    sched.add_job(_safe(db, "pengikut", followers.report, db), CronTrigger(hour=fh, minute=fm), id="pengikut",
                  misfire_grace_time=3600, coalesce=True)
    sched.add_job(_safe(db, "publish_article", _publish, db, pipeline.ARTICLE_CHANNELS),
                  CronTrigger(hour=ah, minute=am), id="publish_article", misfire_grace_time=3600, coalesce=True)
    sched.add_job(_safe(db, "publish", _publish, db, pipeline.SOCIAL_CHANNELS),
                  CronTrigger(hour=ph, minute=pm), id="publish", misfire_grace_time=3600, coalesce=True)
    if s.threads_extra_posts:
        for ch in THREADS_EXTRA:
            hh, mm = map(int, pipeline.publish_time(ch).split(":"))
            sched.add_job(_safe(db, f"publish_{ch}", _publish, db, frozenset({ch})), CronTrigger(hour=hh, minute=mm),
                          id=f"publish_{ch}", misfire_grace_time=3600, coalesce=True)
    if s.video_enabled:
        for name, at, channels in (("publish_gambar_pagi", s.image_morning_at, pipeline.MORNING_IMAGE_CHANNELS),
                                   ("publish_video_siang", s.video_noon_at, pipeline.NOON_VIDEO_CHANNELS)):
            hh, mm = map(int, at.split(":"))
            sched.add_job(_safe(db, name, _publish, db, channels), CronTrigger(hour=hh, minute=mm), id=name,
                          misfire_grace_time=3600, coalesce=True)
    sched.add_job(_safe(db, "mentions", hunter.scan_mentions, db), "interval", minutes=15, id="mentions",
                  coalesce=True, max_instances=1)
    sched.add_job(_safe(db, "comments", comments.scan_comments, db), "interval", minutes=15, id="comments",
                  coalesce=True, max_instances=1)
    sched.add_job(_safe(db, "antrean_youtube", hunter.send_queued, db), "interval", minutes=1, id="antrean_youtube",
                  coalesce=True, max_instances=1)
    sched.add_job(_safe(db, "lead_search", search.scan_all, db), "interval", hours=2, id="lead_search",
                  coalesce=True, max_instances=1)

    sched.add_job(_safe(db, "metrics", metrics.refresh, db), "interval", hours=6, id="metrics",
                  coalesce=True, max_instances=1)

    handlers = {"lead": hunter.handle_callback(db), "content": pipeline.content_callback(db)}
    sched.add_job(_safe(db, "telegram", telegram.poll, db, handlers), "interval", seconds=10, id="telegram",
                  coalesce=True, max_instances=1)

    log.info("scheduler mulai: generate %s, artikel %s, sosmed %s, Threads tambahan %s WIB", s.content_generate_at,
             s.article_publish_at, s.content_publish_at,
             f"{s.threads_morning_at} dan {s.threads_noon_at}" if s.threads_extra_posts else "mati")
    telegram.send("🟢 Mesin pemasaran Rutinvestasi aktif.")
    sched.start()
