"""Ambil judul berita pasar dari RSS untuk konteks konten harian."""
from __future__ import annotations

import logging
from itertools import chain, zip_longest
from dataclasses import dataclass

import feedparser
import httpx

log = logging.getLogger(__name__)

# Ganti/tambah sesuai kebutuhan. Hanya judul + ringkasan yang dipakai, lalu
# ditulis ulang sebagai penjelasan edukasi dengan menyebut sumber.
FEEDS = {  # alamat RSS -> nama media yang disebut di konten
    "https://www.cnbcindonesia.com/market/rss": "CNBC Indonesia",
    "https://www.antaranews.com/rss/ekonomi-finansial.xml": "ANTARA",
    "https://www.idxchannel.com/rss": "IDX Channel",  # Kontan menolak akses dari server (403)
}


@dataclass
class NewsItem:
    title: str
    summary: str
    link: str
    source: str


def fetch_news(limit: int = 12) -> list[NewsItem]:
    """Berita terbaru, bergiliran antar media supaya batas `limit` tidak dihabiskan media pertama."""
    per_feed: list[list[NewsItem]] = []
    for url, src in FEEDS.items():
        try:
            r = httpx.get(url, timeout=20, follow_redirects=True, headers={"User-Agent": "rmkt-news/0.1"})
            r.raise_for_status()
            feed = feedparser.parse(r.content)
        except Exception as e:  # satu feed gagal tidak boleh menghentikan semuanya
            log.warning("feed gagal %s: %s", url, e)
            continue
        per_feed.append([
            NewsItem(
                title=e.get("title", "").strip(),
                summary=(e.get("summary", "") or "")[:400].strip(),
                link=e.get("link", ""),
                source=src,
            )
            for e in feed.entries[:6]
        ])
    return [i for i in chain.from_iterable(zip_longest(*per_feed)) if i][:limit]


def as_prompt(items: list[NewsItem]) -> str:
    if not items:
        return "(tidak ada berita yang berhasil diambil hari ini)"
    return "\n".join(f"- [{i.source}] {i.title} — {i.link}" for i in items)
