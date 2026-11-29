"""Render skrip TikTok menjadi video vertikal 1080x1920.

Tiap adegan: kartu teks (Pillow) + suara (edge-tts), lalu digabung dengan ffmpeg.
Butuh `ffmpeg` dan `ffprobe` terpasang di server.
"""
from __future__ import annotations

import asyncio
import logging
import subprocess
import textwrap
from pathlib import Path

import edge_tts
from PIL import Image, ImageDraw, ImageFont

from ..config import get_settings

log = logging.getLogger(__name__)

W, H = 1080, 1920
BG = (14, 52, 46)        # hijau tua
ACCENT = (247, 197, 72)  # kuning
FG = (255, 255, 255)
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default(size)


def render_card(text: str, out: Path, *, index: int, total: int, brand: str) -> None:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    big = _font(FONT_BOLD, 96)
    small = _font(FONT_REG, 40)

    lines = textwrap.wrap(text, width=16) or [""]
    line_h = 120
    y = (H - line_h * len(lines)) // 2
    for line in lines:
        w = d.textlength(line, font=big)
        d.text(((W - w) / 2, y), line, font=big, fill=FG)
        y += line_h

    # progress bar & brand
    bar_w = int(W * (index + 1) / total)
    d.rectangle([0, 0, bar_w, 14], fill=ACCENT)
    bw = d.textlength(brand, font=small)
    d.text(((W - bw) / 2, H - 200), brand, font=small, fill=ACCENT)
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
    listing.write_text("".join(f"file '{p.resolve()}'\n" for p in segments))
    _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy",
          "-movflags", "+faststart", str(out_path)])
    log.info("video siap %s (%.1f detik)", out_path, _duration(out_path))
    return out_path
