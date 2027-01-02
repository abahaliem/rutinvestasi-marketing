"""Suasana video: dipilih AI saat menulis naskah, menentukan lagu dan gaya suara. Tanpa panggilan AI tambahan."""
from __future__ import annotations

from datetime import date
from typing import Literal, get_args

from ..config import get_settings

Mood = Literal["tenang", "semangat", "serius"]
MOODS: tuple[str, ...] = get_args(Mood)
DEFAULT: Mood = "tenang"

# edge-tts hanya bisa diatur tempo, tinggi nada, dan volumenya: (tempo %, tinggi nada Hz).
STYLE: dict[str, tuple[int, int]] = {"tenang": (5, 0), "semangat": (14, 6), "serius": (0, -5)}


def of(script: dict) -> str:
    """Suasana naskah; naskah lama atau nilai tak dikenal memakai suasana bawaan."""
    m = script.get("mood")
    return m if m in MOODS else DEFAULT


def voice_for(day: str) -> str:
    """Pengisi suara bergantian tiap giliran video bersuara. TTS_VOICE boleh berisi beberapa, dipisah koma."""
    voices = [v.strip() for v in get_settings().tts_voice.split(",") if v.strip()]
    return voices[date.fromisoformat(day).toordinal() // 2 % len(voices)]
