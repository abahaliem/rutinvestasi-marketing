"""Jangkauan Threads: metrik tanpa balasan sendiri, topik di post pertama, format yang bervariasi."""
from datetime import date, timedelta

import pytest

from rmkt import metrics, pipeline
from rmkt.config import get_settings
from rmkt.content import generator
from rmkt.db import DB
from rmkt.publish import meta


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    get_settings.cache_clear()
    d = DB(get_settings().db_path)
    d.save_token("threads", {"access_token": "a", "username": "rutinvestasi", "expires_at": 9_999_999_999})
    yield d
    get_settings.cache_clear()


class _Resp:
    status_code = 200
    text = ""

    def __init__(self, data):
        self._data = data

    def json(self):
        return self._data


# ---------------- metrik ----------------

def _fake_threads(monkeypatch, replies: int, pages: list[list[dict]]):
    def get(url, params=None, **kw):
        if url.endswith("/insights"):
            return _Resp({"data": [{"name": "views", "values": [{"value": 9}]},
                                   {"name": "replies", "values": [{"value": replies}]}]})
        i = int((params or {}).get("after") or 0)
        nxt = {"paging": {"cursors": {"after": str(i + 1)}, "next": "u"}} if i + 1 < len(pages) else {}
        return _Resp({"data": pages[i], **nxt})
    monkeypatch.setattr(metrics.httpx, "get", get)


OWN = {"id": "1", "username": "rutinvestasi", "is_reply_owned_by_me": True}
OTHER = {"id": "2", "username": "ani", "is_reply_owned_by_me": False}


def test_own_thread_posts_are_not_comments(db, monkeypatch):
    _fake_threads(monkeypatch, 5, [[OWN] * 5])
    m = metrics.threads_metrics(db, "p1")
    assert m["comments"] == 0 and m["views"] == 9


def test_comments_from_others_counted_across_pages(db, monkeypatch):
    _fake_threads(monkeypatch, 5, [[OWN, OWN, OTHER], [OTHER, OWN]])
    assert metrics.threads_metrics(db, "p1")["comments"] == 2


def _measured(db, day, topic, views, likes=0):
    cid = db.upsert_content(day, "threads", topic, {"posts": [f"pembuka {topic}"]}, "published", [])
    db.save_metrics(cid, {"views": views, "likes": likes, "comments": 0, "shares": 0, "saves": 0})


def test_insight_never_calls_unseen_topic_best(db):
    start = pipeline.today() - timedelta(days=6)
    for i in range(6):
        _measured(db, (start + timedelta(days=i)).isoformat(), f"sepi{i}", 0)
    _measured(db, pipeline.today().isoformat(), "ramai", 27, likes=2)
    best = metrics.prompt_insight(db).split("Paling sedikit")[0]
    assert "ramai" in best and "sepi" not in best


def test_insight_empty_when_nobody_saw_anything(db):
    for i in range(6):
        _measured(db, (pipeline.today() - timedelta(days=i)).isoformat(), f"sepi{i}", 0)
    assert metrics.prompt_insight(db) == ""


# ---------------- topik ----------------

@pytest.mark.parametrize("topic,tag", [
    ("Salah kaprah: reksa dana pasti aman", "Reksa Dana"),
    ("Apa itu SBN ritel (ORI, SR, SBR, ST) dan bedanya", "Obligasi"),
    ("Salah kaprah: emas selalu naik", "Emas"),
    ("Apa itu dividen dan kapan dibagikan", "Saham"),
    ("Kesalahan mencatat investasi di Excel yang sering terjadi", "Investasi"),
    ("Cara mengenali pinjaman online ilegal", "Keuangan Pribadi"),
    ("Apa itu diversifikasi dan kenapa jangan taruh semua di satu tempat", "Investasi"),
    ("Profil risiko: konservatif, moderat, agresif", "Investasi"),
    ("Pelajaran hidup hemat bagi pensiunan Pemasok", "Keuangan Pribadi"),  # "emas" di dalam kata lain
])
def test_topic_tag_follows_subject(topic, tag):
    assert generator.threads_topic(topic) == tag


def test_topic_tag_only_on_first_post(db, monkeypatch):
    sent = []

    def fake_post(self, path, data):
        sent.append((path, data))
        return {"id": str(len(sent))}
    monkeypatch.setattr(meta.ThreadsClient, "_post", fake_post)
    monkeypatch.setattr(meta.time, "sleep", lambda s: None)
    cid = db.upsert_content("2026-12-31", "threads", "Salah kaprah: emas selalu naik",
                            {"posts": ["satu", "dua"]}, "approved", [])
    pipeline.publish_one(db, db.content(cid))
    made = [d for p, d in sent if p == "/me/threads"]
    assert made[0]["topic_tag"] == "Emas" and "topic_tag" not in made[1]


# ---------------- format ----------------

def test_short_days_cover_both_trend_and_calendar_days():
    days = [date(2027, 1, 1) + timedelta(days=i) for i in range(8)]
    short = [d for d in days if generator.is_short_threads_day(d)]
    assert len(short) == 4
    assert {generator.is_trend_day(d) for d in short} == {True, False}
    assert {generator.is_trend_day(d) for d in days if d not in short} == {True, False}


