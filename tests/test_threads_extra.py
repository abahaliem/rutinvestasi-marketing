"""Dua postingan pendek tambahan di Threads (pagi dan siang), di luar postingan utama malam."""
import json
from datetime import date, datetime, timedelta

import pytest

from rmkt import metrics, pipeline, scheduler, tracking
from rmkt.config import Settings, get_settings
from rmkt.content import generator, topics
from rmkt.db import DB
from rmkt.leads import comments
from rmkt.publish import meta

DAY = date(2027, 1, 5)
PAGI = "Harga kopi naik pelan-pelan, gaji tidak ikut. Kamu lebih dulu potong jajan atau langganan?"
SIANG = "Bunga turun terdengar kabar baik, tapi tidak untuk semua orang. Kamu lebih banyak menabung atau mencicil?"


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    get_settings.cache_clear()
    d = DB(get_settings().db_path)
    d.save_token("threads", {"access_token": "a", "username": "rutinvestasi", "expires_at": 9_999_999_999})
    monkeypatch.setattr(generator.news, "fetch_news", lambda: [])
    monkeypatch.setattr(pipeline.telegram, "send", lambda *a, **k: None)
    yield d
    get_settings.cache_clear()


def _ai(monkeypatch, *answers):
    """Jawaban AI berurutan; mengembalikan daftar (schema, prompt) yang diterima."""
    calls, it = [], iter(answers)

    def fake(system, prompt, output, **kw):
        calls.append((output, prompt))
        a = next(it)
        if isinstance(a, Exception):
            raise a
        return output(**{k: v for k, v in a.items() if k in output.model_fields})
    monkeypatch.setattr(generator.llm, "generate", fake)
    return calls


def _rows(db, ids):
    return {db.content(i)["channel"]: db.content(i) for i in ids}


BOTH = {"threads_pagi": PAGI, "threads_siang": SIANG}


# ---------------- pembuatan ----------------

def test_two_posts_from_one_ai_call_with_different_topics(db, monkeypatch):
    calls = _ai(monkeypatch, BOTH)
    rows = _rows(db, generator.generate_threads_extra(db, DAY))
    assert len(calls) == 1 and set(rows) == {"threads_pagi", "threads_siang"}
    assert json.loads(rows["threads_pagi"]["payload"]) == {"posts": [PAGI]}
    assert {r["status"] for r in rows.values()} == {"approved"}
    assert rows["threads_pagi"]["topic"] != rows["threads_siang"]["topic"]


def test_both_slots_use_different_hot_news(db, monkeypatch):
    from rmkt.content.news import NewsItem
    from rmkt.content.trends import Trend
    item = lambda n: NewsItem(title=f"berita {n}", summary="", link=f"https://a.id/{n}", source="CNBC")  # noqa: E731
    monkeypatch.setattr(generator.trends, "fetch_trends", lambda: [Trend("t1", 9, [item(1)]), Trend("t2", 5, [item(2)])])
    monkeypatch.setattr(generator.news, "fetch_news", lambda: [item(0), item(1), item(3)])
    db.upsert_content(DAY.isoformat(), "article", "topik artikel", {"source_urls": ["https://a.id/0"]}, "approved", [])
    offered = []

    def choose(trends, market, used):
        links = [n.link for t in trends for n in t.news] + [n.link for n in market]
        offered.append(links)
        return f"Pelajaran dari {links[0]}", "fakta", links[:1]
    monkeypatch.setattr(generator.trends, "choose_topic", choose)
    _ai(monkeypatch, BOTH)
    rows = _rows(db, generator.generate_threads_extra(db, DAY))
    assert offered == [["https://a.id/1", "https://a.id/2", "https://a.id/1", "https://a.id/3"],
                       ["https://a.id/2", "https://a.id/3"]]
    assert rows["threads_pagi"]["topic"].endswith("/1") and rows["threads_siang"]["topic"].endswith("/2")


def test_morning_falls_back_to_calendar(db, monkeypatch):
    monkeypatch.setattr(generator.trends, "choose_topic", lambda *a: None)
    _ai(monkeypatch, BOTH)
    rows = _rows(db, generator.generate_threads_extra(db, DAY))
    assert rows["threads_pagi"]["topic"] in {t for _, t in topics.all_topics()}


def test_noon_uses_hot_news_when_available(db, monkeypatch):
    seen = {}

    def choose(trends, market, used):
        seen["used"] = used
        return "Pelajaran dari suku bunga", "- [CNBC] BI pangkas bunga", ["https://cnbc.id/a"]
    monkeypatch.setattr(generator.trends, "choose_topic", choose)
    db.mark_topic("topik artikel")
    db.upsert_content((DAY - timedelta(days=1)).isoformat(), "threads_siang", "berita kemarin", {"posts": ["a"]},
                      "published", [])
    calls = _ai(monkeypatch, BOTH)
    rows = _rows(db, generator.generate_threads_extra(db, DAY))
    assert rows["threads_siang"]["topic"] == "Pelajaran dari suku bunga"
    assert "BI pangkas bunga" in calls[0][1]
    assert {"topik artikel", "berita kemarin"} <= seen["used"]


