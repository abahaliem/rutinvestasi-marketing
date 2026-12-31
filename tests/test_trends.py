"""Topik artikel dari yang sedang ramai dicari (Google Trends) dan berita pasar, tetap edukasi."""
from datetime import date

import pytest

from rmkt.content import generator, news, trends
from rmkt.db import DB

RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss xmlns:ht="https://trends.google.com/trending/rss" version="2.0"><channel>
<title>Daily Search Trends</title>
<item><title>bulls vs knicks</title><ht:approx_traffic>200+</ht:approx_traffic>
 <ht:news_item><ht:news_item_title>Bulls menang</ht:news_item_title>
  <ht:news_item_url>https://contoh.com/bulls</ht:news_item_url><ht:news_item_source>Detik</ht:news_item_source>
 </ht:news_item></item>
<item><title>warren buffett</title><ht:approx_traffic>10K+</ht:approx_traffic>
 <ht:news_item><ht:news_item_title>Warren Buffett meninggal di usia 96</ht:news_item_title>
  <ht:news_item_url>https://contoh.com/buffett</ht:news_item_url><ht:news_item_source>CNBC Indonesia</ht:news_item_source>
 </ht:news_item>
 <ht:news_item><ht:news_item_title>Pesan investasi Buffett</ht:news_item_title>
  <ht:news_item_url>https://contoh.com/pesan</ht:news_item_url><ht:news_item_source>Kontan</ht:news_item_source>
 </ht:news_item></item>
