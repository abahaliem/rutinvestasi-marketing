"""Video bisa dimatikan (VIDEO_ENABLED): Instagram dan Facebook memakai gambar harian, tanpa skrip video."""
import httpx
import pytest
import seo_sample

from rmkt import pipeline
from rmkt.content import generator, image
from rmkt.db import DB
from rmkt.publish import meta

DAY = "2027-01-02"


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("DASHBOARD_PUBLIC_URL", "https://mkt.contoh.com")
    monkeypatch.delenv("VIDEO_ENABLED", raising=False)
    _reset()
    yield DB(tmp_path / "t.db")
    _reset()


def _reset():
    from rmkt.config import get_settings
    get_settings.cache_clear()


def _login(db, *platforms):
    for p in platforms:
        db.save_token(p, {"access_token": "tok", "user_id": "ig1", "page_id": "pg1"})


def _with_image(db):
    image.save_brief(db, DAY, {"headline": "Judul", "alt_text": "Uang di meja"})
    p = image.image_path(DAY)
    p.parent.mkdir(parents=True, exist_ok=True)
    for portrait in (False, True):
        image.image_path(DAY, portrait).write_bytes(b"jpg")


def _row(db, channel, **payload):
    cid = db.upsert_content(DAY, channel, "topik", {"caption": "Catat dulu", "hashtags": ["investasi"], **payload},
                            "approved", [])
    return db.content(cid)


def test_video_off_by_default_skips_script_and_video_only_channels(db):
    _login(db, "instagram", "facebook", "tiktok", "youtube")
    assert set(generator.active_channels(db)) == {"article", "instagram", "facebook"}


def test_video_on_keeps_script_for_instagram(db, monkeypatch):
    monkeypatch.setenv("VIDEO_ENABLED", "true")
    _reset()
    _login(db, "instagram")
    assert set(generator.active_channels(db)) == {"article", "tiktok", "instagram"}


@pytest.mark.parametrize("enabled, expected", [("false", "image"), ("true", "video")])
def test_instagram_format_follows_setting(db, monkeypatch, enabled, expected):
    monkeypatch.setenv("VIDEO_ENABLED", enabled)
    _reset()
    model = generator.pack_model(["instagram"])
    copy = generator.VideoCopy(caption="Simpan dulu", hashtags=["investasi"])
    pack = model.model_construct(instagram=copy, article=generator.Article(**seo_sample.article()))
    assert generator.pack_payloads(pack)["instagram"]["format"] == expected


def test_instagram_publishes_daily_image(db, monkeypatch):
    _login(db, "instagram")
    _with_image(db)
    sent = {}

    class Fake:
        def __init__(self, db):
            pass

        def publish_photo(self, image_url, caption, alt=""):
            sent.update(url=image_url, caption=caption, alt=alt)
            return "media1"

    monkeypatch.setattr(pipeline, "InstagramClient", Fake)
    monkeypatch.setattr(pipeline, "render_video", lambda *a: pytest.fail("video tidak boleh dirender"))
    assert pipeline.publish_one(db, _row(db, "instagram", format="image")) == "media1"
    assert sent == {"url": image.public_url(db, DAY, portrait=True), "caption": "Catat dulu #investasi", "alt": "Uang di meja"}


@pytest.mark.parametrize("channel", ["instagram", "facebook"])
def test_missing_image_fails_clearly_instead_of_rendering_video(db, monkeypatch, channel):
    _login(db, channel)
    monkeypatch.setattr(pipeline, "ensure_video", lambda *a: pytest.fail("video tidak boleh dipakai"))
    with pytest.raises(RuntimeError, match="gambar"):
        pipeline.publish_one(db, _row(db, channel, format="image"))


def test_instagram_client_waits_until_image_is_ready(db, monkeypatch):
    _login(db, "instagram")
    posts, states = [], iter(["IN_PROGRESS", "FINISHED"])

    def post(url, **kw):
        posts.append((url.rsplit("/", 1)[1], kw["data"]))
        return httpx.Response(200, json={"id": "c1" if url.endswith("/media") else "m1"})

    monkeypatch.setattr(meta.httpx, "post", post)
    monkeypatch.setattr(meta.httpx, "get", lambda url, **kw: httpx.Response(200, json={"status_code": next(states)}))
    monkeypatch.setattr(meta.time, "sleep", lambda s: None)
    monkeypatch.setattr(meta, "instagram_token", lambda db: {"access_token": "tok", "user_id": "ig1"})
    assert meta.InstagramClient(db).publish_photo("https://x/a.jpg", "Halo", alt="Uang") == "m1"
    assert posts == [("media", {"image_url": "https://x/a.jpg", "caption": "Halo", "alt_text": "Uang"}),
                     ("media_publish", {"creation_id": "c1"})]
    assert next(states, None) is None


def test_prompt_does_not_promise_a_video():
    assert "Video yang sama" not in generator.SYSTEM
    assert "Reels" not in generator.ContentPack.model_fields["instagram"].description
