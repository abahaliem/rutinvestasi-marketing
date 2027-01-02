"""Penyimpanan SQLite: antrean konten, lead, token OAuth, dan kuota harian."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS content (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    day         TEXT NOT NULL,             -- YYYY-MM-DD (WIB)
    channel     TEXT NOT NULL,             -- article | x_thread | tiktok | threads[_pagi|_siang] | instagram | facebook | youtube
    topic       TEXT NOT NULL,
    payload     TEXT NOT NULL,             -- JSON
    status      TEXT NOT NULL,             -- draft | approved | blocked | published | failed | rejected
    issues      TEXT NOT NULL DEFAULT '[]',
    external_id TEXT,
    error       TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    UNIQUE(day, channel)
);
CREATE TABLE IF NOT EXISTS leads (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    platform    TEXT NOT NULL,
    source_id   TEXT NOT NULL,
    kind        TEXT NOT NULL,             -- mention | search
    url         TEXT NOT NULL,
    author      TEXT NOT NULL,
    text        TEXT NOT NULL,
    score       INTEGER NOT NULL DEFAULT 0,
    reason      TEXT NOT NULL DEFAULT '',
    draft       TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL,             -- new | skipped | pending | queued | replied | rejected | failed
    reply_id    TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    UNIQUE(platform, source_id)
);
CREATE TABLE IF NOT EXISTS tokens (
    platform    TEXT PRIMARY KEY,
    data        TEXT NOT NULL,             -- JSON: access_token, refresh_token, expires_at, ...
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kv (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS watchlist (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    platform    TEXT NOT NULL,             -- x | threads | youtube
    handle      TEXT NOT NULL,             -- username tanpa @, atau @handle / ID channel YouTube
    label       TEXT NOT NULL DEFAULT '',
    active      INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL,
    UNIQUE(platform, handle)
);
CREATE TABLE IF NOT EXISTS metrics (
    content_id  INTEGER PRIMARY KEY REFERENCES content(id) ON DELETE CASCADE,
    views       INTEGER,                   -- NULL bila platform tidak menyediakan
    likes       INTEGER NOT NULL DEFAULT 0,
    comments    INTEGER NOT NULL DEFAULT 0,
    shares      INTEGER NOT NULL DEFAULT 0,
    saves       INTEGER NOT NULL DEFAULT 0,
    error       TEXT,
    measured_at TEXT,                      -- terakhir berhasil diambil; NULL = belum pernah
    fetched_at  TEXT NOT NULL              -- terakhir dicoba
);
CREATE TABLE IF NOT EXISTS used_topics (
    topic       TEXT PRIMARY KEY,
    used_at     TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DB:
    def __init__(self, path: Path | str):
        self.path = str(path)
        with self.conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def conn(self) -> Iterator[sqlite3.Connection]:
        c = sqlite3.connect(self.path, timeout=30)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()

    # ---- kv ----
    def get(self, key: str, default: str | None = None) -> str | None:
        with self.conn() as c:
            row = c.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def pop(self, key: str) -> str | None:
        """Ambil lalu hapus (atomik): dipakai untuk state login OAuth sekali pakai."""
        with self.conn() as c:
            row = c.execute("DELETE FROM kv WHERE key=? RETURNING value", (key,)).fetchone()
        return row["value"] if row else None

    def set(self, key: str, value: str) -> None:
        with self.conn() as c:
            c.execute(
                "INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )

    def incr_daily(self, key: str, day: str) -> int:
        k = f"count:{key}:{day}"
        n = int(self.get(k, "0") or 0) + 1
        self.set(k, str(n))
        return n

    def daily_count(self, key: str, day: str) -> int:
        return int(self.get(f"count:{key}:{day}", "0") or 0)

    # ---- tokens ----
    def save_token(self, platform: str, data: dict[str, Any]) -> None:
        with self.conn() as c:
            c.execute(
                "INSERT INTO tokens(platform,data,updated_at) VALUES(?,?,?) "
                "ON CONFLICT(platform) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                (platform, json.dumps(data), now_iso()),
            )

    def delete_token(self, platform: str) -> None:
        with self.conn() as c:
            c.execute("DELETE FROM tokens WHERE platform=?", (platform,))

    def load_token(self, platform: str) -> dict[str, Any] | None:
        with self.conn() as c:
            row = c.execute("SELECT data FROM tokens WHERE platform=?", (platform,)).fetchone()
        return json.loads(row["data"]) if row else None

    # ---- topics ----
    def used_topics(self) -> set[str]:
        with self.conn() as c:
            return {r["topic"] for r in c.execute("SELECT topic FROM used_topics")}

    def channel_topics(self, channel: str) -> set[str]:
        with self.conn() as c:
            return {r["topic"] for r in c.execute("SELECT topic FROM content WHERE channel=?", (channel,))}

    def mark_topic(self, topic: str) -> None:
        with self.conn() as c:
            c.execute("INSERT OR IGNORE INTO used_topics(topic,used_at) VALUES(?,?)", (topic, now_iso()))

    # ---- content ----
    def upsert_content(self, day: str, channel: str, topic: str, payload: dict, status: str, issues: list[str]) -> int:
        ts = now_iso()
        with self.conn() as c:
            c.execute(
                "INSERT INTO content(day,channel,topic,payload,status,issues,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(day,channel) DO UPDATE SET "
                "topic=excluded.topic,payload=excluded.payload,status=excluded.status,"
                "issues=excluded.issues,updated_at=excluded.updated_at",
                (day, channel, topic, json.dumps(payload, ensure_ascii=False), status, json.dumps(issues), ts, ts),
            )
            row = c.execute("SELECT id FROM content WHERE day=? AND channel=?", (day, channel)).fetchone()
        return int(row["id"])

    def content(self, content_id: int) -> sqlite3.Row | None:
        with self.conn() as c:
            return c.execute("SELECT * FROM content WHERE id=?", (content_id,)).fetchone()

    def content_for_day(self, day: str, status: str | None = None) -> list[sqlite3.Row]:
        q, args = "SELECT * FROM content WHERE day=?", [day]
        if status:
            q += " AND status=?"
            args.append(status)
        with self.conn() as c:
            return list(c.execute(q + " ORDER BY id", args))

    def article_payloads(self, exclude_day: str) -> list[tuple[str, dict]]:
        """(status, payload) semua artikel kecuali hari `exclude_day`."""
        with self.conn() as c:
            rows = c.execute("SELECT status, payload FROM content WHERE channel='article' AND day<>?",
                             (exclude_day,))
            return [(r["status"], json.loads(r["payload"])) for r in rows]

    def update_content(self, content_id: int, **fields: Any) -> None:
        self._update("content", content_id, fields)

    # ---- leads ----
    def add_lead(self, platform: str, source_id: str, kind: str, url: str, author: str, text: str) -> int | None:
        ts = now_iso()
        with self.conn() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO leads(platform,source_id,kind,url,author,text,status,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,'new',?,?)",
                (platform, source_id, kind, url, author, text, ts, ts),
            )
            return cur.lastrowid if cur.rowcount else None

    def lead(self, lead_id: int) -> sqlite3.Row | None:
        with self.conn() as c:
            return c.execute("SELECT * FROM leads WHERE id=?", (lead_id,)).fetchone()

    def recent_lead(self, platform: str, kind: str, author: str, since_iso: str) -> bool:
        with self.conn() as c:
            return c.execute("SELECT 1 FROM leads WHERE platform=? AND kind=? AND author=? AND created_at>=?",
                             (platform, kind, author, since_iso)).fetchone() is not None

    def queued_leads(self) -> list[sqlite3.Row]:
        """Balasan YouTube yang sudah disetujui dan menunggu jeda, yang paling lama antre lebih dulu."""
        with self.conn() as c:
            return list(c.execute("SELECT * FROM leads WHERE status='queued' ORDER BY updated_at, id"))

    def last_youtube_outreach(self) -> str | None:
        """Waktu balasan terakhir kita di video orang lain (bukan komentar di video sendiri)."""
        with self.conn() as c:
            return c.execute("SELECT MAX(updated_at) t FROM leads WHERE platform='youtube' AND kind!='comment' "
                             "AND status='replied'").fetchone()["t"]

    def update_lead(self, lead_id: int, **fields: Any) -> None:
        self._update("leads", lead_id, fields)

    def replied_authors_since(self, platform: str, since_iso: str) -> set[str]:
        with self.conn() as c:
            rows = c.execute(
                "SELECT author FROM leads WHERE platform=? AND status='replied' AND updated_at>=?",
                (platform, since_iso),
            )
            return {r["author"] for r in rows}

    # ---- daftar pantauan influencer ----
    def watchlist(self, active_only: bool = False) -> list[dict]:
        q = "SELECT * FROM watchlist" + (" WHERE active=1" if active_only else "") + " ORDER BY platform, handle"
        with self.conn() as c:
            return [dict(r) for r in c.execute(q)]

    def add_watch(self, platform: str, handle: str, label: str = "") -> int | None:
        with self.conn() as c:
            cur = c.execute("INSERT OR IGNORE INTO watchlist(platform,handle,label,created_at) VALUES(?,?,?,?)",
                            (platform, handle, label, now_iso()))
            return cur.lastrowid if cur.rowcount else None

    def set_watch_active(self, watch_id: int, active: bool) -> None:
        with self.conn() as c:
            c.execute("UPDATE watchlist SET active=? WHERE id=?", (int(active), watch_id))

    def delete_watch(self, watch_id: int) -> None:
        with self.conn() as c:
            c.execute("DELETE FROM watchlist WHERE id=?", (watch_id,))

    def replied_count_since(self, platform: str, author: str, since_iso: str) -> int:
        with self.conn() as c:
            return c.execute(
                "SELECT COUNT(*) n FROM leads WHERE platform=? AND author=? AND status='replied' AND updated_at>=?",
                (platform, author, since_iso),
            ).fetchone()["n"]

    # ---- metrik performa ----
    def published_since(self, day: str) -> list[sqlite3.Row]:
        with self.conn() as c:
            return list(c.execute(
                "SELECT * FROM content WHERE status='published' AND external_id IS NOT NULL AND day>=? "
                "ORDER BY day DESC, id", (day,)))

    def save_metrics(self, content_id: int, m: dict[str, Any] | None, error: str | None = None) -> None:
        m = m or {}
        with self.conn() as c:
            if m:
                c.execute(
                    "INSERT INTO metrics(content_id,views,likes,comments,shares,saves,error,measured_at,fetched_at) "
                    "VALUES(?,?,?,?,?,?,NULL,?,?) ON CONFLICT(content_id) DO UPDATE SET views=excluded.views,"
                    "likes=excluded.likes,comments=excluded.comments,shares=excluded.shares,saves=excluded.saves,"
                    "error=NULL,measured_at=excluded.measured_at,fetched_at=excluded.fetched_at",
                    (content_id, m.get("views"), m.get("likes") or 0, m.get("comments") or 0,
                     m.get("shares") or 0, m.get("saves") or 0, now_iso(), now_iso()))
            else:  # gagal: simpan pesan, angka terakhir yang berhasil tetap dipakai
                c.execute(
                    "INSERT INTO metrics(content_id,error,fetched_at) VALUES(?,?,?) "
                    "ON CONFLICT(content_id) DO UPDATE SET error=excluded.error, fetched_at=excluded.fetched_at",
                    (content_id, error, now_iso()))

    def metrics_since(self, day: str) -> list[dict]:
        with self.conn() as c:
            return [dict(r) for r in c.execute(
                "SELECT c.id, c.day, c.channel, c.topic, c.payload, c.external_id, m.views, m.likes, m.comments,"
                " m.shares, m.saves, m.error, m.measured_at, m.fetched_at FROM content c LEFT JOIN metrics m ON m.content_id=c.id"
                " WHERE c.status='published' AND c.day>=? ORDER BY c.day DESC, c.id", (day,))]

    def _update(self, table: str, row_id: int, fields: dict[str, Any]) -> None:
        if not fields:
            return
        fields = {**fields, "updated_at": now_iso()}
        cols = ", ".join(f"{k}=?" for k in fields)
        vals = [json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for v in fields.values()]
        with self.conn() as c:
            c.execute(f"UPDATE {table} SET {cols} WHERE id=?", (*vals, row_id))
