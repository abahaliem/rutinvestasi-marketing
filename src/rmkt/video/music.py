"""Musik latar untuk video tanpa suara orang, selang-seling sehari dengan video bersuara.

Lagu dikelompokkan per suasana (`mood.py`) di `data/music/<suasana>/`, diunduh sekali dengan `rmkt musik` dari
salinan FreePD.com di archive.org. Lisensinya CC0 (domain publik): boleh komersial, tanpa kredit.
Lagu lain (mp3) boleh ditambahkan ke folder yang sama; pastikan lisensinya mencakup pemakaian bisnis
dan tidak mewajibkan kredit, karena video tidak menampilkannya.
"""
from __future__ import annotations

import logging
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from urllib.parse import quote

import httpx

from ..config import get_settings

log = logging.getLogger(__name__)

SOURCE = "https://archive.org/download/freepd/"
CLIP_SECONDS = 75  # video paling lama sekitar 55 detik
FETCH_BYTES = 4_000_000  # cukup untuk 75 detik pertama pada 320 kbps
CATALOG: dict[str, tuple[str, ...]] = {
    "tenang": ("misc/Infinite Peace", "misc/Kalimba Relaxation Music", "misc/River Meditation",
               "misc/Wisdom in the Sun", "misc/Painting Room", "misc/Icicles Melting", "misc/Adding the Sun",
               "romantic/Piano Magic Motive", "romantic/Isolation Waltz", "romantic/Patience Party",
               "misc/Infinite Wonder", "featured/Study and Relax", "Page2/Chill Soft", "Page2/Chill Air"),
    "semangat": ("upbeat/City Sunshine", "upbeat/Funshine", "upbeat/Limit 70", "upbeat/Screen Saver",
                 "upbeat/Pickled Pink", "upbeat/From Page to Practice", "upbeat/Inventing Flight",
                 "upbeat/And Just Like That", "misc/Energizing", "misc/Gotta Keep On Movin",
                 "misc/Finally See The Light", "scoring/Slice of Life"),
    "serius": ("scoring/Driving Concern", "misc/I Guess What I'm Trying to Say", "misc/Nordic Wist",
               "electronic/Meditating Beat", "scoring/The Drama", "scoring/After the End", "Page2/Chill Dark",
               "Page2/Chill Deep", "Page2/Ambient J Thoughtful", "Page2/Ambiant Truth", "Page2/Conflicted",
               "Page2/Circumspection"),
}


def tracks(mood: str) -> list[Path]:
    return sorted((get_settings().data_dir / "music" / mood).glob("*.mp3"))


def pick(day: str, mood: str) -> Path | None:
    """Lagu bergiliran; None bila belum ada lagu."""
    found = tracks(mood)
    return found[date.fromisoformat(day).toordinal() // 2 % len(found)] if found else None


def track_for(day: str, mood: str) -> Path | None:
    """Lagu untuk video musik hari itu, atau None bila hari itu giliran suara orang."""
    return pick(day, mood) if date.fromisoformat(day).toordinal() % 2 else None


def _download(client: httpx.Client, song: str, out: Path) -> bool:
    """Ambil potongan awal lagu dan samakan volumenya."""
    try:
        r = client.get(SOURCE + quote(f"{song}.mp3"), headers={"Range": f"bytes=0-{FETCH_BYTES - 1}"})
        r.raise_for_status()
        with tempfile.TemporaryDirectory() as tmp:
            raw, clip = Path(tmp) / "asli.mp3", Path(tmp) / "potongan.mp3"
            raw.write_bytes(r.content)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), "-map", "0:a", "-map_metadata", "-1",
                            "-af", "silenceremove=start_periods=1:start_threshold=-50dB,loudnorm=I=-18:TP=-2",
                            "-t", str(CLIP_SECONDS), "-ar", "44100", "-b:a", "128k", str(clip)], check=True)
            out.write_bytes(clip.read_bytes())
        return True
    except (httpx.HTTPError, subprocess.CalledProcessError) as e:
        log.warning("lagu %s gagal diunduh (%s)", song, type(e).__name__)
        return False


def sync() -> list[str]:
    """Unduh lagu katalog yang belum ada. Mengembalikan judul yang gagal; aman dijalankan ulang."""
    todo = []
    for mood, songs in CATALOG.items():
        folder = get_settings().data_dir / "music" / mood
        folder.mkdir(parents=True, exist_ok=True)
        for song in songs:
            out = folder / f"{song.rpartition('/')[2]}.mp3"
            if not out.exists():
                todo.append((song, out))
    with httpx.Client(timeout=180, follow_redirects=True) as client, ThreadPoolExecutor(4) as pool:
        done = list(pool.map(lambda job: _download(client, *job), todo))
    return [song for (song, _), ok in zip(todo, done) if not ok]