def test_brief_varies_opening_from_day_to_day():
    briefs = [generator.threads_brief(date(2027, 1, 1) + timedelta(days=i)) for i in range(20)]
    assert all(a != b for a, b in zip(briefs, briefs[1:]))
    assert len(set(briefs)) >= 5


@pytest.mark.parametrize("opening", [
    "Ada yang pernah beli saham lalu bingung?", "Pernah nggak sih kamu panik?",
    "Saldo turun. Tenang, banyak yang begitu.", "Panik? Tenang, kamu tidak sendirian.",
])
def test_worn_out_openings_are_rejected(opening):
    assert generator.check_threads_style([opening, "b", "c"], short=False)


def test_short_day_needs_exactly_one_short_post():
    ok = "Gaji naik, tabungan tetap segitu. Yang naik duluan di kamu apa: makan atau cicilan?"
    assert generator.check_threads_style([ok], short=True) == []
    assert generator.check_threads_style([ok, "lanjut"], short=True)
    assert generator.check_threads_style(["x" * 301 + "?"], short=True)
    assert generator.check_threads_style(["Gaji naik, tabungan tetap."], short=True)  # tanpa pertanyaan


def test_thread_day_rejects_single_post():
    assert generator.check_threads_style(["Satu saja?"], short=False)
    assert generator.check_threads_style(["Angka hijau belum tentu untung.", "b", "c"], short=False) == []


def _generate(db, monkeypatch, repaired: str):
    from test_token_saving import _as, _pack
    calls = []

    def fake(system, prompt, output, **kw):
        calls.append((output, prompt))
        if "article" in output.model_fields:
            pack = _pack()
            pack.threads = ["Ada yang pernah bingung?", "Isi.", "Kamu catat di mana?"]
            return _as(output, pack)
        return output(threads=[repaired, "Isi.", "Kamu catat di mana?"])
    monkeypatch.setattr(generator.news, "fetch_news", lambda: [])
    monkeypatch.setattr(generator.llm, "generate", fake)
    day = next(d for d in (date(2027, 1, 1) + timedelta(days=i) for i in range(4))
               if not generator.is_short_threads_day(d) and not generator.is_trend_day(d))
    rows = [db.content(i) for i in generator.generate_daily(db, day)]
    return day, calls, next(r for r in rows if r["channel"] == "threads")


def test_daily_prompt_carries_brief_and_worn_opening_is_rewritten(db, monkeypatch):
    day, calls, row = _generate(db, monkeypatch, "Angka hijau belum tentu untung.")
    assert generator.threads_brief(day) in calls[0][1]
    assert set(calls[1][0].model_fields) == {"threads"}
    assert "Angka hijau" in row["payload"] and row["status"] == "approved"


def test_style_alone_never_blocks_the_post(db, monkeypatch):
    _, calls, row = _generate(db, monkeypatch, "Ada yang pernah bingung juga?")
    assert len(calls) == 2 and row["status"] == "approved"


def test_no_threads_brief_when_not_logged_in(db, monkeypatch):
    from test_token_saving import _as, _pack
    db.delete_token("threads")
    prompts = []
    monkeypatch.setattr(generator.news, "fetch_news", lambda: [])
    monkeypatch.setattr(generator.llm, "generate", lambda s, p, o, **k: prompts.append(p) or _as(o, _pack()))
    generator.generate_daily(db, date(2027, 1, 1))
    assert "Format Threads hari ini" not in prompts[0]


def test_failed_style_rewrite_keeps_the_day(db, monkeypatch):
    """Tulis ulang gaya hanya bonus: bila AI gagal, paket yang sudah layak tetap disimpan."""
    from test_token_saving import _as, _pack

    def fake(system, prompt, output, **kw):
        if "article" not in output.model_fields:
            raise RuntimeError("401 Unauthorized")
        pack = _pack()
        pack.threads = ["Ada yang pernah bingung?", "Isi.", "Kamu catat di mana?"]
        return _as(output, pack)
    monkeypatch.setattr(generator.news, "fetch_news", lambda: [])
    monkeypatch.setattr(generator.trends, "fetch_trends", lambda: [])
    monkeypatch.setattr(generator.llm, "generate", fake)
    rows = [db.content(i) for i in generator.generate_daily(db, date(2027, 1, 1))]
    assert {r["channel"]: r["status"] for r in rows} == {"article": "approved", "threads": "approved"}


def test_rejected_topic_tag_does_not_stop_publishing(db, monkeypatch):
    sent = []

    def fake_post(self, path, data):
        sent.append(dict(data))
        if "topic_tag" in data:
            raise RuntimeError("Threads /me/threads gagal: Invalid topic tag")
        return {"id": "9"}
    monkeypatch.setattr(meta.ThreadsClient, "_post", fake_post)
    monkeypatch.setattr(meta.time, "sleep", lambda s: None)
    assert meta.ThreadsClient(db).post("halo", topic_tag="Emas") == "9"
    assert [("topic_tag" in d) for d in sent] == [True, False, False]
