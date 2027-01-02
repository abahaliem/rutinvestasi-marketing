"""Render skrip TikTok menjadi video vertikal 1080x1920.

Tiap adegan: foto latar Pixabay yang bergerak pelan (atau gradien brand) + judul + teks yang mengikuti
suara (edge-tts), lalu digabung dengan ffmpeg. Hening di akhir tiap suara dipotong.
Video musik: tanpa suara orang, narasi tampil sebagai teks selama cukup untuk dibaca.
Butuh `ffmpeg` dan `ffprobe` terpasang di server.
"""
from __future__ import annotations

import asyncio
import logging
import re
import subprocess
import tempfile
import time
from pathlib import Path

import aiohttp
import edge_tts
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from ..brand import get_brand, hex_rgb
from ..config import get_settings
from . import mood, photos
from .music import pick

log = logging.getLogger(__name__)

W, H = 1080, 1920
MARGIN = 96
# Zona aman TikTok: hindari ~250 px atas dan ~420 px bawah (tombol & caption).
SAFE_TOP, SAFE_BOTTOM = 250, H - 420
CAPTION_Y = SAFE_BOTTOM - 190  # baris teks yang mengikuti suara
CAPTION_CHARS = 28
ZOOM = 1.12  # foto sedikit lebih besar dari layar supaya bisa digeser pelan
BODY_DELAY = 0.6  # detik; video musik
PAUSE = 0.3  # jeda antaradegan setelah kata terakhir

AAC = ["-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2"]

TTS_ERRORS = (edge_tts.exceptions.EdgeTTSException, aiohttp.ClientError, TimeoutError, OSError)

Words = list[tuple[float, float, str]]  # (mulai, selesai, kata) dalam detik


class VoiceUnavailable(RuntimeError):
    """Layanan suara tidak menjawab setelah beberapa percobaan."""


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


def reading_seconds(text: str) -> float:
    """Lama tampil supaya teks sempat dibaca dengan tenang."""
    return max(3.0, 1.2 + 0.36 * len(text.split()))


