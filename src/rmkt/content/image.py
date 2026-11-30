"""Gambar harian untuk artikel, X, Threads, dan Facebook: foto stok relevan + kartu brand.

- Foto diambil dari Pixabay (gratis, boleh dipakai komersial) memakai kata kunci dari AI, lalu
  diunduh dan disimpan sendiri (Pixabay melarang hotlink). Tanpa PIXABAY_API_KEY, latar memakai
  gradien ungu resmi.
- Di atas foto: judul (keresahan/hook), sorotan opsional (mis. angka), logo, dan alamat situs.
- Ukuran 1200x675 (16:9): pas untuk X, Threads, Facebook, dan gambar sampul artikel.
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

W, H = 1200, 675
PAD = 72
PIXABAY_SEARCH = "https://pixabay.com/api/"


def image_path(day: str) -> Path:
    return get_settings().output_dir / "images" / f"{day}.jpg"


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


def public_url(db: DB, day: str) -> str | None:
    """URL publik gambar (dibutuhkan Threads). Hanya bila dashboard bisa diakses lewat https."""
    meta = load_brief(db, day)
    base = get_settings().dashboard_public_url.rstrip("/")
    if not meta or not base.startswith("https://"):
        return None
    return f"{base}/media/{meta['public_name']}"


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
            "safesearch": "true", "min_width": W, "per_page": 5,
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

def _brand_background() -> Image.Image:
    b = get_brand()
    top, bottom = hex_rgb(b.primary_deep), hex_rgb(b.primary)
    grad = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(grad)
    for x in range(W):
        t = x / (W - 1)
        d.line([(x, 0), (x, H)], fill=tuple(int(a + (c - a) * t) for a, c in zip(top, bottom)))
    # lingkaran samar sebagai aksen
    over = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(over)
    od.ellipse([W - 420, -160, W + 220, 480], fill=(255, 255, 255, 18))
    od.ellipse([W - 300, H - 260, W + 80, H + 120], fill=(*hex_rgb(b.accent), 28))
    return Image.alpha_composite(grad.convert("RGBA"), over).convert("RGB")


def render_image(brief: dict, out: Path) -> dict:
    """Render gambar dari brief {photo_query, headline, highlight, alt_text}. Mengembalikan brief + kredit."""
    b = get_brand()
    deep, accent = hex_rgb(b.primary_deep), hex_rgb(b.accent)
    photo = fetch_photo(brief.get("photo_query", ""))
    if photo:
        base = ImageOps.fit(photo[0], (W, H), method=Image.LANCZOS).filter(ImageFilter.GaussianBlur(1.2))
        # Lapisan ungu gelap dari kiri supaya teks putih selalu terbaca.
        shade = Image.new("RGBA", (W, H))
        sd = ImageDraw.Draw(shade)
        for x in range(W):
            alpha = int(240 - 170 * min(1.0, x / (W * 0.85)))
            sd.line([(x, 0), (x, H)], fill=(*deep, alpha))
        img = Image.alpha_composite(base.convert("RGBA"), shade).convert("RGB")
        credit = photo[1]
    else:
        img = _brand_background()
        credit = ""
    d = ImageDraw.Draw(img)
    max_w = int(W * 0.68)

    # Sorotan (emas, kapital) di atas judul.
    y = PAD + 8
    highlight = (brief.get("highlight") or "").strip()
    if highlight:
        f = _font(b.font("semibold"), 30)
        d.rounded_rectangle([PAD, y, PAD + d.textlength(highlight, font=f) + 36, y + 52], radius=26, fill=accent)
        d.text((PAD + 18, y + 8), highlight, font=f, fill=deep)
        y += 84

    # Judul: Poppins Bold putih, mengecil bila panjang (maks 4 baris).
    size = 64
    while True:
        big = _font(b.font("bold"), size)
        lines = _wrap(d, brief["headline"].strip(), big, max_w)
        if len(lines) <= 4 or size <= 40:
            break
        size -= 4
    for line in lines:
        d.text((PAD, y), line, font=big, fill=(255, 255, 255))
        y += int(size * 1.22)
    d.rounded_rectangle([PAD, y + 18, PAD + 120, y + 30], radius=6, fill=accent)

    # Logo + situs di kiri bawah.
    site = get_settings().site_url.removeprefix("https://").removeprefix("http://").rstrip("/")
    small = _font(b.font("semibold"), 28)
    x = PAD
    if b.logo_png:
        logo = Image.open(b.logo_png).convert("RGBA")
        logo.thumbnail((64, 64))
        img.paste(logo, (PAD, H - PAD - logo.height + 8), logo)
        x += logo.width + 18
    d.text((x, H - PAD - 30), site, font=small, fill=(255, 255, 255))
    if credit:
        tiny = _font(b.font("regular"), 18)
        d.text((W - PAD - d.textlength(credit, font=tiny), H - 40), credit, font=tiny, fill=(235, 235, 245))

    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, "JPEG", quality=88, optimize=True)
    return {**brief, "credit": credit}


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
