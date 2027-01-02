"""Render skrip TikTok menjadi video vertikal 1080x1920.

Tiap adegan: foto latar Pixabay yang bergerak pelan (atau gradien brand) + judul + teks yang mengikuti
suara (edge-tts), lalu digabung dengan ffmpeg. Hening di akhir tiap suara dipotong.
Butuh `ffmpeg` dan `ffprobe` terpasang di server.
"""
from __future__ import annotations

import asyncio
import logging
import re
import subprocess
import tempfile
from pathlib import Path

import edge_tts
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from ..brand import get_brand, hex_rgb
from ..config import get_settings
from . import photos

log = logging.getLogger(__name__)

W, H = 1080, 1920
MARGIN = 96
# Zona aman TikTok: hindari ~250 px atas dan ~420 px bawah (tombol & caption).
SAFE_TOP, SAFE_BOTTOM = 250, H - 420
CAPTION_Y = SAFE_BOTTOM - 190  # baris teks yang mengikuti suara
CAPTION_CHARS = 28
ZOOM = 1.12  # foto sedikit lebih besar dari layar supaya bisa digeser pelan
TTS_RATE = "+10%"
PAUSE = 0.3  # jeda antaradegan setelah kata terakhir

Words = list[tuple[float, float, str]]  # (mulai, selesai, kata) dalam detik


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
    """Pecah teks menjadi baris. "Rp." tidak pernah terpisah dari angkanya."""
    lines: list[str] = []
    for word in re.findall(r"Rp\.?\s+\d\S*|\S+", text):
        if lines and d.textlength(lines[-1] + " " + word, font=font) <= max_w:
            lines[-1] += " " + word
        else:
            lines.append(word)
    return lines or [""]


def caption_chunks(narration: str, words: Words) -> Words:
    """Potongan narasi pendek + waktunya. Tanda baca diambil dari narasi; layanan suara tidak mengirimkannya."""
    starts, pos = [], 0
    for begin, _, word in words:
        at = narration.find(word, pos)
        if at < 0:  # kata ditulis berbeda oleh layanan suara: ikut potongan sebelumnya
            continue
        starts.append((begin, at))
        pos = at + len(word)
    if not starts:
        return []
    starts[0] = (starts[0][0], 0)
    pieces = [(t, narration[at:(starts[i + 1][1] if i + 1 < len(starts) else None)].strip())
              for i, (t, at) in enumerate(starts)]
    chunks: list[list] = []
    for t, text in pieces:
        full = chunks and (len(chunks[-1][1]) + 1 + len(text) > CAPTION_CHARS or chunks[-1][1][-1] in ".,!?:;")
        if not chunks or full:
            chunks.append([t, text])
        else:
            chunks[-1][1] += " " + text
    end = words[-1][1] + PAUSE
    return [(0 if i == 0 else t, chunks[i + 1][0] if i + 1 < len(chunks) else end, text)
            for i, (t, text) in enumerate(chunks)]