def _background(theme: str, used: set[int]) -> Image.Image:
    """Foto latar berlapis ungu gelap, atau gradien brand bila tidak ada foto."""
    b = get_brand()
    size = (int(W * ZOOM) // 2 * 2, int(H * ZOOM) // 2 * 2)
    photo = photos.fetch(theme, used)
    if not photo:
        return _gradient(hex_rgb(b.primary_deep), hex_rgb(b.primary)).resize(size)
    img = ImageOps.fit(photo, size, method=Image.LANCZOS).filter(ImageFilter.GaussianBlur(1.5))
    return Image.blend(img, Image.new("RGB", size, hex_rgb(b.primary_deep)), 0.64)


def render_card(text: str, *, index: int, total: int, brand: str, body: str = "",
                show_body: bool = True) -> Image.Image:
    """Lapisan transparan satu adegan: logo, judul, progres, dan alamat situs.

    `body` = isi narasi di bawah judul (video musik). `show_body=False` menyisakan tempatnya saja.
    """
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
    text_font = _font(b.font("semibold"), 54)
    body_lines = _wrap(d, body, text_font, W - 2 * MARGIN - 40) if body else []
    body_h = 100 + 76 * len(body_lines) if body else 0
    bottom = SAFE_BOTTOM if body else CAPTION_Y
    y = logo_bottom + ((bottom - logo_bottom) - line_h * len(lines) - body_h) // 2
    for line in lines:
        d.text(((W - d.textlength(line, font=big)) / 2, y), line, font=big, fill=(255, 255, 255))
        y += line_h

    # Garis emas di bawah judul, mengikuti garis emas di logo.
    d.rounded_rectangle([(W - 160) // 2, y + 28, (W + 160) // 2, y + 44], radius=8, fill=accent)

    if body and show_body:
        top = y + 84
        d.rounded_rectangle([MARGIN - 20, top, W - MARGIN + 20, top + 76 * len(body_lines) + 44], radius=28,
                            fill=(*hex_rgb(b.primary_deep), 225))
        for i, line in enumerate(body_lines):
            d.text(((W - d.textlength(line, font=text_font)) / 2, top + 20 + 76 * i), line, font=text_font,
                   fill=(255, 255, 255))

    # Progres adegan (emas) di paling atas.
    d.rectangle([0, 0, W, 12], fill=hex_rgb(b.primary_deep))
    d.rectangle([0, 0, int(W * (index + 1) / total), 12], fill=accent)

    # Alamat situs, Poppins SemiBold emas, di atas zona caption.
    small = _font(b.font("semibold"), 44)
    d.text(((W - d.textlength(brand, font=small)) / 2, SAFE_BOTTOM + 40), brand, font=small, fill=accent)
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


# Suara Ardi menolak atau macet pada kombinasi kalimat + tempo tertentu (sekitar 15%), selalu sama bila diulang;
# tempo digeser beberapa persen supaya lolos, tanpa terdengar bedanya.
TTS_NUDGES = (0, 1, 3, 2, 5)
TTS_TIMEOUT = 25  # detik per percobaan


def _speak(text: str, voice: str, out: Path, style: tuple[int, int]) -> Words:
    """Layanan suara gratis kadang memutus sambungan: coba lagi dengan tempo sedikit berbeda sebelum menyerah."""
    error = ""
    for nudge in TTS_NUDGES:
        try:
            return asyncio.run(asyncio.wait_for(_tts(text, voice, out, (style[0] + nudge, style[1])), TTS_TIMEOUT))
        except TTS_ERRORS as e:
            error = type(e).__name__
            log.info("suara %s gagal (%s), coba lagi", voice, error)
            time.sleep(2)
    raise VoiceUnavailable(error)


async def _tts(text: str, voice: str, out: Path, style: tuple[int, int] = (0, 0)) -> Words:
    """Simpan suara dan kembalikan waktu tiap kata."""
    words: Words = []
    with out.open("wb") as f:
        async for part in edge_tts.Communicate(text, voice, rate=f"{style[0]:+d}%", pitch=f"{style[1]:+d}Hz",
                                               boundary="WordBoundary").stream():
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


def _render_scene(scene: dict, work: Path, *, index: int, total: int, brand: str, used: set[int],
                  silent: bool = False, voice: str = "", style: tuple[int, int] = (0, 0)) -> Path:
    name = f"{index:02d}"
    audio, photo, seg = work / f"{name}.mp3", work / f"{name}.jpg", work / f"{name}.mp4"
    title, narration = scene["on_screen_text"], scene["narration"]
    body = narration if silent and narration != title else ""
    if silent:
        words, dur = [], reading_seconds(f"{title} {body}")
    else:
        words = _speak(narration, voice, audio, style)
        dur = min(words[-1][1] + PAUSE, _duration(audio)) if words else _duration(audio)
    _background(scene.get("photo_theme", ""), used).save(photo, "JPEG", quality=90)
    card = render_card(title, index=index, total=total, brand=brand, body=body)

    # Judul yang sama dengan narasi (hook) tidak perlu diulang sebagai teks suara.
    chunks = [] if narration == title else caption_chunks(narration, words)
    layers: list[tuple[Path, float | None]] = []
    for n, (begin, end, text) in enumerate(chunks or [(0, dur, "")]):
        layer = work / f"{name}-{n:02d}.png"
        (_with_caption(card, text) if text else card).save(layer, compress_level=1)
        layers.append((layer, end - begin))
    if body:  # judul muncul lebih dulu, isinya menyusul
        opening = work / f"{name}-judul.png"
        render_card(title, index=index, total=total, brand=brand, body=body,
                    show_body=False).save(opening, compress_level=1)
        layers = [(opening, BODY_DELAY), (layers[0][0], dur - BODY_DELAY)]
    layers.append((layers[-1][0], None))  # ffmpeg concat mengabaikan durasi gambar terakhir
    listing = _concat_list(work / f"{name}.txt", layers)

    # Foto digeser pelan, arahnya bergantian tiap adegan.
    move = f"t/{dur:.2f}" if index % 2 else f"(1-t/{dur:.2f})"
    _run([
        "ffmpeg", "-y", "-loop", "1", "-framerate", "30", "-i", str(photo),
        "-f", "concat", "-safe", "0", "-i", str(listing),
        *([] if silent else ["-i", str(audio)]),
        "-filter_complex", f"[0:v]crop={W}:{H}:x='(iw-{W})*{move}':y='(ih-{H})*{move}'[bg];"
                           "[bg][1:v]overlay=eof_action=repeat,format=yuv420p[v]",
        "-map", "[v]", "-t", f"{dur:.2f}", "-r", "30",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        *([] if silent else ["-map", "2:a", *AAC, "-af", "apad"]), str(seg),
    ])
    return seg


def render_video(script: dict, out_path: Path, *, music: Path | None = None, voice: str = "") -> Path:
    """`script` = payload TikTokScript (hook, scenes[{narration,on_screen_text,photo_theme}], ...).

    `music` diisi: video tanpa suara orang, lagunya diulang bila lebih pendek dari video.
    """
    scenes = list(script["scenes"])
    hook = {"narration": script["hook"], "on_screen_text": script["hook"],
            "photo_theme": scenes[0].get("photo_theme", "") if scenes else ""}
    scenes.insert(0, hook)
    voice = voice or get_settings().tts_voice.split(",")[0].strip()
    brand = get_settings().site_url.replace("https://", "").replace("http://", "")
    used: set[int] = set()
    with tempfile.TemporaryDirectory(prefix=out_path.stem + "_", dir=out_path.parent) as tmp:
        work = Path(tmp)
        segments = [_render_scene(sc, work, index=i, total=len(scenes), brand=brand, used=used,
                                  silent=music is not None, voice=voice, style=mood.STYLE[mood.of(script)])
                    for i, sc in enumerate(scenes)]
        listing = _concat_list(work / "list.txt", [(p, None) for p in segments])
        sound = ["-c", "copy"]
        if music:
            total = sum(_duration(p) for p in segments)
            sound = ["-stream_loop", "-1", "-i", str(music), "-map", "0:v", "-map", "1:a", "-c:v", "copy", *AAC,
                     "-af", f"afade=t=in:d=0.5,afade=t=out:st={total - 1.5:.2f}:d=1.5", "-t", f"{total:.2f}"]
        _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), *sound,
              "-movflags", "+faststart", str(out_path)])
    log.info("video siap %s (%.1f detik)", out_path, _duration(out_path))
    return out_path


def render_day(script: dict, day: str, out_path: Path, noon: bool = False) -> Path:
    """Video siang memakai musik, video malam memakai suara orang. Lagu dan suara mengikuti tanggal dan suasana."""
    name = mood.of(script)
    try:
        return render_video(script, out_path, music=pick(day, name) if noon else None, voice=mood.voice_for(day))
    except VoiceUnavailable:
        song = pick(day, name)
        if not song:
            raise
        log.warning("layanan suara tidak menjawab; video %s dibuat dengan musik", day)
        return render_video(script, out_path, music=song)