<item><title>harga emas</title><ht:approx_traffic>1.000+</ht:approx_traffic></item>
</channel></rss>"""

TREND_DAY = date(2026, 12, 4)      # hari tren (selang-seling dengan kalender)
CALENDAR_DAY = date(2026, 12, 3)

MARKET = [news.NewsItem("IHSG ditutup menguat", "", "https://contoh.com/ihsg", "CNBC Indonesia")]


@pytest.fixture
def db(tmp_path):
    return DB(tmp_path / "t.db")


def _llm(choice, calls=None):
    def fake(system, prompt, output, **kw):
        if calls is not None:
            calls.append((system, prompt, output, kw))
        return output(**choice)
    return fake


def test_parse_trends_sorted_by_traffic_with_news():
    got = trends.parse_trends(RSS)
    assert [t.title for t in got] == ["warren buffett", "harga emas", "bulls vs knicks"]
    assert [t.traffic for t in got] == [10000, 1000, 200]
    assert got[0].news[0].title == "Warren Buffett meninggal di usia 96"
    assert got[0].news[0].source == "CNBC Indonesia" and got[0].news[0].link == "https://contoh.com/buffett"


def test_parse_trends_bad_xml_is_empty():
    assert trends.parse_trends("bukan xml") == []


def test_fetch_trends_offline_is_empty(monkeypatch):
    def boom(*a, **k):
        raise trends.httpx.ConnectError("offline")

    monkeypatch.setattr(trends.httpx, "get", boom)
    assert trends.fetch_trends() == []


def test_choose_trending_topic_returns_topic_and_its_news(monkeypatch):
    calls = []
    monkeypatch.setattr(trends.llm, "generate", _llm(
        {"candidate": 1, "topic": "Pelajaran investasi jangka panjang dari Warren Buffett"}, calls))
    got = trends.choose_topic(trends.parse_trends(RSS), MARKET, used=set())
    assert got is not None
    topic, facts, urls = got
    assert topic == "Pelajaran investasi jangka panjang dari Warren Buffett"
    assert urls == ["https://contoh.com/buffett", "https://contoh.com/pesan"]
    assert "Tautkan minimal 1" in facts
    assert "warren buffett" in facts and "https://contoh.com/buffett" in facts and "CNBC Indonesia" in facts
    _, prompt, _, kw = calls[0]
    assert "harga emas" in prompt and "IHSG ditutup menguat" in prompt
    assert kw["model"] == generator.llm.ai_settings()["llm_filter_model"]


def test_choose_market_news_candidate(monkeypatch):
    monkeypatch.setattr(trends.llm, "generate", _llm({"candidate": 4, "topic": "Cara membaca IHSG"}))
    topic, facts, urls = trends.choose_topic(trends.parse_trends(RSS), MARKET, used=set())
    assert topic == "Cara membaca IHSG" and "https://contoh.com/ihsg" in facts and urls == ["https://contoh.com/ihsg"]


@pytest.mark.parametrize("choice", [{"candidate": 0, "topic": ""}, {"candidate": 99, "topic": "x"},
                                    {"candidate": 1, "topic": "  "}])
def test_no_suitable_trend_returns_none(monkeypatch, choice):
    monkeypatch.setattr(trends.llm, "generate", _llm(choice))
    assert trends.choose_topic(trends.parse_trends(RSS), MARKET, used=set()) is None


def test_used_topic_not_repeated(monkeypatch):
    monkeypatch.setattr(trends.llm, "generate", _llm({"candidate": 1, "topic": "Pelajaran dari Warren Buffett"}))
    assert trends.choose_topic(trends.parse_trends(RSS), [], used={"pelajaran dari warren buffett"}) is None


def test_no_candidates_skips_ai(monkeypatch):
    monkeypatch.setattr(trends.llm, "generate", lambda *a, **k: pytest.fail("AI tidak perlu dipanggil"))
    assert trends.choose_topic([], [], used=set()) is None


def test_ai_failure_falls_back(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("proxy mati")

    monkeypatch.setattr(trends.llm, "generate", boom)
    assert trends.choose_topic(trends.parse_trends(RSS), MARKET, used=set()) is None


def test_selector_prompt_keeps_education():
    s = trends.SELECT_SYSTEM
    assert "edukasi" in s and "0" in s


# ---------------- sambungan ke generate_daily ----------------

def test_daily_topic_prefers_trend(db, monkeypatch):
    monkeypatch.setattr(trends, "fetch_trends", lambda: trends.parse_trends(RSS))
    monkeypatch.setattr(trends, "choose_topic",
                        lambda t, items, used: ("Topik tren", "FAKTA-TREN", ["https://contoh.com/buffett"]))
    pillar, topic, context, urls = generator.pick_daily_topic(db, TREND_DAY, MARKET)
    assert (pillar, topic, urls) == ("tren", "Topik tren", ["https://contoh.com/buffett"])
    assert "FAKTA-TREN" in context and "IHSG ditutup menguat" in context


def test_daily_topic_falls_back_to_calendar(db, monkeypatch):
    monkeypatch.setattr(trends, "fetch_trends", lambda: [])
    monkeypatch.setattr(trends, "choose_topic", lambda t, items, used: None)
    pillar, topic, context, urls = generator.pick_daily_topic(db, TREND_DAY, MARKET)
    assert pillar in generator.topics.PILLARS and topic in generator.topics.PILLARS[pillar] and urls == []
    assert "IHSG ditutup menguat" in context


def test_generate_daily_uses_trend_facts_in_prompt(db, monkeypatch):
    from test_scheduler import _fake_article_pack

    monkeypatch.setattr(generator.news, "fetch_news", lambda: [])
    monkeypatch.setattr(trends, "fetch_trends", lambda: trends.parse_trends(RSS))
    monkeypatch.setattr(trends, "choose_topic",
                        lambda t, items, used: ("Topik tren", "FAKTA-TREN", ["https://contoh.com/buffett"]))
    prompts = []
    monkeypatch.setattr(generator.llm, "generate",
                        lambda s, p, output, **k: prompts.append(p) or _fake_article_pack(output))
    ids = generator.generate_daily(db, TREND_DAY)
    assert "Topik tren" in prompts[0] and "FAKTA-TREN" in prompts[0]
    row = db.content(ids[0])
    assert row["topic"] == "Topik tren"
    payload = generator.json.loads(row["payload"])
    assert payload["source_urls"] == ["https://contoh.com/buffett"]
    assert any("sumber berita" in i for i in generator.json.loads(row["issues"]))  # sampel tanpa link berita
    assert "Topik tren" in db.used_topics()


def test_all_used_topics_sent_to_ai(monkeypatch):
    calls = []
    monkeypatch.setattr(trends.llm, "generate", _llm({"candidate": 0, "topic": ""}, calls))
    used = {f"topik {i:02d}" for i in range(40)} | {"Zzz pelajaran dari Warren Buffett"}
    trends.choose_topic(trends.parse_trends(RSS), MARKET, used=used)
    assert all(u in calls[0][1] for u in used)


def test_trend_and_calendar_days_alternate():
    days = [date(2026, 12, d) for d in range(2, 8)]
    assert [generator.is_trend_day(d) for d in days] == [True, False, True, False, True, False]


def test_calendar_day_never_checks_trends(db, monkeypatch):
    monkeypatch.setattr(trends, "fetch_trends", lambda: pytest.fail("hari kalender tidak cek tren"))
    monkeypatch.setattr(trends, "choose_topic", lambda *a: pytest.fail("hari kalender tidak cek tren"))
    pillar, topic, context, urls = generator.pick_daily_topic(db, CALENDAR_DAY, MARKET)
    assert pillar in generator.topics.PILLARS and "IHSG ditutup menguat" in context


def test_selector_is_told_to_avoid_officials_and_elections():
    from rmkt.content import trends
    assert "pejabat" in trends.SELECT_SYSTEM and "pemilu" in trends.SELECT_SYSTEM
