"""Foto latar video. AI hanya memilih tema; fotonya dari daftar Pixabay yang sudah diperiksa satu per satu.

Pencarian bebas di Pixabay pernah memberi foto tengkorak dan makaron untuk video edukasi, jadi jangan
menambah id tanpa melihat fotonya: tanpa logo merek, tanpa anak sebagai subjek utama, tanpa kesan pamer uang.
"""
from __future__ import annotations

import io
import logging
import random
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


def pick(theme: str, used: set[int]) -> int | None:
    """Foto acak dari tema itu yang belum dipakai di video yang sama."""
    free = [i for i in PHOTOS.get(theme, ()) if i not in used]
    if not free:
        return None
    used.add(choice := random.choice(free))
    return choice


def fetch(theme: str, used: set[int]) -> tuple[Image.Image, str] | None:
    """(foto, kredit), atau None supaya video memakai gradien brand. Pesan error tidak memuat API key."""
    key = get_settings().pixabay_api_key
    photo_id = pick(theme, used) if key else None
    if photo_id is None:
        return None
    try:
        r = httpx.get("https://pixabay.com/api/", params={"key": key, "id": photo_id}, timeout=30)
        r.raise_for_status()
        hit = r.json()["hits"][0]
        img = httpx.get(hit["largeImageURL"], timeout=60, follow_redirects=True)
        img.raise_for_status()
        return Image.open(io.BytesIO(img.content)).convert("RGB"), f"Foto: {hit.get('user') or 'Pixabay'} / Pixabay"
    except Exception as e:
        log.warning("foto latar %s gagal (%s); pakai gradien brand", photo_id, type(e).__name__)
        return None
