"""Cadangan harian data/: database (konten, metrik, login sosmed) dan kunci klien Bluesky.

Disimpan di data/backups/YYYY-MM-DD di server yang sama: melindungi dari database rusak atau salah hapus,
bukan dari kerusakan disk. Isinya memuat token OAuth, jadi aksesnya sama ketatnya dengan data/.
"""
from __future__ import annotations

import logging
import re
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from .config import get_settings

log = logging.getLogger(__name__)

KEEP_DAYS = 7
_DAY_DIR = re.compile(r"\d{4}-\d{2}-\d{2}")


def _healthy(path: Path) -> bool:
    with closing(sqlite3.connect(path)) as c:
        return c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def run(now: datetime | None = None) -> Path:
    """Buat cadangan hari ini, lalu hapus yang lebih lama dari KEEP_DAYS cadangan terakhir."""
    s = get_settings()
    root = s.data_dir / "backups"
    folder = root / (now or datetime.now(s.tz)).strftime("%Y-%m-%d")
    tmp = root / f".{folder.name}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, mode=0o700)
    root.chmod(0o700)
    try:
        copy = tmp / s.db_path.name
        # API backup SQLite: aman walau database sedang ditulis.
        with closing(sqlite3.connect(s.db_path)) as src, closing(sqlite3.connect(copy)) as dst:
            src.backup(dst)
        if not _healthy(copy):
            raise RuntimeError("cadangan database rusak (integrity_check gagal)")
        copy.chmod(0o600)
        for key in s.data_dir.glob("*.pem"):
            shutil.copy2(key, tmp / key.name)
        if folder.exists():
            shutil.rmtree(folder)
        tmp.rename(folder)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    days = sorted(p for p in root.iterdir() if p.is_dir() and _DAY_DIR.fullmatch(p.name))
    for old in days[:-KEEP_DAYS]:
        shutil.rmtree(old)
    log.info("cadangan database tersimpan: %s", folder)
    return folder
