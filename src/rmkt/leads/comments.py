"""Balas otomatis komentar di postingan kita: Threads, Instagram, Facebook Page, dan YouTube.

Komentar di X datang lewat mention dan sudah ditangani `hunter.scan_mentions`.
TikTok belum menyediakan API untuk membaca/membalas komentar, jadi tidak didukung.

Aturan (sesuai CLAUDE.md):
- Hanya membalas orang yang berkomentar di postingan KITA (mereka yang memulai).
- AI memilih: balas, lewati (spam/promosi/kasar/emoji saja), atau teruskan ke manusia
  (keluhan akun/pembayaran, data pribadi, hal sensitif). Yang diteruskan masuk ke menu Lead
  di dashboard dan Telegram dengan tombol Kirim/Lewati.
- Balasan diperiksa guardrails; yang gagal tidak dikirim otomatis.
- Batas: satu balasan per komentar, maks 3 balasan per orang per 24 jam per platform,
  dan kuota harian per platform (COMMENT_MAX_REPLIES_PER_DAY).
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Callable, Literal

from pydantic import BaseModel, Field

from .. import guardrails, llm
from ..config import get_settings
from ..db import DB
from ..notify import telegram
from ..publish import bluesky, meta, youtube
from ..tracking import tag_reply

log = logging.getLogger(__name__)

# kanal konten -> (platform token, baca komentar, balas komentar, batas karakter balasan)
SOURCES: dict[str, tuple[str, Callable[[DB, str], list[dict]], Callable[[DB, str, str], str], int]] = {
    "threads": ("threads", meta.threads_comments, meta.threads_reply, 480),
    "instagram": ("instagram", meta.instagram_comments, meta.instagram_reply, 600),
    "facebook": ("facebook", meta.facebook_comments, meta.facebook_reply, 600),
    "youtube": ("youtube", youtube.youtube_comments, youtube.youtube_reply, 600),
    "bluesky": ("bluesky", bluesky.bluesky_comments, bluesky.bluesky_reply, 300),
}
PLATFORM_LABEL = {"threads": "Threads", "instagram": "Instagram", "facebook": "Facebook", "youtube": "YouTube",
                  "bluesky": "Bluesky"}
MAX_PER_AUTHOR_24H = 3


class CommentReply(BaseModel):
    action: Literal["reply", "skip", "escalate"] = Field(
        description="reply = balas otomatis; skip = tidak perlu dibalas (spam, promosi, kasar, bot, tidak "
                    "bermakna); escalate = perlu manusia (keluhan akun/pembayaran/bug aplikasi, minta data "
                    "pribadi, ancaman, hukum, atau kamu tidak yakin)")
    reason: str = Field(description="Alasan singkat, 1 kalimat")
    text: str = Field(description="Isi balasan bila action = reply atau escalate (draft untuk manusia); "
                                  "kosong bila skip")


REPLY_SYSTEM = """Kamu admin akun resmi Rutinvestasi ({site}), aplikasi pencatat investasi yang membantu
orang melihat nilai aset totalnya. Kamu membalas komentar orang di postingan kami.

Tulis seperti admin manusia yang benar-benar membaca komentarnya, bukan bot:
- Tanggapi isi spesifik komentarnya. Kalau mereka curhat, akui dulu perasaannya dengan tulus
  sebelum memberi saran. Kalau bertanya, jawab langsung ke intinya.
- Ikuti nada mereka: santai dibalas santai, formal dibalas lebih rapi. Bahasa Indonesia sehari-hari
  (boleh "nggak", "banget", "sih", "kok"), atau bahasa Inggris bila mereka menulis dalam bahasa Inggris.
- Pendek seperti balasan komentar biasa: 1-3 kalimat. Boleh sapa nama depannya sekali bila wajar.
- Hindari kalimat template dan klise: "Terima kasih atas komentarnya!", "Halo kak, terima kasih
  sudah mampir", "Semoga bermanfaat ya!", "Jangan lupa follow", "Yuk ...". Variasikan pembuka.
- Maksimal satu emoji, tanpa hashtag, tanpa tautan kecuali mereka minta (boleh sebut {site}).
- Jangan menyebut Rutinvestasi kecuali relevan dengan pertanyaannya; jangan jualan.
- Bicara sebagai tim Rutinvestasi ("kami"). Jangan berpura-pura sebagai pengguna biasa, jangan
  mengarang pengalaman pribadi, testimoni, angka pengguna, atau fitur yang tidak kamu ketahui.
- Rupiah ditulis penuh "Rp. 1.234.567", jangan rb/jt/juta. Pakai "nilai aset", bukan "net worth".
- Bukan nasihat investasi: jangan menyarankan beli/jual/tahan efek tertentu, jangan menebak harga,
  jangan menjanjikan keuntungan. Kalau mereka minta rekomendasi saham/produk, tolak dengan ramah
  lalu beri satu prinsip umum yang berguna.
- Kalau ada keluhan akun, pembayaran, atau bug aplikasi: action = escalate, draft balasan empatik
  yang meminta mereka DM tanpa menjanjikan apa pun.
