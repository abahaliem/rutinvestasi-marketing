"""Gambar harian untuk artikel, X, Threads, dan Facebook: foto stok relevan + kartu brand.

- Foto diambil dari Pixabay (gratis, boleh dipakai komersial) memakai kata kunci dari AI, lalu
  diunduh dan disimpan sendiri (Pixabay melarang hotlink). Tanpa PIXABAY_API_KEY, latar memakai
  gradien ungu resmi.
- Di atas foto: judul (keresahan/hook), sorotan opsional (mis. angka), logo, dan alamat situs.
- Ukuran 1200x675 (16:9): pas untuk X, Threads, Facebook, dan gambar sampul artikel.
- Instagram memakai versi tegak 1080x1350 (4:5): gambar melebar terpotong judulnya di grid profil.
"""
from __future__ import annotations

import io
import json
import logging
import secrets
from pathlib import Path

import httpx
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from ..brand import get_brand, hex_rgb
from ..config import get_settings
from ..db import DB
from ..video.render import _font, _wrap

log = logging.getLogger(__name__)

LANDSCAPE = (1200, 675)
PORTRAIT = (1080, 1350)
PORTRAIT_PAD = 96  # grid profil Instagram (3:4) memotong sekitar 34 px tiap sisi
PORTRAIT_PREFIX = "ig-"
PIXABAY_SEARCH = "https://pixabay.com/api/"


def image_path(day: str, portrait: bool = False) -> Path:
    return get_settings().output_dir / "images" / f"{PORTRAIT_PREFIX if portrait else ''}{day}.jpg"


# ------------------------------------------------------------ metadata per hari

def save_brief(db: DB, day: str, brief: dict) -> dict:
    meta = dict(brief)
    old = load_brief(db, day) or {}
    meta["public_name"] = old.get("public_name") or f"{day}-{secrets.token_hex(8)}.jpg"
    db.set(f"image:{day}", json.dumps(meta, ensure_ascii=False))
    db.set(f"media:{meta['public_name']}", day)
    return meta


def load_brief(db: DB, day: str) -> dict | None:
    raw = db.get(f"image:{day}")
    return json.loads(raw) if raw else None


def public_url(db: DB, day: str, portrait: bool = False) -> str | None:
    """URL publik gambar (dibutuhkan Threads dan Instagram). Hanya bila dashboard bisa diakses lewat https."""
    meta = load_brief(db, day)
    base = get_settings().dashboard_public_url.rstrip("/")
    if not meta or not base.startswith("https://"):
        return None
    return f"{base}/media/{PORTRAIT_PREFIX if portrait else ''}{meta['public_name']}"


def public_file(db: DB, name: str) -> Path | None:
    """File untuk nama publik di /media. None bila nama tidak terdaftar atau file belum ada."""
    portrait = name.startswith(PORTRAIT_PREFIX)
    day = db.get(f"media:{name.removeprefix(PORTRAIT_PREFIX)}")
    path = image_path(day, portrait) if day else None
    return path if path and path.exists() else None


# ------------------------------------------------------------ foto stok

def fetch_photo(query: str) -> tuple[Image.Image, str] | None:
    """Foto horizontal pertama yang cocok dari Pixabay -> (gambar, kredit).

    API key Pixabay dikirim lewat query string; log httpx dimatikan di cli.py dan pesan error di sini
    hanya mencatat jenis error, jadi key tidak masuk log."""
    key = get_settings().pixabay_api_key
    query = query.strip()[:100]  # batas Pixabay: 100 karakter
    if not key or not query:
        return None
    try:
        r = httpx.get(PIXABAY_SEARCH, params={
            "key": key, "q": query, "image_type": "photo", "orientation": "horizontal",
            "safesearch": "true", "min_width": LANDSCAPE[0], "per_page": 5,
        }, timeout=30)
        r.raise_for_status()
        hits = r.json().get("hits", [])
        if not hits:
            log.info("Pixabay: tidak ada foto untuk '%s'", query)
            return None
        p = hits[0]
        img = httpx.get(p["largeImageURL"], timeout=60, follow_redirects=True)
        img.raise_for_status()
        return Image.open(io.BytesIO(img.content)).convert("RGB"), f"Foto: {p.get('user') or 'Pixabay'} / Pixabay"
    except Exception as e:  # gambar tetap dibuat dengan latar brand
        log.warning("Pixabay gagal (%s); pakai latar brand", type(e).__name__)
        return None


# ------------------------------------------------------------ render

def _brand_background(w: int, h: int) -> Image.Image:
    b = get_brand()
    top, bottom = hex_rgb(b.primary_deep), hex_rgb(b.primary)
    grad = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(grad)
    for x in range(w):
        t = x / (w - 1)
        d.line([(x, 0), (x, h)], fill=tuple(int(a + (c - a) * t) for a, c in zip(top, bottom)))
    # lingkaran samar sebagai aksen
    over = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(over)
    od.ellipse([w - 420, -160, w + 220, 480], fill=(255, 255, 255, 18))
    od.ellipse([w - 300, h - 260, w + 80, h + 120], fill=(*hex_rgb(b.accent), 28))
    return Image.alpha_composite(grad.convert("RGBA"), over).convert("RGB")