def test_extra_posts_never_use_up_article_topics(db, monkeypatch):
    monkeypatch.setattr(generator.trends, "choose_topic", lambda *a: ("tren", "fakta", ["https://a.id"]))
    _ai(monkeypatch, BOTH)
    generator.generate_threads_extra(db, DAY)
    assert db.used_topics() == set()


def test_bad_post_is_rewritten_alone(db, monkeypatch):
    calls = _ai(monkeypatch, {**BOTH, "threads_siang": "Modal 10 juta pasti untung?"}, {"threads_siang": SIANG})
    rows = _rows(db, generator.generate_threads_extra(db, DAY))
    assert set(calls[1][0].model_fields) == {"threads_siang"}
    assert {r["status"] for r in rows.values()} == {"approved"}


def test_unsafe_post_stays_blocked_but_style_does_not_block(db, monkeypatch):
    bad = {"threads_pagi": "Ada yang pernah bingung?", "threads_siang": "Modal 10 juta pasti untung?"}
    _ai(monkeypatch, bad, bad)
    rows = _rows(db, generator.generate_threads_extra(db, DAY))
    assert rows["threads_pagi"]["status"] == "approved" and rows["threads_siang"]["status"] == "blocked"


def test_failed_rewrite_keeps_first_version(db, monkeypatch):
    _ai(monkeypatch, {**BOTH, "threads_siang": "Modal 10 juta?"}, RuntimeError("401"))
    rows = _rows(db, generator.generate_threads_extra(db, DAY))
    assert rows["threads_pagi"]["status"] == "approved" and rows["threads_siang"]["status"] == "blocked"


def test_only_requested_slots(db, monkeypatch):
    calls = _ai(monkeypatch, BOTH)
    assert set(_rows(db, generator.generate_threads_extra(db, DAY, ["threads_siang"]))) == {"threads_siang"}
    assert set(calls[0][0].model_fields) == {"threads_siang"}


def test_evergreen_topics_rotate_without_early_repeat():
    n = len(topics.all_topics())
    got = [topics.evergreen_topic(DAY + timedelta(days=i), set()) for i in range(n)]
    assert len(set(got)) == n
    assert topics.evergreen_topic(DAY, {got[0]}) != got[0]


# ---------------- kapan dibuat ----------------

def _at(h, m, day=DAY):
    return datetime(day.year, day.month, day.day, h, m, tzinfo=get_settings().tz)


def test_slots_need_login_and_future_time(db):
    assert pipeline.threads_slots(db, DAY, _at(5, 30)) == ["threads_pagi", "threads_siang"]
    assert pipeline.threads_slots(db, DAY, _at(8, 0)) == ["threads_siang"]
    assert pipeline.threads_slots(db, DAY, _at(13, 0)) == []
    db.delete_token("threads")
    assert pipeline.threads_slots(db, DAY, _at(5, 30)) == []


def test_published_slot_is_not_generated_again(db):
    db.upsert_content(DAY.isoformat(), "threads_siang", "t", {"posts": ["a"]}, "published", [])
    assert pipeline.threads_slots(db, DAY, _at(5, 30)) == ["threads_pagi"]


def test_can_be_switched_off(db, monkeypatch):
    monkeypatch.setenv("THREADS_EXTRA_POSTS", "false")
    get_settings.cache_clear()
    assert pipeline.threads_slots(db, DAY, _at(5, 30)) == []


def test_extra_failure_does_not_fail_daily_content(db, monkeypatch):
    cid = db.upsert_content(DAY.isoformat(), "article", "t", {"title": "x"}, "approved", [])
    monkeypatch.setattr(pipeline, "generate_daily", lambda db_, day, **k: [cid])
    monkeypatch.setattr(pipeline, "threads_slots", lambda *a: ["threads_pagi"])

    def boom(*a):
        raise RuntimeError("AI mati")
    monkeypatch.setattr(pipeline, "generate_threads_extra", boom)
    pipeline.run_generate(db, DAY)


# ---------------- penerbitan ----------------

def test_default_times():
    s = Settings(_env_file=None)
    assert (s.threads_morning_at, s.threads_noon_at, s.threads_extra_posts) == ("07:30", "12:00", True)
    assert pipeline.publish_time("threads_pagi") == "07:30"
    assert pipeline.publish_time("threads_siang") == "12:00"
    assert pipeline.publish_time("threads") == "19:00"


def test_evening_job_leaves_extra_slots_alone():
    assert not {"threads_pagi", "threads_siang"} & pipeline.SOCIAL_CHANNELS
    assert "threads" in pipeline.SOCIAL_CHANNELS


