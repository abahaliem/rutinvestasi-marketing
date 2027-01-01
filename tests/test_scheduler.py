"""Peringatan job ke Telegram tidak boleh spam."""
import pytest

from rmkt import scheduler
from rmkt.db import DB
from rmkt.publish.oauth import NotLoggedIn


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(scheduler.telegram, "send", lambda text, *a, **k: out.append(text))
    return out


@pytest.fixture
def db(tmp_path):
    return DB(tmp_path / "t.db")


def _boom(exc):
    def fn(db):
        raise exc
    return fn


def test_not_logged_in_never_notifies(db, sent):
    job = scheduler._safe(db, "mentions", _boom(NotLoggedIn("X belum login. Klik Login di dashboard")), db)
    for _ in range(5):
        job()
    assert sent == []


def test_same_error_notified_once(db, sent):
    job = scheduler._safe(db, "metrics", _boom(RuntimeError("API 500")), db)
    for _ in range(5):
        job()
    assert len(sent) == 1 and "API 500" in sent[0]


def test_same_error_notified_again_after_a_day(db, sent, monkeypatch):
    job = scheduler._safe(db, "metrics", _boom(RuntimeError("API 500")), db)
    clock = iter([1000.0, 1000.0 + 3600, 1000.0 + scheduler.ALERT_REPEAT_SECONDS + 1])
    monkeypatch.setattr(scheduler, "_now", lambda: next(clock))
    job(); job(); job()
    assert len(sent) == 2


def test_different_error_notified(db, sent):
    errors = iter([RuntimeError("API 500"), RuntimeError("kuota habis")])

    def fn(db):
        raise next(errors)

    job = scheduler._safe(db, "metrics", fn, db)
    job(); job()
    assert len(sent) == 2


def test_recovery_resets_so_next_failure_notifies(db, sent):
    state = {"fail": True}

    def fn(db):
        if state["fail"]:
            raise RuntimeError("API 500")

    job = scheduler._safe(db, "metrics", fn, db)
    job()
    state["fail"] = False
    job()
    state["fail"] = True
    job()
    assert len(sent) == 2


def test_telegram_job_failure_not_sent_to_telegram(db, sent):
    job = scheduler._safe(db, "telegram", _boom(RuntimeError("Telegram getUpdates: koneksi gagal")), db)
    job()
    assert sent == []


def test_publish_not_logged_in_marks_failed_without_telegram(db, sent, monkeypatch):
    from rmkt import pipeline

    cid = db.upsert_content("2026-12-01", "x_thread", "t", {"posts": ["a", "b", "c"]}, "approved", [])

    def no_login(db, row):
        raise NotLoggedIn("X belum login. Klik Login di dashboard")

    monkeypatch.setattr(pipeline, "publish_one", no_login)
    monkeypatch.setattr(pipeline.telegram, "send", lambda text, *a, **k: sent.append(text))
    with pytest.raises(NotLoggedIn):
        pipeline.publish_row(db, db.content(cid))
    row = db.content(cid)
    assert row["status"] == "failed" and "belum login" in row["error"]
    assert sent == []


def test_publish_other_error_still_notified(db, sent, monkeypatch):
    from rmkt import pipeline

    cid = db.upsert_content("2026-12-01", "x_thread", "t", {"posts": ["a", "b", "c"]}, "approved", [])
    monkeypatch.setattr(pipeline, "publish_one", lambda db, row: (_ for _ in ()).throw(RuntimeError("API 503")))
    monkeypatch.setattr(pipeline.telegram, "send", lambda text, *a, **k: sent.append(text))
    with pytest.raises(RuntimeError):
        pipeline.publish_row(db, db.content(cid))
    assert len(sent) == 1 and "API 503" in sent[0]


# ---------------- job sosmed yang belum login tidak dijalankan ----------------

def _no_x_client(*a, **k):
    raise AssertionError("XClient tidak boleh dibuat bila X belum login")


