"""Dua video sehari di Instagram dan Facebook: siang (musik, topik lain) dan malam (suara, topik utama)."""
import json
from datetime import date, datetime, timedelta

import pytest
from test_core import _pack

from rmkt import metrics, pipeline, tracking
from rmkt.config import get_settings
from rmkt.content import generator, image
from rmkt.db import DB
from rmkt.video import mood, music, render

DAY = date(2027, 1, 5)
NOON = {"video_siang", "instagram_siang", "facebook_siang"}
SCRIPT = {"hook": "Uang kecil terasa percuma?", "caption": "Mulai dulu", "hashtags": ["investasi"], "mood": "semangat",
          "scenes": [{"narration": "Sisihkan Rp. 200.000 tiap bulan.", "on_screen_text": "Mulai kecil", "photo_theme": "menabung"}]}


@pytest.fixture
def db(tmp_path, monkeypatch):
    for k, v in {"DATA_DIR": tmp_path / "data", "OUTPUT_DIR": tmp_path / "out", "VIDEO_ENABLED": "true",
                 "TTS_VOICE": "id-ID-GadisNeural,id-ID-ArdiNeural",
                 "DASHBOARD_PUBLIC_URL": "https://mkt.contoh.com"}.items():
        monkeypatch.setenv(k, str(v))
    get_settings.cache_clear()
    yield DB(tmp_path / "t.db")
    get_settings.cache_clear()


def _login(db, *platforms):
    for p in platforms:
        db.save_token(p, {"access_token": "tok", "user_id": "u", "page_id": "p"})


def _ai(monkeypatch, **override):
    """Ganti panggilan AI; kembalikan daftar (prompt, skema)."""
    calls = []
    caption = {"caption": "Mulai dari kecil dulu", "hashtags": ["investasi"]}
    data = {**_pack().model_dump(), "video_siang": SCRIPT, "instagram_siang": caption,
            "facebook_siang": caption, "instagram_pagi": caption, "facebook_pagi": caption, **override}

    def fake(system, prompt, model, **kw):
        calls.append((prompt, model))
        return model.model_validate(data)

    monkeypatch.setattr(generator.llm, "generate", fake)
    monkeypatch.setattr(generator.news, "fetch_news", lambda: [])
    monkeypatch.setattr(generator.trends, "fetch_trends", lambda: [])
    monkeypatch.setattr(generator.seo_plan, "make_plan", lambda *a: None)
    monkeypatch.setattr(generator.editor, "review", lambda texts, facts, check: texts)
    return calls


def _generate(db, **kw):
    return {r["channel"]: r for r in map(db.content, generator.generate_daily(db, DAY, **kw))}


def test_both_scripts_come_from_one_ai_call_with_different_topics(db, monkeypatch):
    _login(db, "instagram", "facebook")
    calls = _ai(monkeypatch)
    rows = _generate(db)
    first = set(calls[0][1].model_fields)
    assert NOON | {"tiktok", "instagram", "facebook"} <= first
    assert NOON <= set(rows)
    noon = {rows[c]["topic"] for c in NOON}
    assert len(noon) == 1 and noon != {rows["article"]["topic"]}
    assert noon.pop() in calls[0][0]


def test_noon_channels_follow_login_setting_and_clock(db, monkeypatch):
    assert generator.noon_channels(db) == []
    _login(db, "facebook")
    assert generator.noon_channels(db) == ["video_siang", "facebook_siang"]
    _ai(monkeypatch)
    assert not NOON & set(_generate(db, noon=False))
    monkeypatch.setenv("VIDEO_ENABLED", "false")
    get_settings.cache_clear()
    assert generator.noon_channels(db) == []


@pytest.mark.parametrize("hour, expected", [(5, True), (13, False)])
def test_noon_video_is_not_written_when_its_time_has_passed(hour, expected):
    now = datetime(DAY.year, DAY.month, DAY.day, hour, 30, tzinfo=get_settings().tz)
    assert pipeline.upcoming("instagram_siang", DAY, now) is expected


def test_noon_topic_differs_from_short_threads_posts():
    for i in range(60):
        day = DAY + timedelta(days=i)
        noon = generator.noon_topic(day, "utama")
        assert noon != generator.topics.evergreen_topic(day, {"utama"})
        assert generator.noon_topic(day, noon) != noon


def test_noon_content_is_checked_like_evening():
    bad = {**SCRIPT, "hook": "Modal 10 juta pasti untung?"}
    assert generator.blocking_issues(generator.check_channel("video_siang", bad))
    for ch in ("instagram_siang", "facebook_siang"):
        assert generator.check_channel(ch, {"caption": "", "hashtags": []})


def _save(db, script_ch, ch, status="approved", **payload):
    db.upsert_content(DAY.isoformat(), script_ch, "t", SCRIPT, status, [])
    return db.content(db.upsert_content(DAY.isoformat(), ch, "t", {"caption": "Halo", "hashtags": [], "format": "video",
                                                                   **payload}, "approved", []))


