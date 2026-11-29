"""Render skrip TikTok menjadi video vertikal 1080x1920.

Tiap adegan: kartu teks (Pillow) + suara (edge-tts), lalu digabung dengan ffmpeg.
Butuh `ffmpeg` dan `ffprobe` terpasang di server.
"""
from __future__ import annotations

import asyncio
import logging
import subprocess
from pathlib import Path

import edge_tts
from PIL import Image, ImageDraw, ImageFont

from ..brand import get_brand, hex_rgb
from ..config import get_settings

log = logging.getLogger(__name__)

W, H = 1080, 1920
MARGIN = 96
# Zona aman TikTok: hindari ~250 px atas dan ~420 px bawah (tombol & caption).
SAFE_TOP, SAFE_BOTTOM = 250, H - 420


def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default(size)


def _gradient(top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    """Gradien vertikal, sama arah dengan ikon ungu resmi (gelap di atas)."""
    col = Image.new("RGB", (1, H))
    for y in range(H):
        t = y / (H - 1)
        col.putpixel((0, y), tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)))
    return col.resize((W, H))


def _wrap(d: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    lines: list[str] = []
    for word in text.split():
        if lines and d.textlength(lines[-1] + " " + word, font=font) <= max_w:
            lines[-1] += " " + word
        else:
            lines.append(word)
    return lines or [""]


def render_card(text: str, out: Path, *, index: int, total: int, brand: str) -> None:
    b = get_brand()
    primary, accent = hex_rgb(b.primary), hex_rgb(b.accent)
    img = _gradient(hex_rgb(b.primary_deep), primary)
    d = ImageDraw.Draw(img)

    # Logo resmi di atas, tengah.
    logo_bottom = SAFE_TOP
    if b.logo_png:
        logo = Image.open(b.logo_png).convert("RGBA")
        logo.thumbnail((150, 150))
        img.paste(logo, ((W - logo.width) // 2, SAFE_TOP - 90), logo)
        logo_bottom = SAFE_TOP - 90 + logo.height

    # Judul adegan: Poppins Bold putih, ukuran turun bila teks panjang.
    size = 104
    while True:
        big = _font(b.font("bold"), size)
        lines = _wrap(d, text, big, W - 2 * MARGIN)
        if len(lines) <= 5 or size <= 64:
            break
        size -= 8
    line_h = int(size * 1.28)
    block_h = line_h * len(lines)
    y = logo_bottom + ((SAFE_BOTTOM - logo_bottom) - block_h) // 2
    for line in lines:
        w = d.textlength(line, font=big)
        d.text(((W - w) / 2, y), line, font=big, fill=(255, 255, 255))
        y += line_h

    # Garis emas di bawah judul, mengikuti garis emas di logo.
    d.rounded_rectangle([(W - 160) // 2, y + 28, (W + 160) // 2, y + 44], radius=8, fill=accent)

    # Progres adegan (emas) di paling atas.
    d.rectangle([0, 0, W, 12], fill=hex_rgb(b.primary_deep))
    d.rectangle([0, 0, int(W * (index + 1) / total), 12], fill=accent)

    # Alamat situs, Poppins SemiBold emas, di atas zona caption.
    small = _font(b.font("semibold"), 44)
    bw = d.textlength(brand, font=small)
    d.text(((W - bw) / 2, SAFE_BOTTOM + 40), brand, font=small, fill=accent)
    img.save(out)


async def _tts(text: str, voice: str, out: Path) -> None:
    await edge_tts.Communicate(text, voice).save(str(out))


def _duration(path: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(r.stdout.strip())


def _run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg gagal: {r.stderr[-800:]}")


def render_video(script: dict, out_path: Path) -> Path:
    """`script` = payload TikTokScript (hook, scenes[{narration,on_screen_text}], ...)."""
    s = get_settings()
    work = out_path.parent / (out_path.stem + "_work")
    work.mkdir(parents=True, exist_ok=True)

    scenes = [{"narration": script["hook"], "on_screen_text": script["hook"]}, *script["scenes"]]
    brand = s.site_url.replace("https://", "").replace("http://", "")
    segments: list[Path] = []
    for i, sc in enumerate(scenes):
        card, audio, seg = work / f"{i:02d}.png", work / f"{i:02d}.mp3", work / f"{i:02d}.mp4"
        render_card(sc["on_screen_text"], card, index=i, total=len(scenes), brand=brand)
        asyncio.run(_tts(sc["narration"], s.tts_voice, audio))
        dur = _duration(audio) + 0.35
        _run([
            "ffmpeg", "-y", "-loop", "1", "-i", str(card), "-i", str(audio),
            "-t", f"{dur:.2f}", "-r", "30", "-c:v", "libx264", "-tune", "stillimage",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
            "-af", "apad", str(seg),
        ])
        segments.append(seg)

    listing = work / "list.txt"
    # as_posix(): ffmpeg concat membaca "\" sebagai escape, jadi path Windows pakai "/".
    listing.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in segments), encoding="utf-8")
    _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy",
          "-movflags", "+faststart", str(out_path)])
    log.info("video siap %s (%.1f detik)", out_path, _duration(out_path))
    return out_path
