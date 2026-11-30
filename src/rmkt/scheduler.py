"""Proses yang berjalan terus di server (systemd) dan menjalankan semua jadwal."""
from __future__ import annotations

import logging

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from . import metrics, pipeline
from .config import get_settings
from .db import DB
from .leads import comments, hunter, search
from .notify import telegram

log = logging.getLogger(__name__)


def _safe(name: str, fn, *args):
    def run():
        try:
            fn(*args)
        except Exception as e:
            log.exception("job %s gagal", name)
            try:
                telegram.send(f"⚠️ Job {name} gagal: {str(e)[:300]}")
            except Exception:
                log.exception("telegram juga gagal")
    return run


def main() -> None:
    s = get_settings()
    db = DB(s.db_path)
    sched = BlockingScheduler(timezone=s.tz)

    gh, gm = map(int, s.content_generate_at.split(":"))
    ph, pm = map(int, s.content_publish_at.split(":"))
    sched.add_job(_safe("generate", pipeline.run_generate, db), CronTrigger(hour=gh, minute=gm), id="generate",
                  misfire_grace_time=3600, coalesce=True)
    sched.add_job(_safe("publish", pipeline.run_publish, db), CronTrigger(hour=ph, minute=pm), id="publish",
                  misfire_grace_time=3600, coalesce=True)
    sched.add_job(_safe("mentions", hunter.scan_mentions, db), "interval", minutes=15, id="mentions",
                  coalesce=True, max_instances=1)
    sched.add_job(_safe("comments", comments.scan_comments, db), "interval", minutes=15, id="comments",
                  coalesce=True, max_instances=1)
    sched.add_job(_safe("lead_search", search.scan_all, db), "interval", hours=2, id="lead_search",
                  coalesce=True, max_instances=1)

    sched.add_job(_safe("metrics", metrics.refresh, db), "interval", hours=6, id="metrics",
                  coalesce=True, max_instances=1)

    handlers = {"lead": hunter.handle_callback(db), "content": pipeline.content_callback(db)}
    sched.add_job(_safe("telegram", telegram.poll, db, handlers), "interval", seconds=10, id="telegram",
                  coalesce=True, max_instances=1)

    log.info("scheduler mulai: generate %s, publish %s WIB", s.content_generate_at, s.content_publish_at)
    telegram.send("🟢 Mesin pemasaran Rutinvestasi aktif.")
    sched.start()