def _background(theme: str, used: set[int]) -> tuple[Image.Image, str]:
    """Foto latar berlapis ungu gelap, atau gradien brand bila tidak ada foto."""
    b = get_brand()
    size = (int(W * ZOOM) // 2 * 2, int(H * ZOOM) // 2 * 2)
    photo = photos.fetch(theme, used)
    if not photo:
        return _gradient(hex_rgb(b.primary_deep), hex_rgb(b.primary)).resize(size), ""
    img = ImageOps.fit(photo[0], size, method=Image.LANCZOS).filter(ImageFilter.GaussianBlur(1.5))
    return Image.blend(img, Image.new("RGB", size, hex_rgb(b.primary_deep)), 0.64), photo[1]


def render_card(text: str, *, index: int, total: int, brand: str, credit: str = "") -> Image.Image:
    """Lapisan transparan satu adegan: logo, judul, progres, alamat situs, dan kredit foto."""
    b = get_brand()
    accent = hex_rgb(b.accent)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # Logo resmi di atas, tengah.
    logo_bottom = SAFE_TOP
    if b.logo_png:
        logo = Image.open(b.logo_png).convert("RGBA")
        logo.thumbnail((150, 150))
        img.paste(logo, ((W - logo.width) // 2, SAFE_TOP - 90), logo)
        logo_bottom = SAFE_TOP - 90 + logo.height

    # Judul adegan: Poppins Bold putih, ukuran turun bila teks panjang.
    size = 112
    while True:
        big = _font(b.font("bold"), size)
        lines = _wrap(d, text, big, W - 2 * MARGIN)
        fits = len(lines) <= 5 and all(d.textlength(t, font=big) <= W - 2 * MARGIN for t in lines)
        if fits or size <= 64:
            break
        size -= 8
    line_h = int(size * 1.28)
    y = logo_bottom + ((CAPTION_Y - logo_bottom) - line_h * len(lines)) // 2
    for line in lines:
        d.text(((W - d.textlength(line, font=big)) / 2, y), line, font=big, fill=(255, 255, 255))
        y += line_h

    # Garis emas di bawah judul, mengikuti garis emas di logo.
    d.rounded_rectangle([(W - 160) // 2, y + 28, (W + 160) // 2, y + 44], radius=8, fill=accent)

    # Progres adegan (emas) di paling atas.
    d.rectangle([0, 0, W, 12], fill=hex_rgb(b.primary_deep))
    d.rectangle([0, 0, int(W * (index + 1) / total), 12], fill=accent)

    # Alamat situs, Poppins SemiBold emas, di atas zona caption.
    small = _font(b.font("semibold"), 44)
    d.text(((W - d.textlength(brand, font=small)) / 2, SAFE_BOTTOM + 40), brand, font=small, fill=accent)
    if credit:
        tiny = _font(b.font("regular"), 24)
        d.text(((W - d.textlength(credit, font=tiny)) / 2, SAFE_BOTTOM + 110), credit, font=tiny, fill=(235, 235, 245))
    return img


def _with_caption(card: Image.Image, text: str) -> Image.Image:
    b = get_brand()
    img = card.copy()
    font = _font(b.font("semibold"), 54)
    w = ImageDraw.Draw(img).textlength(text, font=font)
    box = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(box)
    d.rounded_rectangle([(W - w) / 2 - 34, CAPTION_Y, (W + w) / 2 + 34, CAPTION_Y + 100], radius=24,
                        fill=(*hex_rgb(b.primary_deep), 225))
    d.text(((W - w) / 2, CAPTION_Y + 10), text, font=font, fill=(255, 255, 255))
    return Image.alpha_composite(img, box)


async def _tts(text: str, voice: str, out: Path) -> Words:
    """Simpan suara dan kembalikan waktu tiap kata."""
    words: Words = []
    with out.open("wb") as f:
        async for part in edge_tts.Communicate(text, voice, rate=TTS_RATE, boundary="WordBoundary").stream():
            if part["type"] == "audio":
                f.write(part["data"])
            elif part["type"] == "WordBoundary":
                begin = part["offset"] / 1e7
                words.append((begin, begin + part["duration"] / 1e7, part["text"]))
    return words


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


def _concat_list(path: Path, items: list[tuple[Path, float | None]]) -> Path:
    # as_posix(): ffmpeg concat membaca "\\" sebagai escape, jadi path Windows pakai "/".
    path.write_text("".join(f"file '{p.resolve().as_posix()}'\n" + (f"duration {d:.3f}\n" if d else "")
                            for p, d in items), encoding="utf-8")
    return path


def _render_scene(scene: dict, work: Path, *, index: int, total: int, brand: str, used: set[int]) -> Path:
    name = f"{index:02d}"
    audio, photo, seg = work / f"{name}.mp3", work / f"{name}.jpg", work / f"{name}.mp4"
    words = asyncio.run(_tts(scene["narration"], get_settings().tts_voice, audio))
    dur = min(words[-1][1] + PAUSE, _duration(audio)) if words else _duration(audio)
    background, credit = _background(scene.get("photo_theme", ""), used)
    background.save(photo, "JPEG", quality=90)
    card = render_card(scene["on_screen_text"], index=index, total=total, brand=brand, credit=credit)

    # Judul yang sama dengan narasi (hook) tidak perlu diulang sebagai teks suara.
    chunks = [] if scene["narration"] == scene["on_screen_text"] else caption_chunks(scene["narration"], words)
    layers: list[tuple[Path, float | None]] = []
    for n, (begin, end, text) in enumerate(chunks or [(0, dur, "")]):
        layer = work / f"{name}-{n:02d}.png"
        (_with_caption(card, text) if text else card).save(layer, compress_level=1)
        layers.append((layer, end - begin))
    layers.append((layers[-1][0], None))  # ffmpeg concat mengabaikan durasi gambar terakhir
    listing = _concat_list(work / f"{name}.txt", layers)

    # Foto digeser pelan, arahnya bergantian tiap adegan.
    move = f"t/{dur:.2f}" if index % 2 else f"(1-t/{dur:.2f})"
    _run([
        "ffmpeg", "-y", "-loop", "1", "-framerate", "30", "-i", str(photo),
        "-f", "concat", "-safe", "0", "-i", str(listing), "-i", str(audio),
        "-filter_complex", f"[0:v]crop={W}:{H}:x='(iw-{W})*{move}':y='(ih-{H})*{move}'[bg];"
                           "[bg][1:v]overlay=eof_action=repeat,format=yuv420p[v]",
        "-map", "[v]", "-map", "2:a", "-t", f"{dur:.2f}", "-r", "30",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2", "-af", "apad", str(seg),
    ])
    return seg


def render_video(script: dict, out_path: Path) -> Path:
    """`script` = payload TikTokScript (hook, scenes[{narration,on_screen_text,photo_theme}], ...)."""
    scenes = list(script["scenes"])
    hook = {"narration": script["hook"], "on_screen_text": script["hook"],
            "photo_theme": scenes[0].get("photo_theme", "") if scenes else ""}
    scenes.insert(0, hook)
    brand = get_settings().site_url.replace("https://", "").replace("http://", "")
    used: set[int] = set()
    with tempfile.TemporaryDirectory(prefix=out_path.stem + "_", dir=out_path.parent) as tmp:
        work = Path(tmp)
        segments = [_render_scene(sc, work, index=i, total=len(scenes), brand=brand, used=used)
                    for i, sc in enumerate(scenes)]
        listing = _concat_list(work / "list.txt", [(p, None) for p in segments])
        _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy",
              "-movflags", "+faststart", str(out_path)])
    log.info("video siap %s (%.1f detik)", out_path, _duration(out_path))
    return out_path