def _shade(w: int, h: int, color: tuple, portrait: bool) -> Image.Image:
    """Lapisan ungu gelap supaya teks putih selalu terbaca: dari kiri, atau dari atas dan bawah bila tegak."""
    shade = Image.new("RGBA", (w, h))
    d = ImageDraw.Draw(shade)
    if portrait:
        for y in range(h):
            t = y / h
            alpha = 235 - 175 * min(1.0, max(0.0, (t - 0.3) / 0.35)) + 150 * max(0.0, (t - 0.8) / 0.2)
            d.line([(0, y), (w, y)], fill=(*color, int(alpha)))
    else:
        for x in range(w):
            d.line([(x, 0), (x, h)], fill=(*color, int(240 - 170 * min(1.0, x / (w * 0.85)))))
    return shade


def render_image(brief: dict, out: Path, portrait: bool = False) -> dict:
    """Render gambar dari brief {photo_query, headline, highlight, alt_text}. Mengembalikan brief + kredit."""
    w, h = PORTRAIT if portrait else LANDSCAPE
    pad = PORTRAIT_PAD if portrait else 72
    b = get_brand()
    deep, accent = hex_rgb(b.primary_deep), hex_rgb(b.accent)
    photo = fetch_photo(brief.get("photo_query", ""))
    if photo:
        base = ImageOps.fit(photo[0], (w, h), method=Image.LANCZOS).filter(ImageFilter.GaussianBlur(1.2))
        img = Image.alpha_composite(base.convert("RGBA"), _shade(w, h, deep, portrait)).convert("RGB")
        credit = photo[1]
    else:
        img = _brand_background(w, h)
        credit = ""
    d = ImageDraw.Draw(img)
    max_w = w - 2 * pad if portrait else int(w * 0.68)

    # Sorotan (emas, kapital) di atas judul.
    y = pad + 8
    highlight = (brief.get("highlight") or "").strip()
    pill = 38 if portrait else 30
    if highlight:
        f = _font(b.font("semibold"), pill)
        d.rounded_rectangle([pad, y, pad + d.textlength(highlight, font=f) + 36, y + pill + 22],
                            radius=pill // 2 + 11, fill=accent)
        d.text((pad + 18, y + 8), highlight, font=f, fill=deep)
        y += pill + 54

    # Judul: Poppins Bold putih, mengecil bila panjang (maks 4 baris, 6 bila tegak).
    size, smallest, max_lines = (92, 52, 6) if portrait else (64, 40, 4)
    while True:
        big = _font(b.font("bold"), size)
        lines = _wrap(d, brief["headline"].strip(), big, max_w)
        fits = len(lines) <= max_lines and all(d.textlength(t, font=big) <= max_w for t in lines)
        if fits or size <= smallest:
            break
        size -= 4
    for line in lines:
        d.text((pad, y), line, font=big, fill=(255, 255, 255))
        y += int(size * 1.22)
    d.rounded_rectangle([pad, y + 18, pad + 120, y + 30], radius=6, fill=accent)

    # Logo + situs di kiri bawah.
    site = get_settings().site_url.removeprefix("https://").removeprefix("http://").rstrip("/")
    small = _font(b.font("semibold"), 28)
    x = pad
    if b.logo_png:
        logo = Image.open(b.logo_png).convert("RGBA")
        logo.thumbnail((64, 64))
        img.paste(logo, (pad, h - pad - logo.height + 8), logo)
        x += logo.width + 18
    d.text((x, h - pad - 30), site, font=small, fill=(255, 255, 255))
    if credit:
        tiny = _font(b.font("regular"), 18)
        d.text((w - pad - d.textlength(credit, font=tiny), h - 40), credit, font=tiny, fill=(235, 235, 245))

    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, "JPEG", quality=88, optimize=True)
    return {**brief, "credit": credit}


def ensure_portrait(db: DB, day: str) -> Path | None:
    """Versi tegak untuk Instagram. None bila tidak ada brief atau gagal dibuat (pakai versi melebar)."""
    path = image_path(day, portrait=True)
    if path.exists():
        return path
    meta = load_brief(db, day)
    if not meta:
        return None
    try:
        render_image(meta, path, portrait=True)
    except Exception:
        log.exception("gambar tegak %s gagal dibuat; Instagram memakai versi melebar", day)
        return None
    return path


def ensure_image(db: DB, day: str) -> Path | None:
    """Gambar hari `day`; dirender ulang dari brief bila file belum ada. None bila tidak ada brief."""
    path = image_path(day)
    if path.exists():
        return path
    meta = load_brief(db, day)
    if not meta:
        return None
    save_brief(db, day, render_image(meta, path))
    return path