def test_mentions_skipped_without_x_login(db, monkeypatch):
    from rmkt.leads import hunter

    monkeypatch.setattr(hunter, "XClient", _no_x_client)
    hunter.scan_mentions(db)


def test_x_lead_search_skipped_without_x_login(db, monkeypatch):
    from rmkt.leads import hunter

    monkeypatch.setenv("X_LEAD_SEARCH_ENABLED", "true")
    monkeypatch.setattr(hunter, "XClient", _no_x_client)
    hunter.scan_search(db)


@pytest.fixture
def video_on(db, monkeypatch):
    from rmkt.config import get_settings

    monkeypatch.setenv("VIDEO_ENABLED", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.parametrize("tokens, expected", [
    ([], {"article"}),
    (["x"], {"article", "x_thread"}),
    (["tiktok"], {"article", "tiktok"}),
    (["youtube"], {"article", "tiktok", "youtube"}),     # skrip video tetap dibuat untuk YouTube
    (["threads", "facebook"], {"article", "threads", "facebook", "tiktok"}),
])
def test_content_channels_follow_logins(db, video_on, tokens, expected):
    from rmkt.content import generator

    for t in tokens:
        db.save_token(t, {"access_token": "a"})
    assert set(generator.active_channels(db)) == expected


def test_publish_skips_channels_without_login(db, monkeypatch):
    from rmkt import pipeline

    day = "2026-12-01"
    a = db.upsert_content(day, "article", "t", {"title": "x"}, "approved", [])
    x = db.upsert_content(day, "x_thread", "t", {"posts": ["a"]}, "approved", [])
    tk = db.upsert_content(day, "tiktok", "t", {"hook": "h"}, "approved", [])
    called = []
    monkeypatch.setattr(pipeline, "publish_one", lambda db, row: called.append(row["channel"]) or "id1")
    monkeypatch.setattr(pipeline.telegram, "send", lambda *a, **k: None)
    pipeline.run_publish(db, pipeline.date.fromisoformat(day))
    assert called == ["article"]
    assert db.content(a)["status"] == "published"
    assert db.content(x)["status"] == "approved" and db.content(tk)["status"] == "approved"


# ---------------- AI hanya menulis untuk sosmed yang sudah login ----------------

def test_pack_model_without_social_login_is_article_only():
    from rmkt.content import generator

    assert set(generator.pack_model(["article"]).model_fields) == {"image", "article"}


def test_pack_model_follows_active_channels(db, video_on):
    from rmkt.content import generator

    db.save_token("youtube", {"access_token": "a"})
    model = generator.pack_model(generator.active_channels(db))
    assert set(model.model_fields) == {"image", "article", "tiktok", "youtube"}


def _fake_article_pack(model):
    import seo_sample
    from rmkt.content import generator

    data = {"image": generator.ImageBrief(photo_query="money", headline="Bingung total aset?",
                                          highlight="", alt_text="Uang di meja"),
            "article": generator.Article(**seo_sample.article()),
            "x_thread": ["Hook", "Isi 1", "Isi 2", "Follow untuk edukasi harian"]}
    return model(**{k: v for k, v in data.items() if k in model.model_fields})


def test_generate_without_social_login_asks_ai_for_article_only(db, monkeypatch):
    from datetime import date

    from rmkt.content import generator

    monkeypatch.setattr(generator.news, "fetch_news", lambda: [])
    calls = []

    def fake(system, prompt, output, **kw):
        calls.append((output, prompt))
        return _fake_article_pack(output)

    monkeypatch.setattr(generator.llm, "generate", fake)
    ids = generator.generate_daily(db, date(2026, 12, 1))
    assert set(calls[0][0].model_fields) == {"image", "article"}
    assert "thread" not in calls[0][1].lower() and "tiktok" not in calls[0][1].lower()
    assert [db.content(i)["channel"] for i in ids] == ["article"]


def test_generate_with_x_login_includes_x_thread(db, monkeypatch):
    from datetime import date

    from rmkt.content import generator

    db.save_token("x", {"access_token": "a"})
    monkeypatch.setattr(generator.news, "fetch_news", lambda: [])
    seen = []
    monkeypatch.setattr(generator.llm, "generate",
                        lambda s, p, output, **k: seen.append(output) or _fake_article_pack(output))
    ids = generator.generate_daily(db, date(2026, 12, 1))
    assert set(seen[0].model_fields) == {"image", "article", "x_thread"}
    assert sorted(db.content(i)["channel"] for i in ids) == ["article", "x_thread"]


# ---------------- artikel terbit pagi, sosmed malam ----------------

def test_article_publish_default_is_morning():
    from rmkt.config import Settings

    s = Settings(_env_file=None)
    assert s.article_publish_at == "07:00" and s.content_publish_at == "19:00"


def _approved_day(db, day="2026-12-01"):
    db.upsert_content(day, "article", "t", {"title": "x"}, "approved", [])
    db.upsert_content(day, "x_thread", "t", {"posts": ["a"]}, "approved", [])
    db.save_token("x", {"access_token": "a"})


def test_publish_articles_only(db, monkeypatch):
    from rmkt import pipeline

    _approved_day(db)
    called = []
    monkeypatch.setattr(pipeline, "publish_one", lambda db, row: called.append(row["channel"]) or "id")
    monkeypatch.setattr(pipeline.telegram, "send", lambda *a, **k: None)
    pipeline.run_publish(db, pipeline.date(2026, 12, 1), channels=pipeline.ARTICLE_CHANNELS)
    assert called == ["article"]


def test_publish_social_only(db, monkeypatch):
    from rmkt import pipeline

    _approved_day(db)
    called = []
    monkeypatch.setattr(pipeline, "publish_one", lambda db, row: called.append(row["channel"]) or "id")
    monkeypatch.setattr(pipeline.telegram, "send", lambda *a, **k: None)
    pipeline.run_publish(db, pipeline.date(2026, 12, 1), channels=pipeline.SOCIAL_CHANNELS)
    assert called == ["x_thread"]


@pytest.mark.parametrize("channel, expected", [("article", "07:00"), ("x_thread", "19:00"), ("youtube", "19:00")])
def test_publish_time_per_channel(channel, expected):
    from rmkt import pipeline

    assert pipeline.publish_time(channel) == expected


def test_approval_after_article_time_publishes_only_that_article(db, monkeypatch):
    from datetime import datetime

    from rmkt import pipeline

    _approved_day(db)
    cid = db.upsert_content("2026-12-01", "article", "t", {"title": "x"}, "blocked", [])
    tz = pipeline.get_settings().tz

    class Clock(datetime):
        @classmethod
        def now(cls, tz_=None):
            return datetime(2026, 12, 1, 8, 0, tzinfo=tz)

    monkeypatch.setattr(pipeline, "datetime", Clock)
    called = []
    monkeypatch.setattr(pipeline, "publish_one", lambda db, row: called.append(row["channel"]) or "id")
    monkeypatch.setattr(pipeline.telegram, "send", lambda *a, **k: None)
    msg = pipeline.content_callback(db)("ok", cid)
    assert called == ["article"] and "diterbitkan" in msg


def test_approval_before_social_time_waits(db, monkeypatch):
    from datetime import datetime

    from rmkt import pipeline

    cid = db.upsert_content("2026-12-01", "x_thread", "t", {"posts": ["a"]}, "blocked", [])
    tz = pipeline.get_settings().tz

    class Clock(datetime):
        @classmethod
        def now(cls, tz_=None):
            return datetime(2026, 12, 1, 8, 0, tzinfo=tz)

    monkeypatch.setattr(pipeline, "datetime", Clock)
    monkeypatch.setattr(pipeline, "publish_one", lambda db, row: pytest.fail("belum jamnya"))
    assert "19:00" in pipeline.content_callback(db)("ok", cid)