def _fakes(monkeypatch):
    sent, rendered = [], []

    class Client:
        def __init__(self, db):
            pass

        def publish_reel(self, path, caption):
            sent.append(("reel", path.name, caption))
            return "r1"

        def publish_video(self, path, title, caption):
            sent.append(("video", path.name, caption))
            return "v1"

        def publish_photo(self, img, caption, alt=""):
            sent.append(("foto", caption))
            return "f1"

    def fake_render(script, day, path, noon=False):
        rendered.append(noon)
        path.write_bytes(b"mp4")
        return path

    monkeypatch.setattr(pipeline, "InstagramClient", Client)
    monkeypatch.setattr(pipeline, "FacebookClient", Client)
    monkeypatch.setattr(pipeline, "render_day", fake_render)
    return sent, rendered


@pytest.mark.parametrize("script, ch, noon", [("tiktok", "instagram", False), ("video_siang", "instagram_siang", True),
                                              ("tiktok", "facebook", False), ("video_siang", "facebook_siang", True)])
def test_each_slot_publishes_its_own_video(db, monkeypatch, script, ch, noon):
    sent, rendered = _fakes(monkeypatch)
    pipeline.publish_one(db, _save(db, script, ch))
    assert rendered == [noon] and sent[0][1] == f"{DAY}{'-siang' if noon else ''}.mp4"


def test_noon_facebook_does_not_link_the_article_of_another_topic(db, monkeypatch):
    sent, _ = _fakes(monkeypatch)
    db.update_content(db.upsert_content(DAY.isoformat(), "article", "t", {}, "published", []),
                      external_id="https://rutinvestasi.com/blog/a")
    pipeline.publish_one(db, _save(db, "video_siang", "facebook_siang"))
    assert "blog/a" not in sent[0][2]


@pytest.mark.parametrize("status", ["blocked", "rejected"])
def test_rejected_script_is_never_published_as_video(db, monkeypatch, status):
    sent, rendered = _fakes(monkeypatch)
    monkeypatch.setattr(pipeline, "_image_or_none", lambda db, day: {"path": "x", "alt": ""})
    monkeypatch.setattr(pipeline, "ensure_portrait", lambda db, day: None)
    monkeypatch.setattr(pipeline, "public_url", lambda *a, **k: "https://x/a.jpg")
    for ch in ("instagram", "facebook"):  # malam: diganti gambar harian
        pipeline.publish_one(db, _save(db, "tiktok", ch, status))
    assert [s[0] for s in sent] == ["foto", "foto"]
    with pytest.raises(RuntimeError, match="skrip"):  # siang: gambar harian milik topik lain
        pipeline.publish_one(db, _save(db, "video_siang", "instagram_siang", status))
    assert not rendered


def test_script_row_itself_is_not_published(db, monkeypatch):
    _login(db, "instagram")
    _fakes(monkeypatch)
    monkeypatch.setattr(pipeline.telegram, "send", lambda *a, **k: None)
    _save(db, "video_siang", "instagram_siang")
    pipeline.run_publish(db, DAY)
    rows = {r["channel"]: r["status"] for r in db.content_for_day(DAY.isoformat())}
    assert rows == {"video_siang": "approved", "instagram_siang": "published"}


def test_noon_slot_has_its_own_time():
    assert pipeline.publish_time("instagram_siang") == pipeline.publish_time("facebook_siang") == "12:00"
    assert not NOON & pipeline.SOCIAL_CHANNELS
    assert pipeline.NOON_VIDEO_CHANNELS == {"instagram_siang", "facebook_siang"}


def test_noon_is_music_and_evening_is_voice(db, monkeypatch, tmp_path):
    for n in "ab":
        p = get_settings().data_dir / "music" / "serius" / f"{n}.mp3"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
    got = []
    monkeypatch.setattr(render, "render_video", lambda script, out, *, music=None, voice="": got.append((music, voice)) or out)
    for d in ("2027-01-05", "2027-01-06"):
        render.render_day({"mood": "serius"}, d, tmp_path / "a.mp4", noon=True)
        render.render_day({"mood": "serius"}, d, tmp_path / "b.mp4")
    assert got[0][0] and got[2][0] and got[0][0] != got[2][0]  # siang: lagu berganti tiap hari
    assert got[1][0] is None and got[3][0] is None and got[1][1] != got[3][1]  # malam: suara berganti tiap hari


def test_noon_posts_are_measured_and_tagged(db):
    assert metrics.FETCHERS["instagram_siang"] == metrics.FETCHERS["instagram"]
    assert metrics.FETCHERS["facebook_siang"] == metrics.FETCHERS["facebook"]
    assert "utm_source=facebook" in tracking.tag_caption("rutinvestasi.com", "facebook_siang", DAY.isoformat())


def test_facebook_evening_uses_video_when_enabled(db):
    fb = generator.pack_payloads(_pack())["facebook"]
    assert fb["format"] == "video"
    assert json.dumps(fb) and image.image_path(DAY.isoformat())
