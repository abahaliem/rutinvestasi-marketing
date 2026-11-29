"""Ambil judul berita pasar dari RSS untuk konteks konten harian."""
from __future__ import annotations

import logging
from dataclasses import dataclass

import feedparser
import httpx

log = logging.getLogger(__name__)

# Ganti/tambah sesuai kebutuhan. Hanya judul + ringkasan yang dipakai, lalu
# ditulis ulang sebagai penjelasan edukasi dengan menyebut sumber.
FEEDS = [
    "https://www.cnbcindonesia.com/market/rss",
    "https://www.antaranews.com/rss/ekonomi-finansial.xml",
    "https://rss.kontan.co.id/news/investasi",
]


@dataclass
class NewsItem:
    title: str
    summary: str
    link: str
    source: str


def fetch_news(limit: int = 12) -> list[NewsItem]:
    items: list[NewsItem] = []
    for url in FEEDS:
        try:
            r = httpx.get(url, timeout=20, follow_redirects=True, headers={"User-Agent": "rmkt-news/0.1"})
            r.raise_for_status()
            feed = feedparser.parse(r.content)
        except Exception as e:  # satu feed gagal tidak boleh menghentikan semuanya
            log.warning("feed gagal %s: %s", url, e)
            continue
        src = feed.feed.get("title", url)
        for e in feed.entries[:6]:
            items.append(
                NewsItem(
                    title=e.get("title", "").strip(),
                    summary=(e.get("summary", "") or "")[:400].strip(),
                    link=e.get("link", ""),
                    source=src,
                )
            )
    return items[:limit]


def as_prompt(items: list[NewsItem]) -> str:
    if not items:
        return "(tidak ada berita yang berhasil diambil hari ini)"
    return "\n".join(f"- [{i.source}] {i.title} — {i.link}" for i in items)
