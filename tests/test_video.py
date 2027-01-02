"""Video pendek: durasi terjaga, teks mengikuti suara, jeda dipotong, Rupiah tidak terpecah."""
import shutil
import subprocess

import pytest
from PIL import Image, ImageDraw

from rmkt.content import generator
from rmkt.video import photos, render


def _script(**kw) -> dict:
    return {"hook": "Kenapa menabung terasa pelan?", "caption": "Yuk mulai", "hashtags": ["investasi"],
            "scenes": [{"narration": "Waktu lebih penting daripada besar setoran.", "on_screen_text": "Waktu itu penting",
                        "photo_theme": "waktu"}], **kw}


# Waktu bicara asli contoh pertama (edge-tts, tempo normal) tanpa hening di akhir.
@pytest.mark.parametrize("text, words", [
    ("Rp. 200.000 per bulan", 6),            # dua ratus ribu rupiah per bulan
    ("Rp. 72.000.000", 5),                   # tujuh puluh dua juta rupiah
    ("umur 20 dan 30", 6), ("bunga 8 persen", 3),
])
def test_numbers_count_as_the_words_people_hear(text, words):
    assert generator.spoken_words(text) == words


def test_too_long_script_is_rewritten_but_never_blocks():
    long = _script(scenes=[{"narration": "kata " * 40, "on_screen_text": "a", "photo_theme": "uang"}] * 4)
    issues = generator.check_channel("tiktok", long)
    assert any("narasi video terlalu panjang" in i for i in issues)
    assert generator.blocking_issues(issues) == []
    assert generator.check_channel("tiktok", _script()) == []


@pytest.mark.parametrize("hook", ["Bedanya bisa ratusan juta.", "Puluhan juta hilang", "Beda beberapa miliar"])
def test_vague_money_in_video_blocks(hook):
    assert generator.blocking_issues(generator.check_channel("tiktok", _script(hook=hook)))


def test_rupiah_stays_on_one_line():
    d = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    font = render._font("tidak-ada.ttf", 60)
    lines = render._wrap(d, "Setoran Rp. 72.000.000", font, d.textlength("Setoran Rp.", font=font) + 5)
    assert lines == ["Setoran", "Rp. 72.000.000"]


def test_captions_follow_the_voice_and_keep_punctuation():
    words = [(0.1, 0.5, "Kamu"), (0.5, 1.0, "menabung"), (1.0, 2.2, "Rp. 200.000"), (2.2, 2.3, "per"),
             (2.3, 2.8, "bulan"), (3.1, 3.4, "bunga"), (3.4, 3.9, "8"), (3.9, 4.5, "persen")]
    caps = render.caption_chunks("Kamu menabung Rp. 200.000 per bulan, bunga 8 persen.", words)
    assert " ".join(t for _, _, t in caps) == "Kamu menabung Rp. 200.000 per bulan, bunga 8 persen."
    assert all(len(t) <= render.CAPTION_CHARS for _, _, t in caps)
    assert caps[0][0] == 0 and [c[1] for c in caps[:-1]] == [c[0] for c in caps[1:]]
    assert next(a for a, _, t in caps if t.startswith("bunga")) == 3.1  # baris baru mulai saat diucapkan


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="butuh ffmpeg")
def test_render_cuts_silence_and_moves_background(tmp_path, monkeypatch):
    async def fake_tts(text, voice, out):  # suara 1 detik + hening 2 detik, seperti ekor edge-tts
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=duration=1", "-af", "apad=pad_dur=2",
                        str(out)], check=True)
        return [(0.1, 1.0, text.split()[0])]

    monkeypatch.setattr(render, "_tts", fake_tts)
    monkeypatch.setattr(render, "get_brand", lambda: type("B", (), {
        "primary": "#6D3BD6", "accent": "#F4B63F", "primary_deep": "#2A1270", "logo_png": None,
        "font": lambda self, w: "tidak-ada.ttf"})())
    photo = Image.effect_noise((900, 1300), 90).convert("RGB")
    asked = []
    monkeypatch.setattr(photos, "fetch", lambda theme, used: asked.append(theme) or (photo, "Foto: A / Pixabay"))
    out = render.render_video(_script(), tmp_path / "v.mp4")
    assert 2.0 < render._duration(out) < 3.6  # 2 adegan; tanpa pemotongan menjadi lebih dari 6 detik
    assert asked == ["waktu", "waktu"]
    frames = []
    for t in ("1.5", "1.9"):
        f = tmp_path / f"{t}.png"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", t, "-i", str(out), "-frames:v", "1", str(f)], check=True)
        frames.append(Image.open(f).convert("RGB"))
    assert frames[0].size == (1080, 1920) and frames[0].tobytes() != frames[1].tobytes()
    assert not (tmp_path / "v_work").exists()


def test_ai_can_only_choose_vetted_photo_themes():
    assert set(photos.PHOTOS) == set(photos.THEMES)
    assert generator.Scene.model_json_schema()["properties"]["photo_theme"]["enum"] == list(photos.THEMES)


def test_one_video_never_repeats_a_photo():
    used: set[int] = set()
    picked = [photos.pick("waktu", used) for _ in photos.PHOTOS["waktu"]]
    assert sorted(picked) == sorted(photos.PHOTOS["waktu"]) and photos.pick("waktu", used) is None
