"""Link UTM, pengambilan metrik, skor topik, dan umpan balik ke AI."""
import json
from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

import pytest

from rmkt import metrics, pipeline, tracking
from rmkt.config import get_settings
from rmkt.db import DB


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("DASHBOARD_TOKEN", "t" * 32)
    get_settings.cache_clear()
    yield DB(get_settings().db_path)
    get_settings.cache_clear()


# ---------------- UTM ----------------

def _q(url: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


def test_tag_text_marks_only_own_site(db):
    text = "Catat di https://rutinvestasi.com. Atau baca rutinvestasi.com/blog/aset, bukan https://ojk.go.id."
    out = tracking.tag_text(text, "x", "harian-2026-11-30", "x_thread")
    urls = [w.rstrip(".,") for w in out.split() if "rutinvestasi.com" in w]
    assert len(urls) == 2
    assert _q(urls[0]) == {"utm_source": "x", "utm_medium": "social", "utm_campaign": "harian-2026-11-30",
                           "utm_content": "x_thread"}
    assert urlparse(urls[1]).path == "/blog/aset" and urls[1].startswith("https://")
    assert out.endswith("bukan https://ojk.go.id.")  # domain lain tidak disentuh
    assert "Catat di https://rutinvestasi.com/?" in out and ". Atau" in out  # titik tidak masuk URL


def test_tag_keeps_existing_utm_and_query(db):
    url = "https://rutinvestasi.com/daftar?ref=a&utm_source=lain"
    assert tracking.tag_text(url, "x", "c") == url
    tagged = tracking.tag_url("https://rutinvestasi.com/daftar?ref=a", "x", "c")
    assert _q(tagged)["ref"] == "a" and _q(tagged)["utm_source"] == "x"


def test_tag_disabled_and_email_untouched(db, monkeypatch):
    assert tracking.tag_text("halo@rutinvestasi.com", "x", "c") == "halo@rutinvestasi.com"
    monkeypatch.setenv("UTM_ENABLED", "false")
    get_settings.cache_clear()
    assert tracking.tag_text("https://rutinvestasi.com", "x", "c") == "https://rutinvestasi.com"


def test_threads_post_over_limit_left_untagged(db):
    long = "a" * 470 + " rutinvestasi.com"
    assert tracking.tag_posts([long], "threads", "2026-11-30", limit=500) == [long]
    assert "utm_source=threads" in tracking.tag_posts(["cek rutinvestasi.com"], "threads", "2026-11-30", 500)[0]


def test_reply_tagging_by_platform(db):
    assert "utm_medium=reply" in tracking.tag_reply("lihat rutinvestasi.com", "youtube", "comment")
    assert tracking.tag_reply("lihat rutinvestasi.com", "instagram", "comment") == "lihat rutinvestasi.com"


def test_publish_x_thread_sends_tagged_links(db, monkeypatch):
    sent = {}

    class FakeX:
        def __init__(self, db):
            pass

        def post_thread(self, posts, image=None):
            sent["posts"] = posts
            return ["111"]

    monkeypatch.setattr(pipeline, "XClient", FakeX)
    monkeypatch.setattr(pipeline, "_image_or_none", lambda db, day: None)
    cid = db.upsert_content("2026-11-30", "x_thread", "t", {"posts": ["a", "Follow ya. rutinvestasi.com"]},
                            "approved", [])
    assert pipeline.publish_one(db, db.content(cid)) == "111"
    assert sent["posts"][0] == "a"
    assert _q(sent["posts"][1].split()[-1])["utm_campaign"] == "harian-2026-11-30"
    # payload tersimpan tetap bersih (UTM hanya saat terbit)
    assert "utm_" not in db.content(cid)["payload"]


# ---------------- metrik ----------------

def _published(db, day, channel, topic, ext, payload=None):
    cid = db.upsert_content(day, channel, topic, payload or {"posts": [f"hook {topic}"]}, "published", [])
    db.update_content(cid, external_id=ext)
    return cid


def test_refresh_saves_metrics_and_keeps_last_good_numbers(db, monkeypatch):
    day = date.today().isoformat()
    cid = _published(db, day, "x_thread", "A", "111")
    db.save_token("x", {"access_token": "a"})
    calls = {"n": 0}

    def fake(db, ext):
        calls["n"] += 1
        if calls["n"] > 1:
            raise RuntimeError("rate limit")
        return {"views": 1000, "likes": 10, "comments": 2, "shares": 1, "saves": 3}

    monkeypatch.setitem(metrics.FETCHERS, "x_thread", ("x", fake))
    monkeypatch.setattr(pipeline, "today", lambda: date.today())
    assert metrics.refresh(db) == {"ok": 1, "failed": 0}
    assert metrics.refresh(db) == {"ok": 0, "failed": 1}
    row = [r for r in db.metrics_since(day) if r["id"] == cid][0]
    assert row["views"] == 1000 and row["likes"] == 10 and row["error"] == "rate limit" and row["measured_at"]


def test_refresh_skips_platform_not_logged_in(db, monkeypatch):
    _published(db, date.today().isoformat(), "youtube", "A", "vid")
    monkeypatch.setitem(metrics.FETCHERS, "youtube", ("youtube", lambda db, e: pytest.fail("tidak boleh dipanggil")))
    assert metrics.refresh(db) == {"ok": 0, "failed": 0}


def test_x_metrics_maps_public_metrics(db, monkeypatch):
    from rmkt.publish.x import XClient

    monkeypatch.setattr(XClient, "_req", lambda self, m, p, **kw: {"data": [{"public_metrics": {
        "impression_count": 500, "like_count": 7, "reply_count": 2, "retweet_count": 1, "quote_count": 1,
        "bookmark_count": 4}}]})
    assert metrics.x_metrics(db, "1") == {"views": 500, "likes": 7, "comments": 2, "shares": 2, "saves": 4}


def test_meta_insights_both_formats():
    data = {"data": [{"name": "views", "values": [{"value": 90}]}, {"name": "likes", "total_value": {"value": 5}}]}
    assert metrics._insights(data) == {"views": 90, "likes": 5}


def test_tiktok_without_public_id_is_reported():
    with pytest.raises(RuntimeError, match="id video publik"):
        metrics.tiktok_metrics(None, "v_pub_file~abc")


def _seed_scores(db, n_days):
    base = date.today()
    for i in range(n_days):
        day = (base - timedelta(days=i)).isoformat()
        for ch, mult in (("x_thread", 100), ("facebook", 1)):
            cid = _published(db, day, ch, f"Topik {i}", f"{ch}-{i}", {"posts": [f"Pembuka {i}"], "caption": "c"})
            db.save_metrics(cid, {"views": None if ch == "facebook" else 1000, "likes": (i + 1) * mult})


def test_topic_scores_are_relative_per_channel(db):
    _seed_scores(db, 5)
    scores = metrics.topic_scores(db.metrics_since((date.today() - timedelta(days=10)).isoformat()))
    assert [s["topic"] for s in scores] == ["Topik 4", "Topik 3", "Topik 2", "Topik 1", "Topik 0"]
    # X (angka besar) dan Facebook (angka kecil) berbobot sama: skor tengah = 1
    assert scores[2]["score"] == 1.0
    assert scores[0]["hooks"]["x_thread"] == "Pembuka 4"


def test_prompt_insight_needs_enough_data(db, monkeypatch):
    monkeypatch.setattr(pipeline, "today", lambda: date.today())
    _seed_scores(db, 3)
    assert metrics.prompt_insight(db) == ""
    _seed_scores(db, 6)
    text = metrics.prompt_insight(db)
    assert "Paling banyak direspons" in text and "Topik 5" in text and "jangan menyalin" in text
    monkeypatch.setenv("METRICS_FEEDBACK", "false")
    get_settings.cache_clear()
    assert metrics.prompt_insight(db) == ""


def test_prompt_insight_goes_into_generation_prompt():
    from rmkt.content.generator import build_prompt

    assert "CATATAN" in build_prompt("dasar", "t", "-", "CATATAN")
    assert "Catatan performa" not in build_prompt("dasar", "t", "-")


def test_performance_api(db, monkeypatch):
    from fastapi.testclient import TestClient

    from rmkt.web.api import create_app

    monkeypatch.setattr(pipeline, "today", lambda: date.today())
    _seed_scores(db, 4)
    _published(db, date.today().isoformat(), "article", "Artikel", "slug")
    c = TestClient(create_app(db))
    assert c.get("/api/performance").status_code == 401
    r = c.get("/api/performance?days=30", headers={"Authorization": "Bearer " + "t" * 32}).json()
    assert r["channels"]["x_thread"]["views"] == 4000 and r["channels"]["x_thread"]["has_views"]
    assert r["channels"]["facebook"]["has_views"] is False
    assert r["channels"]["article"]["measured"] == 0
    assert r["feedback_active"] is True and len(r["topics"]) == 4
    assert "payload" not in json.dumps(r["posts"][0])
