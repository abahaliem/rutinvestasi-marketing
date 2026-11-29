"""Identitas visual Rutinvestasi untuk semua materi pemasaran.

Sumber kebenaran: `GET {SITE_URL}/api/v1/config` -> `brand` (warna dan URL logo resmi),
sama dengan yang dipakai aplikasi web dan mobile. Font brand: Poppins (OFL), diunduh
dari Google Fonts. Aset disimpan di DATA_DIR/brand dan hanya diunduh sekali.

Jangan menulis kode warna di modul lain; ambil dari `get_brand()`.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import httpx

from .config import get_settings

log = logging.getLogger(__name__)

# Nilai cadangan bila /config tidak bisa diakses. Sama dengan brand resmi.
DEFAULT_PRIMARY = "#6D3BD6"   # ungu brand
DEFAULT_ACCENT = "#F4B63F"    # emas brand (garis di logo)
PRIMARY_DEEP = "#2A1270"      # ujung gelap gradien ungu di ikon resmi (icon-purple)
NAVY = "#1F2E45"              # navy design system, untuk teks di atas emas
WHITE = "#FFFFFF"

FONT_WEIGHTS = {"regular": 400, "medium": 500, "semibold": 600, "bold": 700}
GOOGLE_FONTS_CSS = "https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700"
FALLBACK_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


@dataclass(frozen=True)
class Brand:
    name: str
    primary: str
    accent: str
    primary_deep: str
    navy: str
    logo_png: Path | None       # logo resmi: kotak putih bersudut, huruf R ungu, garis emas
    fonts: dict[str, Path]      # regular/medium/semibold/bold -> file .ttf

    def font(self, weight: str) -> str:
        p = self.fonts.get(weight)
        return str(p) if p and p.exists() else FALLBACK_FONT


def _brand_dir() -> Path:
    d = get_settings().data_dir / "brand"
    (d / "fonts").mkdir(parents=True, exist_ok=True)
    return d


def _download(url: str, dest: Path, **kw) -> Path | None:
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    try:
        r = httpx.get(url, timeout=30, follow_redirects=True, **kw)
        r.raise_for_status()
        dest.write_bytes(r.content)
        return dest
    except Exception as e:
        log.warning("gagal mengunduh aset brand %s: %s", url, e)
        return None


def _fetch_config(d: Path) -> dict:
    cache = d / "config.json"
    try:
        r = httpx.get(get_settings().site_url.rstrip("/") + "/api/v1/config",
                      headers={"Accept": "application/json"}, timeout=20)
        r.raise_for_status()
        brand = r.json().get("brand", {})
        cache.write_text(json.dumps(brand, indent=1))
        return brand
    except Exception as e:
        log.warning("GET /config gagal (%s); pakai cache/nilai bawaan", e)
        return json.loads(cache.read_text()) if cache.exists() else {}


def _fetch_fonts(d: Path) -> dict[str, Path]:
    out: dict[str, Path] = {}
    want = {w: d / "fonts" / f"Poppins-{w}.ttf" for w in FONT_WEIGHTS}
    if all(p.exists() for p in want.values()):
        return want
    try:
        # User-Agent lama -> Google Fonts mengirim URL .ttf (bukan woff2)
        css = httpx.get(GOOGLE_FONTS_CSS, headers={"User-Agent": "Mozilla/4.0"}, timeout=20).text
    except Exception as e:
        log.warning("Google Fonts tidak bisa diakses: %s", e)
        return {w: p for w, p in want.items() if p.exists()}
    urls = dict(re.findall(r"font-weight:\s*(\d+);\s*src:\s*url\(([^)]+\.ttf)\)", css))
    for w, num in FONT_WEIGHTS.items():
        if str(num) in urls and _download(urls[str(num)], want[w]):
            out[w] = want[w]
    return out


@lru_cache
def get_brand() -> Brand:
    d = _brand_dir()
    cfg = _fetch_config(d)
    colors = cfg.get("colors", {})
    logo = _download(cfg["logo_png"], d / "logo.png") if cfg.get("logo_png") else None
    if logo is None and (d / "logo.png").exists():
        logo = d / "logo.png"
    return Brand(
        name=cfg.get("name", "Rutinvestasi"),
        primary=colors.get("primary", DEFAULT_PRIMARY),
        accent=colors.get("accent", DEFAULT_ACCENT),
        primary_deep=PRIMARY_DEEP,
        navy=NAVY,
        logo_png=logo,
        fonts=_fetch_fonts(d),
    )
