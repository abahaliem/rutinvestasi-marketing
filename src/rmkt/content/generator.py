"""Satu topik per hari -> artikel SEO, thread X, dan skrip video TikTok."""
from __future__ import annotations

import logging
from datetime import date

from pydantic import BaseModel, Field

from .. import guardrails, llm
from ..config import get_settings
from ..db import DB
from . import news, topics

log = logging.getLogger(__name__)


class Article(BaseModel):
    title: str = Field(description="Judul artikel, maks 65 karakter, memuat kata kunci utama")
    slug: str = Field(description="slug-huruf-kecil-pakai-strip")
    meta_description: str = Field(description="Meta description 140-160 karakter")
    keywords: list[str] = Field(description="3-6 kata kunci SEO bahasa Indonesia")
    markdown: str = Field(description="Isi artikel Markdown 900-1300 kata, pakai H2/H3, tanpa H1")


class Scene(BaseModel):
    narration: str = Field(description="Kalimat yang diucapkan pengisi suara, 1-2 kalimat pendek")
    on_screen_text: str = Field(description="Teks besar di layar, maks 8 kata")


class TikTokScript(BaseModel):
    hook: str = Field(description="Kalimat pembuka 2 detik pertama yang bikin berhenti scroll")
    scenes: list[Scene] = Field(description="5-8 adegan, total durasi bicara 35-55 detik")
    caption: str = Field(description="Caption TikTok maks 150 karakter")
    hashtags: list[str] = Field(description="4-6 hashtag tanpa tanda #")


class ContentPack(BaseModel):
    article: Article
    x_thread: list[str] = Field(description="Thread X 5-8 post, tiap post maks 260 karakter")
    tiktok: TikTokScript


SYSTEM = f"""Kamu adalah penulis konten edukasi keuangan untuk Rutinvestasi, aplikasi pencatat
investasi (saham, reksa dana, obligasi, emas, deposito) yang membantu orang melihat nilai aset
totalnya di satu tempat. Situs: {{site}}.

Tujuan tahap ini: menumbuhkan pengikut organik lewat edukasi yang benar-benar berguna. Bukan iklan.

Gaya bahasa:
- Bahasa Indonesia santai dan jelas, menyapa pembaca dengan "kamu". Kalimat pendek.
- Jelaskan istilah teknis dengan contoh sehari-hari. Tidak menggurui.
- Seperti teman yang paham keuangan, bukan sales.

Aturan wajib (konten yang melanggar akan ditolak sistem):
- Rupiah selalu ditulis penuh dengan format "Rp. 1.234.567". Jangan pernah menulis rb, ribu, jt, juta,
  M, miliar, atau k untuk nominal. Contoh benar: "Rp. 10.000.000", bukan "10 juta".
- Pakai istilah "nilai aset", jangan "net worth".
- Ini edukasi, bukan nasihat investasi. Jangan menyebut kode saham atau produk tertentu sebagai
  sesuatu yang perlu dibeli/dijual. Jangan menjanjikan keuntungan. Jangan memakai kata "pasti untung",
  "dijamin", "auto cuan", "tanpa risiko", "target harga".
- Angka dan fakta pasar hanya dari berita yang diberikan, dan sebutkan sumbernya. Jika tidak yakin,
  jangan tulis angkanya.
- Sebut Rutinvestasi paling banyak satu kali per format, secara wajar (misalnya sebagai cara mencatat),
  di bagian akhir.

Format:
- Artikel: diakhiri paragraf disclaimer persis seperti ini: "{guardrails.DISCLAIMER}"
- Thread X: post pertama adalah hook yang kuat. Post terakhir mengajak follow untuk edukasi harian
  dan boleh menyertakan {{site}}. Tanpa hashtag berlebihan (maks 1 per post).
- TikTok: hook kuat, satu ide per adegan, ditutup ajakan follow.
"""


def _system() -> str:
    return SYSTEM.replace("{site}", get_settings().site_url)


def build_prompt(pillar: str, topic: str, headlines: str) -> str:
    return (
        f"Pilar konten: {pillar}\nTopik hari ini: {topic}\n\n"
        f"Berita pasar terbaru (opsional, kaitkan hanya bila relevan dengan topik):\n{headlines}\n\n"
        "Buat satu paket konten (artikel, thread X, skrip TikTok) untuk topik ini."
    )


def check_channel(channel: str, payload: dict) -> list[str]:
    """Periksa satu kanal (dipakai juga saat konten diedit dari dashboard)."""
    if channel == "article":
        issues = guardrails.check_text(
            f"{payload['title']}\n{payload['meta_description']}\n{payload['markdown']}")
        if guardrails.DISCLAIMER not in payload["markdown"]:
            issues.append("disclaimer tidak ada di artikel")
        return issues
    if channel == "x_thread":
        posts = payload["posts"]
        issues = guardrails.check_text("\n".join(posts)) + guardrails.check_x_posts(posts)
        if not 3 <= len(posts) <= 12:
            issues.append(f"jumlah post thread tidak wajar: {len(posts)}")
        return issues
    if channel == "tiktok":
        scenes = payload["scenes"]
        text = "\n".join([payload["hook"], payload["caption"],
                          *[sc["narration"] + "\n" + sc["on_screen_text"] for sc in scenes]])
        issues = guardrails.check_text(text)
        if not scenes:
            issues.append("skrip tanpa adegan")
        return issues
    raise ValueError(channel)


def pack_payloads(pack: ContentPack) -> dict[str, dict]:
    return {
        "article": pack.article.model_dump(),
        "x_thread": {"posts": pack.x_thread},
        "tiktok": pack.tiktok.model_dump(),
    }


def check_pack(pack: ContentPack) -> dict[str, list[str]]:
    return {ch: check_channel(ch, p) for ch, p in pack_payloads(pack).items()}


def generate_daily(db: DB, day: date, *, max_attempts: int = 2) -> list[int]:
    """Buat paket konten hari `day` dan simpan per kanal. Mengembalikan id baris content."""
    pillar, topic = topics.pick_topic(day, db.used_topics())
    headlines = news.as_prompt(news.fetch_news())
    prompt = build_prompt(pillar, topic, headlines)

    pack: ContentPack | None = None
    issues: dict[str, list[str]] = {}
    for attempt in range(1, max_attempts + 1):
        pack = llm.generate(_system(), prompt, ContentPack, effort="high", max_tokens=32000)
        issues = check_pack(pack)
        if not any(issues.values()):
            break
        log.warning("percobaan %s gagal pemeriksaan: %s", attempt, issues)
        prompt = build_prompt(pillar, topic, headlines) + (
            "\n\nVersi sebelumnya ditolak pemeriksa otomatis karena:\n"
            + "\n".join(f"- [{k}] {i}" for k, v in issues.items() for i in v)
            + "\nPerbaiki semua poin itu."
        )
    assert pack is not None

    s = get_settings()
    ids = []
    payloads = pack_payloads(pack)
    for channel, payload in payloads.items():
        ch_issues = issues.get(channel, [])
        if ch_issues:
            status = "blocked"
        else:
            status = "approved" if s.content_auto_publish else "draft"
        ids.append(db.upsert_content(day.isoformat(), channel, topic, payload, status, ch_issues))
    db.mark_topic(topic)
    return ids
