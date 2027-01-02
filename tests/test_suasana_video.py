"""Musik dan gaya suara video mengikuti suasana naskah yang dipilih AI."""
from datetime import date, timedelta

import pytest

from rmkt.config import get_settings
from rmkt.content import generator
from rmkt.video import mood, music, render

DAYS = [(date(2027, 1, 4) + timedelta(days=i)).isoformat() for i in range(8)]


@pytest.fixture(autouse=True)
def _data(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)
    monkeypatch.setattr(get_settings(), "tts_voice", "id-ID-GadisNeural,id-ID-ArdiNeural")


def test_script_mood_is_limited_and_old_scripts_still_work():
    field = generator.TikTokScript.model_json_schema()["properties"]["mood"]
    assert field["enum"] == list(mood.MOODS)
    old = generator.TikTokScript(hook="a", scenes=[], caption="b", hashtags=[])
    assert old.mood in mood.MOODS


def test_each_mood_uses_its_own_songs(tmp_path):
    for name in mood.MOODS:
        (tmp_path / "music" / name).mkdir(parents=True)
        (tmp_path / "music" / name / f"{name}.mp3").write_bytes(b"x")
    assert {m: music.pick(DAYS[0], m).stem for m in mood.MOODS} == {m: m for m in mood.MOODS}


def test_voices_take_turns_on_voice_days():
    voice_days = [d for d in DAYS if date.fromisoformat(d).toordinal() % 2 == 0]
    assert [mood.voice_for(d) for d in voice_days] in (
        ["id-ID-GadisNeural", "id-ID-ArdiNeural"] * 2, ["id-ID-ArdiNeural", "id-ID-GadisNeural"] * 2)


def test_unknown_or_missing_mood_falls_back():
    assert mood.of({}) == mood.of({"mood": "galau"}) == mood.DEFAULT


def test_slower_mood_counts_as_longer_video():
    script = {"hook": "kata " * 10, "scenes": [{"narration": "kata " * 40}]}
    seconds = {m: generator.video_seconds({**script, "mood": m}) for m in mood.MOODS}
    assert seconds["serius"] > seconds["tenang"] > seconds["semangat"]


@pytest.mark.parametrize("day", DAYS[:2])
def test_daily_render_uses_mood_for_sound(monkeypatch, tmp_path, day):
    got = {}
    monkeypatch.setattr(render, "render_video", lambda script, out, **k: got.update(k) or out)
    render.render_day({"mood": "serius"}, day, tmp_path / "v.mp4")
    assert got["music"] == music.track_for(day, "serius") and got["voice"] == mood.voice_for(day)
