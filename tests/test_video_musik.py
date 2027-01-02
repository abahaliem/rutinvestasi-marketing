"""Video musik: selang-seling harian, tanpa suara orang, teks cukup lama untuk dibaca."""
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import edge_tts
import pytest
from PIL import Image

from rmkt.config import get_settings
from rmkt.video import mood, music, photos, render


def test_music_alternates_daily_and_needs_tracks(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)
    days = [(date(2027, 1, 4) + timedelta(days=i)).isoformat() for i in range(6)]
    assert [music.track_for(d, "tenang") for d in days] == [None] * 6  # belum ada lagu: semua memakai suara
    (tmp_path / "music" / "tenang").mkdir(parents=True)
    for n in "ab":
        (tmp_path / "music" / "tenang" / f"{n}.mp3").write_bytes(b"x")
    got = [music.track_for(d, "tenang") for d in days]
    assert [bool(t) for t in got] in ([True, False] * 3, [False, True] * 3)
    used = [t.name for t in got if t]
    assert used[0] != used[1]  # lagunya bergantian


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="butuh ffmpeg")
def test_music_video_has_no_voice_and_time_to_read(monkeypatch, tmp_path):
    monkeypatch.setattr(render, "_tts", lambda *a: pytest.fail("video musik tidak memakai suara orang"))
    monkeypatch.setattr(photos, "fetch", lambda theme, used: Image.new("RGB", (900, 1300), "gray"))
    monkeypatch.setattr(render, "get_brand", lambda: type("B", (), {
        "primary": "#6D3BD6", "accent": "#F4B63F", "primary_deep": "#2A1270", "logo_png": None,
        "font": lambda self, w: "tidak-ada.ttf"})())
    song = tmp_path / "lagu.mp3"  # lebih pendek dari video: harus diulang
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=duration=2", str(song)], check=True)
    script = {"hook": "Mulai dari kecil", "scenes": [
        {"narration": "Waktu lebih penting daripada besar setoran kamu tiap bulan.", "on_screen_text": "Waktu",
         "photo_theme": "waktu"}]}
    out = render.render_video(script, tmp_path / "v.mp4", music=song)
    assert render._duration(out) == pytest.approx(
        render.reading_seconds("Mulai dari kecil") + render.reading_seconds("Waktu " + script["scenes"][0]["narration"]), abs=0.3)
    streams = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "csv=p=0",
                              str(out)], capture_output=True, text=True).stdout
    audio = next(float(x.split(",")[1]) for x in streams.split() if x.startswith("audio"))
    assert audio == pytest.approx(render._duration(out), abs=0.3)


def test_catalog_has_many_songs_per_mood_without_duplicates():
    assert set(music.CATALOG) == set(mood.MOODS)
    titles = [t for group in music.CATALOG.values() for t in group]
    assert all(len(g) >= 12 for g in music.CATALOG.values()) and len(titles) == len({t.rpartition("/")[2] for t in titles})


def test_only_no_attribution_songs_are_downloaded():
    assert music.SOURCE == "https://archive.org/download/freepd/"  # salinan FreePD.com, CC0 tanpa kredit


def test_sync_downloads_only_missing_songs(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)
    monkeypatch.setattr(music, "CATALOG", {"tenang": ("misc/Ada", "misc/Baru", "misc/Rusak")})
    (tmp_path / "music" / "tenang").mkdir(parents=True)
    (tmp_path / "music" / "tenang" / "Ada.mp3").write_bytes(b"x")
    asked = []
    monkeypatch.setattr(music, "_download", lambda c, song, out: asked.append(song) or song != "misc/Rusak")
    assert music.sync() == ["misc/Rusak"] and asked == ["misc/Baru", "misc/Rusak"]


def test_voice_is_retried_then_replaced_by_music(monkeypatch, tmp_path):
    tries, songs = [], []

    async def down(text, voice, out, style):
        tries.append(style[0])
        raise edge_tts.exceptions.NoAudioReceived("putus")

    monkeypatch.setattr(render, "_tts", down)
    monkeypatch.setattr(render.time, "sleep", lambda s: None)
    with pytest.raises(render.VoiceUnavailable):
        render._speak("halo", "suara", tmp_path / "a.mp3", (0, 0))
    assert len(tries) == len(set(tries)) >= 4  # kombinasi kalimat + tempo yang sama selalu ditolak lagi
    assert max(tries) <= 5

    def fake_video(script, out, *, music=None, voice=""):
        songs.append(music)
        if music is None:
            raise render.VoiceUnavailable("putus")
        return out

    monkeypatch.setattr(render, "render_video", fake_video)
    monkeypatch.setattr(render, "track_for", lambda day, m: None)
    monkeypatch.setattr(render, "pick", lambda day, m: tmp_path / "lagu.mp3")
    render.render_day({"mood": "serius"}, "2027-01-05", tmp_path / "v.mp4")
    assert songs == [None, tmp_path / "lagu.mp3"]
    monkeypatch.setattr(render, "pick", lambda day, m: None)
    with pytest.raises(render.VoiceUnavailable):
        render.render_day({"mood": "serius"}, "2027-01-05", tmp_path / "v.mp4")
