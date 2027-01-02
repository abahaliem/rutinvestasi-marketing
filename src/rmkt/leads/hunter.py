"""AI Lead Hunter untuk X.

Dua jalur dengan aturan berbeda:

1. MENTION (orang menyapa/menyebut @akun kita) -> boleh dibalas otomatis.
   Mereka yang memulai percakapan, jadi ini sesuai aturan otomasi X.

2. PENCARIAN (orang asing yang mengeluh soal mencatat investasi) -> AI menilai
   dan menulis draft balasan, lalu dikirim ke Telegram. Balasan baru terkirim
   setelah tombol "Kirim" ditekan. Aturan otomasi X melarang balasan otomatis
   ke orang yang tidak berinteraksi dengan akun kita; melanggarnya berisiko akun
   dibatasi atau di-suspend. Karena itu jalur ini sengaja tidak bisa diubah
   menjadi otomatis lewat konfigurasi.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field

from .. import guardrails, llm
from ..config import ai_settings, get_settings
from ..db import DB
from ..notify import telegram
from ..publish.oauth import NotLoggedIn
from ..publish.x import XClient
from ..tracking import tag_reply

log = logging.getLogger(__name__)

# Jeda antar balasan kita di video orang lain. Banyak balasan beruntun terlihat seperti spam.
YOUTUBE_GAP_MINUTES = 5

SEARCH_QUERIES = [
    '("catat investasi" OR "nyatet investasi" OR "mencatat investasi") lang:id -is:retweet',
    '("portofolio" ("ribet" OR "pusing" OR "berantakan" OR "bingung")) lang:id -is:retweet',
    '("aplikasi" ("catat saham" OR "catat reksa dana" OR "pencatat investasi")) lang:id -is:retweet',
    '("excel" ("investasi" OR "portofolio") ("ribet" OR "capek" OR "males")) lang:id -is:retweet',
    '("total aset" OR "nilai aset") ("berapa" OR "hitung" OR "ngitung") lang:id -is:retweet',
]


class Score(BaseModel):
    relevant: bool = Field(description="True bila orang ini punya masalah atau pertanyaan yang bisa kita bantu")
    score: int = Field(description="0-10, seberapa besar Rutinvestasi bisa membantu orang ini")
    reason: str = Field(description="Alasan singkat, 1 kalimat")


class Reply(BaseModel):
    text: str = Field(description="Isi balasan, maks 260 karakter")
    mentions_product: bool


SCORE_SYSTEM = """Kamu menilai post media sosial berbahasa Indonesia untuk tim Rutinvestasi,
aplikasi pencatat investasi (saham, reksa dana, obligasi, emas) yang juga rutin mengedukasi pemula.
Nilai 8-10: penulis jelas kesulitan mencatat, merekap, atau memantau investasinya, atau mencari alat untuk itu.
Nilai 7-8: pemula yang sungguh bertanya atau bingung soal dasar keuangan dan investasi (cara mulai, dana
darurat, beda produk, cara memilih aplikasi, cara cek keamanan), dan bisa dijawab singkat dengan edukasi
umum tanpa menyuruh membeli apa pun.
Nilai 0-4: promosi, bot, berita, sinyal saham, minta rekomendasi efek tertentu, pertanyaan khusus untuk
pembuat video, candaan, pujian, curhat rugi tanpa pertanyaan, politik, agama, atau kalimat yang tidak jelas."""

REPLY_SYSTEM = f"""Kamu menulis balasan media sosial atas nama akun resmi Rutinvestasi
({{site}}), aplikasi pencatat investasi.

Cara menulis:
- Seperti admin manusia yang benar-benar membaca post-nya, bukan bot. Tanggapi isi spesifiknya.
  Kalau mereka curhat, akui dulu perasaannya dengan tulus. Ikuti nada mereka; bahasa sehari-hari
  (boleh "nggak", "banget", "sih"), 1-3 kalimat.
- Hindari template dan klise: "Terima kasih atas komentarnya!", "Halo kak", "Semoga bermanfaat ya!",
  "Jangan lupa follow". Variasikan pembuka.
- Bantu dulu: beri satu tips konkret yang langsung berguna.
- Sebut Rutinvestasi hanya bila post-nya memang soal mencatat, merekap, atau memantau investasi, satu kali,
  tanpa memaksa. Untuk pertanyaan lain, cukup jawab tanpa menyebut produk. Karena ini akun resmi,
  jangan berpura-pura sebagai pengguna biasa atau orang yang tidak punya hubungan dengan Rutinvestasi.
