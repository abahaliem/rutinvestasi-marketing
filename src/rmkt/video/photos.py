"""Foto latar video. AI hanya memilih tema; fotonya dari daftar Pixabay yang sudah diperiksa satu per satu.

Pencarian bebas di Pixabay pernah memberi foto tengkorak dan makaron untuk video edukasi, jadi jangan
menambah id tanpa melihat fotonya: tanpa logo merek, tanpa anak sebagai subjek utama, tanpa kesan pamer uang.
"""
from __future__ import annotations

import io
import logging
import random
import time
from pathlib import Path
from typing import Literal, get_args

import httpx
from PIL import Image

from ..config import get_settings

log = logging.getLogger(__name__)

Theme = Literal["menabung", "uang", "menghitung", "mencatat", "tumbuh", "waktu", "rencana", "perjalanan",
                "keluarga", "bekerja", "bingung", "ponsel"]
THEMES: tuple[str, ...] = get_args(Theme)
PHOTOS: dict[str, tuple[int, ...]] = {
    "menabung": (6688955, 744462, 632116),
    "uang": (3382555, 547617, 870764),
    "menghitung": (256305, 7091494, 7574111),
    "mencatat": (4491416, 3025558, 3015484, 7292235),
    "tumbuh": (10143635, 8403513, 5618237, 5822566),
    "waktu": (5084284, 7833771, 8375477, 10327112),
    "rencana": (660669, 2559708, 7292233),
    "perjalanan": (7992161, 5281668, 970704, 7367539),
    "keluarga": (6002642, 9704926, 9719575),
    "bekerja": (4222025, 2583442, 6012873),
    "bingung": (1850268, 5073845, 5480508),
    "ponsel": (1577035, 3146387, 10318482),
}


PAUSE_SECONDS = 8  # server gambar Pixabay membatasi unduhan beruntun (HTTP 429)


def _path(photo_id: int) -> Path:
    return get_settings().data_dir / "photos" / f"{photo_id}.jpg"


def _download(photo_id: int) -> bool:
    """Simpan foto di server. Pesan error tidak memuat API key. Lisensi Pixabay tidak mewajibkan kredit."""
    key = get_settings().pixabay_api_key
    if not key:
        return False
    try:
        r = httpx.get("https://pixabay.com/api/", params={"key": key, "id": photo_id}, timeout=30)
        r.raise_for_status()
        img = httpx.get(r.json()["hits"][0]["largeImageURL"], timeout=60, follow_redirects=True)
        img.raise_for_status()
        photo = Image.open(io.BytesIO(img.content)).convert("RGB")
        _path(photo_id).parent.mkdir(parents=True, exist_ok=True)
        photo.save(_path(photo_id), "JPEG", quality=92)
        return True
    except Exception as e:
        log.warning("foto latar %s gagal diunduh (%s)", photo_id, type(e).__name__)
        return False


def sync() -> list[int]:
    """Unduh foto yang belum tersimpan, satu per satu dengan jeda. Mengembalikan id yang gagal."""
    failed = []
    for photo_id in dict.fromkeys(i for ids in PHOTOS.values() for i in ids):
        if not _path(photo_id).exists():
            if not _download(photo_id):
                failed.append(photo_id)
            time.sleep(PAUSE_SECONDS)
    return failed


def fetch(theme: str, used: set[int]) -> Image.Image | None:
    """Foto acak dari tema itu yang belum dipakai di video yang sama; yang tersimpan didahulukan.
    None supaya video memakai gradien brand."""
    free = [i for i in PHOTOS.get(theme, ()) if i not in used]
    saved = [i for i in free if _path(i).exists()]
    if not free or not saved and not _download(random.choice(free)):
        return None
    choice = random.choice(saved or [i for i in free if _path(i).exists()])
    used.add(choice)
    return Image.open(_path(choice)).convert("RGB")
