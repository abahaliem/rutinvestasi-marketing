"""Link pelacak UTM ke situs Rutinvestasi, supaya kunjungan dan pendaftaran bisa ditelusuri ke
postingan dan platform asalnya (dibaca di analitik web, repo rutinvestasi-apps).

Hanya link ke domain situs sendiri yang ditandai. Link yang sudah punya utm_* dibiarkan.
"""
from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .config import get_settings

# utm_source per kanal. TikTok dan Instagram tidak ada di sini: link di caption tidak bisa diklik.
SOURCE = {"x_thread": "x", "threads": "threads", "threads_pagi": "threads", "threads_siang": "threads",
          "facebook": "facebook", "facebook_siang": "facebook", "facebook_pagi": "facebook", "youtube": "youtube"}
TRAILING = ".,;:!?)]}'\""


def _domain() -> str:
    host = urlsplit(get_settings().site_url).hostname or "rutinvestasi.com"
    return host.removeprefix("www.")


def _pattern() -> re.Pattern:
    d = re.escape(_domain())
    return re.compile(rf"(?<![\w@/.-])(?:https?://)?(?:www\.)?{d}(?:/[^\s<>]*)?", re.IGNORECASE)


def campaign(day: str) -> str:
    return f"harian-{day}"


def tag_url(url: str, source: str, campaign_name: str, content: str = "", medium: str = "social") -> str:
    full = url if url.lower().startswith(("http://", "https://")) else "https://" + url
    parts = urlsplit(full)
    query = parse_qsl(parts.query, keep_blank_values=True)
    if any(k.lower().startswith("utm_") for k, _ in query):
        return url
    utm = [("utm_source", source), ("utm_medium", medium), ("utm_campaign", campaign_name)]
    if content:
        utm.append(("utm_content", content))
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", urlencode(query + utm), parts.fragment))


def tag_text(text: str, source: str, campaign_name: str, content: str = "", medium: str = "social") -> str:
    """Tandai semua link ke situs di dalam teks. Tanda baca penutup kalimat tidak ikut ke URL."""
    if not get_settings().utm_enabled:
        return text

    def repl(m: re.Match) -> str:
        raw = m.group(0)
        tail = ""
        while raw and raw[-1] in TRAILING:
            raw, tail = raw[:-1], raw[-1] + tail
        return tag_url(raw, source, campaign_name, content, medium) + tail

    return _pattern().sub(repl, text)


def tag_posts(posts: list[str], channel: str, day: str, limit: int | None = None) -> list[str]:
    """Tandai link di setiap post. Post yang jadi melebihi `limit` dibiarkan tanpa UTM."""
    out = []
    for p in posts:
        tagged = tag_text(p, SOURCE[channel], campaign(day), channel)
        out.append(p if limit and len(tagged) > limit else tagged)
    return out


def tag_caption(text: str, channel: str, day: str) -> str:
    return tag_text(text, SOURCE[channel], campaign(day), channel)


# Balasan komentar/lead: link bisa diklik di platform ini (Instagram tidak; Bluesky butuh facet).
REPLY_LIMIT = {"x": None, "threads": 500, "facebook": 8000, "youtube": 10000}


def tag_reply(text: str, platform: str, kind: str) -> str:
    if platform not in REPLY_LIMIT:
        return text
    tagged = tag_text(text, platform, f"balasan-{kind}", medium="reply")
    limit = REPLY_LIMIT[platform]
    return text if limit and len(tagged) > limit else tagged
