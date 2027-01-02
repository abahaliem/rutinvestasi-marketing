"""Gambar harian di Instagram dan Facebook pagi hari, di luar dua video."""
import pytest
from test_core import _pack
from test_video_siang import DAY, SCRIPT, _ai, _generate, _login, db  # noqa: F401

from rmkt import metrics, pipeline, tracking
from rmkt.config import get_settings
from rmkt.content import generator
from rmkt.leads import comments

PAGI = {"instagram_pagi", "facebook_pagi"}
COPY = {"caption": "Simpan dulu hitungannya", "hashtags": ["investasi"]}


def test_morning_image_shares_the_daily_call_and_topic(db, monkeypatch):  # noqa: F811
    _login(db, "instagram", "facebook")
    calls = _ai(monkeypatch, instagram_pagi=COPY, facebook_pagi=COPY)
    rows = _generate(db)
    assert PAGI <= set(calls[0][1].model_fields) and PAGI <= set(rows)
    assert {rows[c]["topic"] for c in PAGI} == {rows["article"]["topic"]}
    assert not PAGI & set(_generate(db, morning=False))


def test_morning_image_only_with_video_and_login(db, monkeypatch):  # noqa: F811
    _login(db, "facebook")
    assert generator.morning_channels(db) == ["facebook_pagi"]
    monkeypatch.setenv("VIDEO_ENABLED", "false")  # tanpa video, gambar harian sudah terbit malam
    get_settings.cache_clear()
    assert generator.morning_channels(db) == []


def test_morning_slot_time_and_checks():
    assert pipeline.publish_time("instagram_pagi") == pipeline.publish_time("facebook_pagi") == "07:30"
    assert not PAGI & pipeline.SOCIAL_CHANNELS and PAGI == pipeline.MORNING_IMAGE_CHANNELS
    for ch in PAGI:
        assert generator.check_channel(ch, {"caption": "", "hashtags": []})
        assert metrics.FETCHERS[ch] == metrics.FETCHERS[ch.removesuffix("_pagi")]
        assert ch in comments.WATCHED_CHANNELS
    assert "utm_source=facebook" in tracking.tag_caption("rutinvestasi.com", "facebook_pagi", "2027-01-05")


def _fake(monkeypatch):
    sent = []

    class Client:
        def __init__(self, db):
            pass

        def publish_photo(self, img, caption, alt=""):
            sent.append((img if isinstance(img, str) else "file", caption))
            return "f1"

    monkeypatch.setattr(pipeline, "InstagramClient", Client)
    monkeypatch.setattr(pipeline, "FacebookClient", Client)
    monkeypatch.setattr(pipeline, "_image_or_none", lambda db, day: {"path": "x", "alt": ""})
    monkeypatch.setattr(pipeline, "ensure_portrait", lambda db, day: "p")
    monkeypatch.setattr(pipeline, "public_url", lambda db, day, portrait=False: f"https://x/{portrait}.jpg")
    monkeypatch.setattr(pipeline, "ensure_video", lambda *a: (_ for _ in ()).throw(RuntimeError("render gagal")))
    return sent


def _row(db, ch, status="approved", **extra):
    return db.content(db.upsert_content(DAY.isoformat(), ch, "t", {**COPY, **extra}, status, []))


def test_morning_post_uses_daily_image_and_links_article(db, monkeypatch):  # noqa: F811
    sent = _fake(monkeypatch)
    db.update_content(_row(db, "article")["id"], status="published", external_id="https://rutinvestasi.com/blog/a")
    for ch in ("instagram_pagi", "facebook_pagi"):
        pipeline.publish_one(db, _row(db, ch))
    assert sent[0][0] == "https://x/True.jpg" and "blog/a" not in sent[0][1]
    assert sent[1][0] == "file" and "blog/a" in sent[1][1]


@pytest.mark.parametrize("ch", ["instagram", "facebook"])
def test_same_image_is_not_posted_twice_when_evening_video_fails(db, monkeypatch, ch):  # noqa: F811
    sent = _fake(monkeypatch)
    _row(db, f"{ch}_pagi", "published")
    with pytest.raises(RuntimeError, match="render gagal"):
        pipeline.publish_one(db, _row(db, ch, format="video"))
    assert not sent
    _row(db, f"{ch}_pagi", "failed")
    pipeline.publish_one(db, _row(db, ch, format="video"))
    assert len(sent) == 1
