"""Link di Facebook bisa diklik: postingan harian menautkan artikel hari yang sama."""
import pytest

from rmkt import pipeline
from rmkt.config import get_settings
from rmkt.content import image
from rmkt.db import DB

DAY = "2027-01-02"
URL = "https://rutinvestasi.com/blog/bunga-majemuk"


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    get_settings.cache_clear()
    d = DB(tmp_path / "t.db")
    image.save_brief(d, DAY, {"headline": "Judul", "alt_text": "Uang"})
    p = image.image_path(DAY)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"jpg")
    yield d
    get_settings.cache_clear()


def _publish(db, monkeypatch, caption="Mulai lebih awal. Kamu sudah?", article=URL, status="published") -> str:
    sent = []
    monkeypatch.setattr(pipeline, "FacebookClient", lambda db: type("C", (), {
        "publish_photo": lambda self, img, text: sent.append(text) or "p1"})())
    if article:
        aid = db.upsert_content(DAY, "article", "topik", {"title": "x"}, "approved", [])
        db.update_content(aid, status=status, external_id=article)
    cid = db.upsert_content(DAY, "facebook", "topik",
                            {"caption": caption, "hashtags": ["investasi"], "format": "image"}, "approved", [])
    pipeline.publish_one(db, db.content(cid))
    return sent[0]


def test_article_link_sits_between_caption_and_hashtags(db, monkeypatch):
    text = _publish(db, monkeypatch)
    assert text.startswith("Mulai lebih awal. Kamu sudah?\n\nBaca artikel lengkapnya: " + URL + "?utm_source=facebook")
    assert text.rstrip().endswith("#investasi")


@pytest.mark.parametrize("article, status", [(None, ""), (URL, "failed"), ("file:out/a.md", "published"), ("42", "published")])
def test_no_link_without_a_live_article(db, monkeypatch, article, status):
    assert "Baca artikel" not in _publish(db, monkeypatch, article=article, status=status)


def test_link_is_not_repeated(db, monkeypatch):
    assert _publish(db, monkeypatch, caption=f"Baca di {URL} ya").count(URL) == 1
