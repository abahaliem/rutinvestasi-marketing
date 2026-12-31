"""Sumber berita bergiliran, log ringkas, instruksi panjang artikel satu angka, dan tanpa kasus emiten."""
import logging

import pytest

from rmkt.content import generator, news, trends


def _rss(name, n=6):
    items = "".join(f"<item><title>{name} {i}</title><link>https://{name}.id/{i}</link></item>" for i in range(n))
    return f"<rss version='2.0'><channel><title>Judul Panjang {name}</title>{items}</channel></rss>".encode()


def test_every_news_source_gets_a_share(monkeypatch):
    class Resp:
        def __init__(self, url): self.content = _rss(str(list(news.FEEDS).index(url)))
        def raise_for_status(self): ...
    monkeypatch.setattr(news.httpx, "get", lambda url, **k: Resp(url))
    items = news.fetch_news(limit=12)
    assert len(items) == 12
    per_source = [sum(i.source == name for i in items) for name in news.FEEDS.values()]
    assert per_source == [4, 4, 4]


def test_dead_source_is_filled_by_the_others(monkeypatch):
    class Resp:
        content = _rss("a")
        def raise_for_status(self): ...

    def get(url, **k):
        if "idxchannel" in url:
            raise OSError("mati")
        return Resp()
    monkeypatch.setattr(news.httpx, "get", get)
    assert len(news.fetch_news(limit=12)) == 12


def test_routine_job_log_is_silenced_but_errors_stay(tmp_path, monkeypatch):
    from rmkt import cli
    from rmkt.config import get_settings
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    logging.getLogger("apscheduler.executors").setLevel(logging.NOTSET)
    cli.main(["status"])
    get_settings.cache_clear()
    assert logging.getLogger("apscheduler.executors").level == logging.WARNING


def test_article_length_instruction_is_consistent():
    assert "900-1100 kata" in generator.Article.model_fields["markdown"].description
    assert "900-1100 kata" in generator._system()


def _pick(monkeypatch, label, topic):
    monkeypatch.setattr(trends.llm, "generate", lambda *a, **k: trends.TopicChoice(candidate=1, topic=topic))
    item = news.NewsItem(title=label, summary="", link="https://a.id/1", source="CNBC")
    return trends.choose_topic([], [item], set())


@pytest.mark.parametrize("label,topic", [
    ("Kasus DSSA, OJK periksa broker", "Cara mengenali manipulasi harga saham"),
    ("Saham ramai dicari", "Pelajaran dari dugaan manipulasi saham DSSA"),
])
def test_listed_company_case_falls_back_to_calendar(monkeypatch, label, topic):
    assert _pick(monkeypatch, label, topic) is None


@pytest.mark.parametrize("label,topic", [
    ("IHSG ditutup menguat", "Cara membaca IHSG"),
    ("OJK ingatkan kasus penipuan investasi", "Cara mengenali penipuan investasi"),
    ("BBRI bagikan dividen", "Cara kerja dividen"),
    ("Kasus penipuan naik saat IHSG turun", "Cara mengenali penipuan"),
])
def test_general_education_is_still_allowed(monkeypatch, label, topic):
    assert _pick(monkeypatch, label, topic)[0] == topic


def test_prompts_forbid_naming_accused_companies():
    assert "dugaan pelanggaran" in trends.SELECT_SYSTEM and "dugaan pelanggaran" in generator._system()
