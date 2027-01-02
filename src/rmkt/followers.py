"""Laporan pengikut harian ke Telegram, dibandingkan dengan target. Angka hanya dari API resmi."""
from __future__ import annotations

import json
import logging
import math
from datetime import date, datetime
from typing import Callable

import httpx

from .config import get_settings
from .db import DB
from .notify import telegram
from .publish.meta import _check
from .publish.oauth import TH_GRAPH, facebook_token, instagram_token, meta_graph, threads_token

log = logging.getLogger(__name__)
KEY = "followers"  # {"YYYY-MM-DD": {platform: jumlah}}
LABEL = {"instagram": "Instagram", "facebook": "Facebook", "threads": "Threads"}


def today() -> date:
    return datetime.now(get_settings().tz).date()


def _followers(url: str, token: str) -> int:
    r = httpx.get(url, params={"fields": "followers_count", "access_token": token}, timeout=30)
    return int(_check(r, "baca pengikut")["followers_count"])


def _instagram(db: DB) -> int:
    tok = instagram_token(db)
    return _followers(f"{meta_graph()}/{tok['user_id']}", tok["access_token"])


def _facebook(db: DB) -> int:
    tok = facebook_token(db)
    return _followers(f"{meta_graph()}/{tok['page_id']}", tok["access_token"])


def _threads(db: DB) -> int:
    r = httpx.get(f"{TH_GRAPH}/v1.0/me/threads_insights",
                  params={"metric": "followers_count", "access_token": threads_token(db)["access_token"]}, timeout=30)
    return int(_check(r, "baca pengikut")["data"][0]["total_value"]["value"])


READERS: dict[str, Callable[[DB], int]] = {"instagram": _instagram, "facebook": _facebook, "threads": _threads}


def _number(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def report(db: DB) -> None:
    """Catat jumlah pengikut hari ini dan kirim ke Telegram. Platform yang belum login dilewati."""
    day = today()
    history: dict[str, dict[str, int]] = json.loads(db.get(KEY) or "{}")
    before = [history[d] for d in sorted(history) if d < day.isoformat()]
    counts, lines, total = {}, [], 0
    for platform, read in READERS.items():
        if not db.load_token(platform):
            continue
        last = next((h[platform] for h in reversed(before) if platform in h), None)
        try:
            n = counts[platform] = read(db)
        except Exception as e:  # pesan error bisa memuat URL bertoken: catat jenisnya saja
            log.warning("pengikut %s gagal dibaca (%s)", platform, type(e).__name__)
            lines.append(f"{LABEL[platform]}: tidak terbaca" + (f", terakhir {_number(last)}" if last is not None else ""))
            total += last or 0
            continue
        change = n - last if last is not None else 0
        lines.append(f"{LABEL[platform]}: {_number(n)} ({'+' if change > 0 else ''}{change})")
        total += n
    if not lines:
        return
    history[day.isoformat()] = {**history.get(day.isoformat(), {}), **counts}
    db.set(KEY, json.dumps(history))

    s = get_settings()
    left = s.follower_target - total
    days = (date.fromisoformat(s.follower_target_date) - day).days
    summary = f"Total: {_number(total)} dari {_number(s.follower_target)}"
    if left <= 0:
        summary += " 🎉 target tercapai"
    elif days > 0:
        summary += f"\n{days} hari lagi, perlu sekitar {_number(math.ceil(left / days))} per hari"
    telegram.send("📈 Pengikut " + day.strftime("%d-%m-%Y") + "\n" + "\n".join(lines) + "\n\n" + summary)