- Maksimal 260 karakter, tanpa hashtag, maksimal satu emoji.
- Rupiah ditulis penuh "Rp. 1.234.567"; jangan rb/jt/juta. Pakai "nilai aset", bukan "net worth".
- Jangan beri rekomendasi beli/jual efek tertentu dan jangan menjanjikan keuntungan.
- Jangan mengatur ke mana uang orang itu harus ditaruh ("taruh di RDPU", "pindah ke saham"); jelaskan
  pertimbangannya (tujuan, jangka waktu, risiko) supaya mereka memutuskan sendiri.
- Jangan menyatakan suatu aplikasi, produk, atau perusahaan aman atau tidak aman; ajarkan cara mengecek
  izinnya di OJK.
- Bila post berisi pertanyaan di luar kemampuanmu atau keluhan soal akun/pembayaran, minta mereka
  menghubungi support lewat DM, jangan menebak."""


def _reply_system() -> str:
    return REPLY_SYSTEM.replace("{site}", get_settings().site_url)


def score_post(text: str) -> Score:
    return llm.generate(SCORE_SYSTEM, f"Post:\n{text}", Score,
                        model=ai_settings()["llm_filter_model"], effort="low", max_tokens=1024)


def draft_reply(author: str, text: str, kind: str) -> Reply:
    ctx = {
        "mention": "Orang ini menyebut/membalas akun kita.",
        "watch": "Ini komentar orang di postingan influencer lain, bukan di akun kita. Balas hanya bila "
                 "benar-benar membantu, sopan, tidak menyerobot pembicaraan, dan tidak jualan.",
        "watch_post": "Ini postingan influencer/akun lain tentang investasi. Tulis SATU komentar dari akun "
                      "resmi kita yang menambah nilai untuk pembahasan itu (tips konkret atau sudut pandang "
                      "tambahan). Jangan promosi, jangan menyebut Rutinvestasi kecuali sangat relevan.",
    }.get(kind, "Orang ini tidak menyapa akun kita; balasan harus benar-benar membantu dan sopan.")
    if kind != "mention":
        ctx += (" Jangan menulis alamat situs atau tautan apa pun; cukup sebut namanya, "
                "misalnya \"kontak OJK 157\".")
    return llm.generate(_reply_system(), f"{ctx}\n\nPost dari @{author}:\n{text}", Reply,
                        effort="medium", max_tokens=2048)


def _today() -> str:
    return datetime.now(get_settings().tz).date().isoformat()


def _can_reply(db: DB, author: str) -> str | None:
    s = get_settings()
    if db.daily_count("x_reply", _today()) >= s.x_max_replies_per_day:
        return "kuota balasan harian habis"
    since = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat(timespec="seconds")
    if author in db.replied_authors_since("x", since):
        return "sudah dibalas dalam 24 jam terakhir"
    return None


def send_reply(db: DB, lead_id: int) -> str:
    lead = db.lead(lead_id)
    if lead is None:
        return "lead tidak ditemukan"
    if lead["platform"] != "x":  # komentar Threads/Instagram/Facebook/YouTube
        from .comments import send
        return send(db, lead_id)
    if lead["status"] == "replied":
        return "sudah dibalas"
    blocked = _can_reply(db, lead["author"])
    if blocked:
        return f"Tidak dikirim: {blocked}"
    reply_id = XClient(db).post(tag_reply(lead["draft"], "x", lead["kind"]), reply_to=lead["source_id"])
    db.incr_daily("x_reply", _today())
    db.update_lead(lead_id, status="replied", reply_id=reply_id)
    return f"Balasan terkirim ke @{lead['author']}"


def draft_issues(platform: str, text: str | None) -> list[str]:
    """Pelanggaran guardrails di draft. Draft bermasalah harus diedit dulu sebelum bisa dikirim."""
    if not (text or "").strip():
        return ["draft kosong"]
    issues = guardrails.check_text(text)
    if platform == "x":
        issues += guardrails.check_x_posts([text])
    elif platform == "youtube":
        issues += guardrails.check_no_links(text)
    return issues


# ------------------------------------------------------------ antrean balasan YouTube

def _gap_left(db: DB) -> timedelta:
    """Sisa jeda sebelum balasan YouTube berikutnya boleh dikirim."""
    last = db.last_youtube_outreach()
    if not last:
        return timedelta(0)
    due = datetime.fromisoformat(last) + timedelta(minutes=YOUTUBE_GAP_MINUTES)
    return max(due - datetime.now(timezone.utc), timedelta(0))


def approve(db: DB, lead_id: int) -> str:
    """Kirim lead yang disetujui manusia. Balasan di video orang lain antre bila jedanya belum lewat."""
    lead = db.lead(lead_id)
    if lead is None or lead["platform"] != "youtube" or lead["kind"] == "comment" or lead["status"] == "replied":
        return send_reply(db, lead_id)
    if lead["status"] == "queued":
        return "sudah ada di antrean"
    waiting, left = len(db.queued_leads()), _gap_left(db)
    if not waiting and not left:
        return send_reply(db, lead_id)
    db.update_lead(lead_id, status="queued")
    minutes = -(-left.total_seconds() // 60) + waiting * YOUTUBE_GAP_MINUTES
    return f"Masuk antrean, terkirim sekitar {max(1, int(minutes))} menit lagi"


def send_queued(db: DB) -> None:
    """Kirim satu balasan YouTube dari antrean bila jedanya sudah lewat (job tiap menit)."""
    queue = db.queued_leads()
    if not queue or not db.load_token("youtube") or _gap_left(db):
        return
    lead = queue[0]
    try:
        msg = send_reply(db, lead["id"])
    except NotLoggedIn:
        raise  # tetap di antrean sampai login lagi
    except Exception as e:
        log.warning("kirim antrean lead %s gagal: %s", lead["id"], e)
        msg = f"Gagal dikirim: {str(e)[:200]}"
    if db.lead(lead["id"])["status"] == "queued":  # tidak terkirim: kembalikan supaya bisa dicek manusia
        db.update_lead(lead["id"], status="pending")
        telegram.send(f"⚠️ Balasan YouTube ke {lead['author']} dikembalikan ke menu Lead.\n{lead['url']}\n{msg}")


def handle_callback(db: DB):
    def _h(action: str, lead_id: int) -> str:
        if action == "ok":
            lead = db.lead(lead_id)
            if lead and lead["status"] != "replied" and (issues := draft_issues(lead["platform"], lead["draft"])):
                return "Tidak dikirim, edit dulu di dashboard: " + "; ".join(issues)
            return approve(db, lead_id)
        if action == "done":  # dibalas manual (mis. Instagram)
            db.update_lead(lead_id, status="replied")
            return "Ditandai sudah dibalas"

        db.update_lead(lead_id, status="rejected")
        return "Dilewati"
    return _h


def _process(db: DB, x: XClient, tweet: dict, kind: str, *, min_score: int) -> None:
    author = tweet["username"]
    if author.lower() == x.username.lower():
        return
    url = XClient.url(author, tweet["id"])
    lead_id = db.add_lead("x", tweet["id"], kind, url, author, tweet["text"])
    if lead_id is None:
        return  # sudah pernah diproses

    sc = score_post(tweet["text"])
    if kind == "search" and (not sc.relevant or sc.score < min_score):
        db.update_lead(lead_id, status="skipped", score=sc.score, reason=sc.reason)
        return

    reply = draft_reply(author, tweet["text"], kind)
    issues = guardrails.check_text(reply.text) + guardrails.check_x_posts([reply.text])
    db.update_lead(lead_id, status="pending", score=sc.score, reason=sc.reason, draft=reply.text)

    s = get_settings()
    auto_ok = kind == "mention" and s.x_mention_autoreply and not issues and sc.score >= 3
    if auto_ok and not _can_reply(db, author):
        msg = send_reply(db, lead_id)
        telegram.send(f"🤖 Balas mention otomatis\n{url}\n\n«{tweet['text'][:300]}»\n\n↪ {reply.text}\n\n{msg}")
        return

    note = ("\n⚠️ " + "; ".join(issues)) if issues else ""
    telegram.send(
        f"🎯 Lead {kind} · skor {sc.score}/10\n{url}\n{sc.reason}\n\n«{tweet['text'][:500]}»\n\n"
        f"Draft balasan:\n{reply.text}{note}",
        buttons=[("✅ Kirim", f"lead:ok:{lead_id}"), ("⏭ Lewati", f"lead:no:{lead_id}")],
    )


def scan_mentions(db: DB) -> None:
    if not db.load_token("x"):
        return  # X belum login: job tidak dijalankan
    x = XClient(db)
    since = db.get("x_mentions_since")
    tweets = x.mentions(since)
    for t in sorted(tweets, key=lambda t: int(t["id"])):
        _process(db, x, t, "mention", min_score=0)
        db.set("x_mentions_since", t["id"])


def scan_search(db: DB, min_score: int = 7) -> None:
    if not get_settings().x_lead_search_enabled or not db.load_token("x"):
        return
    x = XClient(db)
    for i, q in enumerate(SEARCH_QUERIES):
        key = f"x_search_since:{i}"
        tweets = x.search_recent(q, db.get(key))
        for t in sorted(tweets, key=lambda t: int(t["id"])):
            _process(db, x, t, "search", min_score=min_score)
            db.set(key, t["id"])