def test_scheduler_has_one_job_per_slot(db, monkeypatch):
    jobs = {}

    class Fake:
        def __init__(self, **kw): ...
        def add_job(self, fn, trigger, id, **kw): jobs[id] = (fn, str(trigger))
        def start(self): ...
    monkeypatch.setattr(scheduler, "BlockingScheduler", Fake)
    monkeypatch.setattr(scheduler, "DB", lambda p: db)
    monkeypatch.setattr(scheduler.telegram, "send", lambda *a, **k: None)
    published = []
    monkeypatch.setattr(scheduler.pipeline, "run_publish", lambda d, *, channels: published.append(set(channels)))
    scheduler.main()
    assert "hour='7', minute='30'" in jobs["publish_threads_pagi"][1]
    assert "hour='12', minute='0'" in jobs["publish_threads_siang"][1]
    jobs["publish_threads_pagi"][0]()
    jobs["publish_threads_siang"][0]()
    assert published == [{"threads_pagi"}, {"threads_siang"}]


def test_extra_post_is_text_only_with_topic(db, monkeypatch):
    sent = []
    monkeypatch.setattr(meta.ThreadsClient, "_post", lambda self, p, d: sent.append((p, dict(d))) or {"id": "7"})
    monkeypatch.setattr(meta.time, "sleep", lambda s: None)
    monkeypatch.setattr(pipeline, "_image_or_none", lambda *a: pytest.fail("tanpa gambar"))
    cid = db.upsert_content(DAY.isoformat(), "threads_pagi", "Salah kaprah: emas selalu naik", {"posts": [PAGI]},
                            "approved", [])
    assert pipeline.publish_one(db, db.content(cid)) == "7"
    assert sent[0][1]["media_type"] == "TEXT" and sent[0][1]["topic_tag"] == "Emas"


def test_links_are_tagged_per_slot(db):
    out = tracking.tag_posts(["cek rutinvestasi.com"], "threads_siang", "2027-01-05", 500)[0]
    assert "utm_source=threads" in out and "utm_content=threads_siang" in out


# ---------------- setelah terbit ----------------

def test_comments_and_metrics_cover_extra_posts(db, monkeypatch):
    for ch in ("threads_pagi", "threads_siang"):
        cid = db.upsert_content(pipeline.today().isoformat(), ch, ch, {"posts": ["a"]}, "published", [])
        db.update_content(cid, external_id=f"id-{ch}")
        assert metrics.FETCHERS[ch][0] == "threads"
    read = []
    monkeypatch.setitem(comments.SOURCES, "threads", ("threads", lambda d, i: read.append(i) or [], None, 480))
    comments.scan_comments(db)
    assert sorted(read) == ["id-threads_pagi", "id-threads_siang"]


def test_topics_of_the_same_day_are_scored_separately(db):
    day = pipeline.today().isoformat()
    for ch, topic, views in (("threads", "utama", 3), ("threads_siang", "berita", 40)):
        cid = db.upsert_content(day, ch, topic, {"posts": [f"pembuka {topic}"]}, "published", [])
        db.save_metrics(cid, {"views": views, "likes": 1, "comments": 0, "shares": 0, "saves": 0})
    scores = {s["topic"]: s for s in metrics.topic_scores(db.metrics_since(day))}
    assert scores["utama"]["views"] == 3 and scores["berita"]["views"] == 40
    assert scores["berita"]["hooks"] == {"threads_siang": "pembuka berita"}


def test_feedback_still_needs_four_days(db):
    for i in range(2):
        day = (pipeline.today() - timedelta(days=i)).isoformat()
        for ch in ("threads", "threads_pagi", "threads_siang"):
            cid = db.upsert_content(day, ch, f"{ch}{i}", {"posts": ["a"]}, "published", [])
            db.save_metrics(cid, {"views": 9, "likes": 1, "comments": 0, "shares": 0, "saves": 0})
    assert metrics.prompt_insight(db) == ""


def test_dashboard_edit_checks_extra_post(db, monkeypatch):
    issues = generator.check_channel("threads_pagi", {"posts": ["Modal 10 juta"]})
    assert issues and generator.check_channel("threads_siang", {"posts": [SIANG]}) == []


def test_noon_fallback_is_not_tomorrows_morning_topic(db, monkeypatch):
    _ai(monkeypatch, BOTH, BOTH)
    today = _rows(db, generator.generate_threads_extra(db, DAY))
    tomorrow = _rows(db, generator.generate_threads_extra(db, DAY + timedelta(days=1)))
    assert today["threads_siang"]["topic"] != tomorrow["threads_pagi"]["topic"]


def test_article_link_instruction_is_dropped(db, monkeypatch):
    monkeypatch.setattr(generator.trends, "choose_topic", lambda *a: (
        "tren", "- [CNBC] BI pangkas bunga\nTautkan minimal 1 berita di atas di artikel", ["https://a.id"]))
    calls = _ai(monkeypatch, BOTH)
    generator.generate_threads_extra(db, DAY)
    assert "BI pangkas bunga" in calls[0][1] and "Tautkan" not in calls[0][1]
