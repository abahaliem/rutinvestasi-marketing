"""Topik artikel dari yang sedang ramai: Google Trends Indonesia (RSS resmi) + berita pasar.

Model AI murah (`llm_filter_model`) memilih satu kandidat yang punya sudut edukasi keuangan yang
jujur, lalu menulis judul topiknya. Fakta untuk artikel hanya dari berita kandidat itu. Bila tidak
ada yang cocok, AI gagal, atau feed tidak bisa diambil, generator kembali ke kalender topik.
"""
from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

import httpx
from pydantic import BaseModel, Field

from .. import llm
from ..config import ai_settings
from .news import NewsItem

log = logging.getLogger(__name__)

TREND_RSS = "https://trends.google.com/trending/rss?geo=ID"
_HT = "{https://trends.google.com/trending/rss}"
MAX_TRENDS = 15


@dataclass
class Trend:
    title: str
    traffic: int
    news: list[NewsItem] = field(default_factory=list)


def _traffic(text: str) -> int:
    """'200+' -> 200, '1.000+' -> 1000, '10K+' -> 10000, '2M+' -> 2000000."""
    m = re.match(r"\s*([\d.,]+)\s*([KkMm]?)", text or "")
    if not m:
        return 0
    n = int(re.sub(r"[.,]", "", m.group(1)) or 0)
    return n * {"k": 1_000, "m": 1_000_000}.get(m.group(2).lower(), 1)


def parse_trends(xml: str | bytes) -> list[Trend]:
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return []
    out = []
    for item in root.iter("item"):
        items = [
            NewsItem(title=(n.findtext(f"{_HT}news_item_title") or "").strip(), summary="",
                     link=(n.findtext(f"{_HT}news_item_url") or "").strip(),
                     source=(n.findtext(f"{_HT}news_item_source") or "").strip())
            for n in item.iter(f"{_HT}news_item")
        ]
        title = (item.findtext("title") or "").strip()
        if title:
            out.append(Trend(title, _traffic(item.findtext(f"{_HT}approx_traffic") or ""), items))
    return sorted(out, key=lambda t: t.traffic, reverse=True)


def fetch_trends() -> list[Trend]:
    try:
        r = httpx.get(TREND_RSS, timeout=20, follow_redirects=True, headers={"User-Agent": "rmkt-trends/0.1"})
        r.raise_for_status()
    except Exception as e:  # tren hanya bonus; artikel tetap dibuat dari kalender
        log.warning("Google Trends gagal: %s", e)
        return []
    return parse_trends(r.content)[:MAX_TRENDS]


class TopicChoice(BaseModel):
    candidate: int = Field(description="Nomor kandidat yang dipilih, atau 0 bila tidak ada yang cocok")
    topic: str = Field(description="Judul topik artikel edukasi, 1 kalimat; kosong bila candidate 0")


SELECT_SYSTEM = """Kamu editor konten edukasi keuangan Rutinvestasi (aplikasi pencatat investasi).
Dari daftar yang sedang ramai dicari orang Indonesia di Google dan berita pasar, pilih SATU kandidat
yang bisa dijadikan artikel edukasi keuangan pribadi atau investasi yang jujur dan berguna untuk
pemula. Utamakan kandidat dengan pencarian tertinggi yang memang berkaitan dengan uang, ekonomi,
harga, investasi, tokoh atau perusahaan keuangan.

Jangan memilih topik yang hanya bisa dikaitkan ke uang secara dipaksakan (olahraga, gosip,
politik, bencana, atau kriminal tanpa sisi keuangan yang jelas). Jangan memilih topik tentang
pejabat, partai, atau pemilu, walaupun menyangkut uang (mis. harta kekayaan pejabat). Jangan memilih topik yang
membutuhkan ajakan membeli/menjual efek tertentu, atau yang beritanya tentang dugaan pelanggaran
perusahaan, emiten, atau orang tertentu (mis. manipulasi harga saham suatu emiten). Jangan memilih topik yang
sudah dipakai, termasuk peristiwa yang sama dengan judul berbeda.

Tulis `topic` sebagai sudut edukasi, bukan judul berita. Contoh: "Pelajaran investasi jangka
panjang dari Warren Buffett", bukan "Warren Buffett meninggal". Bila tidak ada yang cocok,
jawab candidate 0."""


# Pengaman bila model tetap memilih kasus emiten: kode saham + kata kasus. Singkatan umum bukan kode saham.
_TICKER = re.compile(r"\b(?!(?:IHSG|BUMN|BUMD|KSEI|KPEI|UMKM|APBN|CNBC|QRIS)\b)[A-Z]{4}\b")
_CASE = re.compile(r"\b(?:kasus|dugaan|diduga|manipulasi|korupsi|penipuan|penggelapan|tersangka|goreng\w*|fraud)\b",
                   re.IGNORECASE)


def is_company_case(text: str) -> bool:
    return bool(_TICKER.search(text) and _CASE.search(text))


def _candidates(trends: list[Trend], market: list[NewsItem]) -> list[tuple[str, list[NewsItem]]]:
    out = [(f"Pencarian Google ramai: \"{t.title}\" (±{t.traffic}+ pencarian)", t.news) for t in trends]
    out += [(f"Berita pasar: {n.title}", [n]) for n in market]
    return out


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def choose_topic(trends: list[Trend], market: list[NewsItem], used: set[str]) -> tuple[str, str, list[str]] | None:
    """(topik, fakta untuk prompt, URL berita) dari kandidat yang ramai, atau None bila tidak ada yang cocok."""
    cands = _candidates(trends, market)
    if not cands:
        return None
    lines = []
    for i, (label, items) in enumerate(cands, 1):
        lines.append(f"{i}. {label}")
        lines += [f"   - [{n.source}] {n.title}" for n in items[:3]]
    used_list = "; ".join(sorted(used)) or "(belum ada)"
    prompt = "Kandidat:\n" + "\n".join(lines) + f"\n\nTopik yang sudah dipakai: {used_list}"
    try:
        choice = llm.generate(SELECT_SYSTEM, prompt, TopicChoice, model=ai_settings()["llm_filter_model"],
                              effort="low", max_tokens=1024)
    except Exception:
        log.exception("pemilihan topik tren gagal; pakai kalender topik")
        return None
    topic = choice.topic.strip()
    if not 1 <= choice.candidate <= len(cands) or not topic:
        return None
    if _norm(topic) in {_norm(u) for u in used}:
        return None
    label, items = cands[choice.candidate - 1]
    if is_company_case(" ".join([topic, label, *(n.title for n in items[:5])])):
        log.info("topik tren dilewati, kasus emiten tertentu: %s", topic)
        return None
    items = [n for n in items[:5] if n.link.startswith("http")]
    if not items:
        return None  # tanpa berita yang bisa ditautkan, fakta tidak bisa dicek pembaca
    facts = [f"Topik ini dipilih karena sedang ramai. {label}.",
             "Berita terkait (fakta tentang peristiwanya HANYA dari sini, sebutkan nama sumbernya, "
             "jangan menambah detail yang tidak ada di sini):"]
    facts += [f"- [{n.source}] {n.title} — {n.link}" for n in items]
    facts.append("Tautkan minimal 1 berita di atas di artikel sebagai sumber, dengan URL persis dan anchor "
                 "nama medianya (mis. \"detikFinance\").")
    log.info("topik dari tren: %s (kandidat %s)", topic, choice.candidate)
    return topic, "\n".join(facts), [n.link for n in items]