- Pujian atau terima kasih singkat: balas hangat dan singkat, jangan berlebihan.
"""


def _system() -> str:
    return REPLY_SYSTEM.replace("{site}", get_settings().site_url)


def draft(post_text: str, author: str, comment: str, limit: int) -> CommentReply:
    prompt = (f"Postingan kami:\n{post_text[:1500]}\n\nKomentar dari {author}:\n{comment[:1500]}\n\n"
              f"Batas balasan: {limit} karakter.")
    return llm.generate(_system(), prompt, CommentReply, effort="low", max_tokens=2048)


def _post_text(row) -> str:
    p = json.loads(row["payload"])
    if "posts" in p:
        return "\n\n".join(p["posts"][:3])
    return "\n".join(x for x in (p.get("title", ""), p.get("caption", "")) if x)


def _today() -> str:
    return datetime.now(get_settings().tz).date().isoformat()


def _blocked(db: DB, platform: str, author: str) -> str | None:
    if db.daily_count(f"comment_reply:{platform}", _today()) >= get_settings().comment_max_replies_per_day:
        return "kuota balasan harian habis"
    since = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
    if db.replied_count_since(platform, author, since) >= MAX_PER_AUTHOR_24H:
        return "orang ini sudah dibalas 3 kali dalam 24 jam"
    return None


def send(db: DB, lead_id: int) -> str:
    """Kirim draft balasan komentar (otomatis, atau setelah disetujui di dashboard/Telegram)."""
    lead = db.lead(lead_id)
    if lead is None:
        return "lead tidak ditemukan"
    if lead["status"] == "replied":
        return "sudah dibalas"
    platform = lead["platform"]
    if platform == "instagram" and lead["kind"] == "search":
        return ("Instagram tidak mengizinkan balasan ke postingan orang lain lewat API. Buka tautannya, "
                "tempel draft, lalu tandai sudah dibalas.")
    reason = _blocked(db, platform, lead["author"])
    if reason:
        return f"Tidak dikirim: {reason}"
    text = tag_reply(lead["draft"], platform, lead["kind"])
    if platform == "youtube" and lead["kind"] == "watch_post":
        reply_id = youtube.youtube_top_comment(db, lead["source_id"], text)
    else:
        reply_id = SOURCES[platform][2](db, lead["source_id"], text)
    db.incr_daily(f"comment_reply:{platform}", _today())
    db.update_lead(lead_id, status="replied", reply_id=reply_id)
    return f"Balasan terkirim ke {lead['author']} di {PLATFORM_LABEL[platform]}"


def _handle(db: DB, platform: str, row, c: dict, limit: int) -> None:
    lead_id = db.add_lead(platform, c["id"], "comment", c["url"], c["author"], c["text"])
    if lead_id is None:
        return  # sudah pernah diproses
    r = draft(_post_text(row), c["author"], c["text"], limit)
    if r.action == "skip":
        db.update_lead(lead_id, status="skipped", reason=r.reason)
        return
    text = r.text.strip()[:limit]
    issues = guardrails.check_text(text) if text else ["balasan kosong"]
    if platform == "youtube":
        issues += guardrails.check_no_links(text)
    db.update_lead(lead_id, status="pending", reason=r.reason, draft=text)

    label = PLATFORM_LABEL[platform]
    if r.action == "reply" and not issues and get_settings().comment_autoreply \
            and not _blocked(db, platform, c["author"]):
        msg = send(db, lead_id)
        telegram.send(f"💬 Balas komentar {label} otomatis\n{c['url']}\n\n«{c['text'][:300]}»\n\n↪ {text}\n\n{msg}")
        return
    why = "; ".join(issues) if issues else r.reason
    telegram.send(
        f"🙋 Komentar {label} perlu dicek\n{c['url']}\n{why}\n\n«{c['text'][:500]}»\n\nDraft balasan:\n{text}",
        buttons=[("✅ Kirim", f"lead:ok:{lead_id}"), ("⏭ Lewati", f"lead:no:{lead_id}")],
    )


# Kanal yang komentarnya dipantau; awalan sebelum "_" adalah platformnya.
WATCHED_CHANNELS = ("threads", "threads_pagi", "threads_siang", "instagram", "instagram_pagi", "instagram_siang",
                    "facebook", "facebook_pagi", "facebook_siang", "youtube")


def scan_comments(db: DB) -> None:
    """Periksa komentar baru di postingan yang terbit dalam COMMENT_WATCH_DAYS hari terakhir."""
    s = get_settings()
    since = (datetime.now(s.tz).date() - timedelta(days=s.comment_watch_days)).isoformat()
    with db.conn() as conn:
        rows = list(conn.execute(
            "SELECT * FROM content WHERE status='published' AND external_id IS NOT NULL AND day>=? "
            f"AND channel IN ({','.join('?' * len(WATCHED_CHANNELS))}) ORDER BY day DESC", (since, *WATCHED_CHANNELS)))
    for row in rows:
        platform, fetch, _, limit = SOURCES[row["channel"].split("_")[0]]  # threads_pagi -> threads
        if not db.load_token(platform):
            continue
        try:
            comments = fetch(db, row["external_id"])
        except Exception as e:
            log.warning("baca komentar %s %s gagal: %s", platform, row["day"], e)
            continue
        for c in comments:
            if c["own"] or not c["text"].strip():
                continue
            try:
                _handle(db, platform, row, c, limit)
            except Exception:
                log.exception("balas komentar %s gagal", platform)
