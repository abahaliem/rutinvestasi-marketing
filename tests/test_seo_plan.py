"""Rencana SEO sebelum menulis, kedalaman isi, hitungan yang benar, dan pemecahan paragraf tanpa AI."""
import importlib
from datetime import date

import pytest
import seo_sample

from rmkt import guardrails
from rmkt.config import get_settings
from rmkt.content import generator, seo, seo_plan
from rmkt.db import DB

DAY = date(2026, 12, 1)
SITE = "https://rutinvestasi.com"


def check(**over):
    return seo.check_article(seo_sample.article(**over), SITE)


def md():
    return seo_sample.article()["markdown"]


# ---------------- kedalaman isi ----------------

def test_sample_has_no_issue():
    assert check() == []


def test_missing_table_and_example_are_noted_but_do_not_block():
    thin = "\n\n".join(b for b in md().split("\n\n") if "|" not in b and "Rp." not in b)
    issues = check(markdown=thin)
    assert any("tabel" in i for i in issues) and any("contoh angka" in i for i in issues)
    assert generator.blocking_issues(issues) == []


def test_keyword_stuffing_is_noted():
    stuffed = md().replace("Banyak orang punya", f"{seo_sample.KEYWORD} itu penting. Banyak orang punya")
    issues = [i for i in check(markdown=stuffed) if "terlalu sering" in i]
    assert issues and generator.blocking_issues(issues) == []


@pytest.mark.parametrize("text", [
    "Rp. 500.000 x 12 = Rp. 6.000.000", "Rp. 1.000.000 × 5% = Rp. 50.000",
    "Rp. 10.000.000 - Rp. 2.500.000 = Rp. 7.500.000", "Rp. 6.000.000 : 12 = Rp. 500.000",
    "Rp. 1.000.000 + Rp. 50.000 + Rp. 5.000 = Rp. 1.055.000",
    "Rp. 1.000.000 x 5,5% = Rp. 55.000", "Rp. 100.000 / 3 = Rp. 33.333",
    "Rp. 1.000.000 x 6% / 12 = Rp. 5.000", "Rp. 10.000 + Rp. 5.000 x 2 = Rp. 20.000",
    "Rp. 1.700.000 / Rp. 8.500.000 = 20 persen", "Rp. 1.000.000 x 5 persen = Rp. 50.000",
])
def test_correct_math_passes(text):
    assert seo.math_issues(text) == []


@pytest.mark.parametrize("text", [
    "Rp. 500.000 x 12 = Rp. 5.000.000", "Rp. 1.000.000 x 5% = Rp. 500.000",
    "**Rp. 10.000.000 - Rp. 2.500.000 = Rp. 8.500.000**", "Rp. 1.700.000 / Rp. 8.500.000 = 30 persen",
])
def test_wrong_math_blocks(text):
    issues = check(markdown=md() + f"\n\nContoh: {text}")
    assert any("hitungan salah" in i for i in generator.blocking_issues(issues))


# ---------------- pecah paragraf ----------------

def test_long_paragraph_is_split_without_losing_text():
    long = "Ini kalimat contoh yang cukup panjang dengan nilai Rp. 1.000.000 di dalamnya. " * 10
    out = seo.split_long_paragraphs(f"## Judul\n\n{long.strip()}\n\n- a\n- b")
    assert out.split() == f"## Judul\n\n{long.strip()}\n\n- a\n- b".split()
    assert max(seo.word_count(b) for b in out.split("\n\n")) <= 60 and "Rp. 1.000.000" in out


def test_short_text_table_and_disclaimer_untouched():
    text = "Pendek saja.\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n\n" + guardrails.DISCLAIMER
    assert seo.split_long_paragraphs(text) == text


# ---------------- kata kunci mirip ----------------

@pytest.mark.parametrize("a,b,same", [
    ("apa itu inflasi", "inflasi itu apa", True),
    ("cara menghitung dana darurat", "menghitung dana darurat", True),
    ("apa itu inflasi", "apa itu dividen", False),
    ("cara membaca ihsg untuk pemula", "cara membeli saham untuk pemula", False),
    ("dana darurat saat phk", "dana darurat untuk pekerja lepas", False),
])
def test_similar_keywords(a, b, same):
    assert seo.similar_keyword(a, b) is same


# ---------------- rencana ----------------

def _plan(keyword="cara menghitung dana darurat keluarga", **over):
    data = dict(search_intent="ingin tahu jumlahnya", focus_keyword=keyword,
                secondary_keywords=["dana darurat berapa kali gaji"], direct_answer="Tiga sampai enam kali.",
                sections=[seo_plan.Section(heading=f"Bagian {i}", points="isi", words=180) for i in range(5)],
                example="Pengeluaran Rp. 4.000.000 x 6", table="Status | Kelipatan", faq=["Berapa?", "Di mana?", "Kapan?"])
    return seo_plan.ArticlePlan(**{**data, **over})


@pytest.fixture
def real_plan(monkeypatch):
    monkeypatch.undo()
    return importlib.reload(seo_plan)


def _ai(monkeypatch, mod, *replies):
    calls, left = [], list(replies)

    def fake(system, prompt, output, **k):
        calls.append(prompt)
        r = left.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(mod.llm, "generate", fake)
    return calls


def test_plan_retries_when_keyword_already_covered(real_plan, monkeypatch):
    calls = _ai(monkeypatch, real_plan, _plan("menghitung dana darurat"), _plan("dana darurat pekerja lepas"))
    got = real_plan.make_plan("topik", "berita", {"cara menghitung dana darurat"})
    assert got.focus_keyword == "dana darurat pekerja lepas"
    assert len(calls) == 2 and "menghitung dana darurat" in calls[1]


@pytest.mark.parametrize("keyword", ["saham", "ini kata kunci yang terlalu panjang sekali untuk dicari orang"])
def test_plan_rejects_too_broad_or_too_long_keyword(real_plan, monkeypatch, keyword):
    _ai(monkeypatch, real_plan, _plan(keyword), _plan(keyword))
    assert real_plan.make_plan("topik", "", set()) is None


def test_plan_failure_never_stops_the_article(real_plan, monkeypatch):
    _ai(monkeypatch, real_plan, RuntimeError("JSON rusak"))
    assert real_plan.make_plan("topik", "", set()) is None


def test_plan_reaches_article_prompt(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    db = DB(tmp_path / "t.db")
    monkeypatch.setattr(generator.news, "fetch_news", lambda: [])
    monkeypatch.setattr(seo_plan, "make_plan", lambda *a, **k: _plan())
    prompts = []

    def fake(system, prompt, output, **k):
        prompts.append(prompt)
        data = {"image": generator.ImageBrief(photo_query="money", headline="Total aset?", highlight="", alt_text="Uang"),
                "article": generator.Article(**seo_sample.article())}
        return output(**{f: data[f] for f in output.model_fields})
    monkeypatch.setattr(generator.llm, "generate", fake)
    generator.generate_daily(db, DAY)
    for part in ("cara menghitung dana darurat keluarga", "Bagian 4", "180", "Status | Kelipatan", "Tiga sampai enam"):
        assert part in prompts[0]


def test_long_paragraph_fixed_without_extra_ai_call(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    db = DB(tmp_path / "t.db")
    monkeypatch.setattr(generator.news, "fetch_news", lambda: [])
    long = seo_sample.article(markdown=seo_sample.markdown(body_paragraphs=16)
                              + "\n\n" + "Ini kalimat tambahan yang isinya cukup biasa saja. " * 9)
    calls = []

    def fake(system, prompt, output, **k):
        calls.append(1)
        data = {"image": generator.ImageBrief(photo_query="money", headline="Total aset?", highlight="", alt_text="Uang"),
                "article": generator.Article(**long)}
        return output(**{f: data[f] for f in output.model_fields})
    monkeypatch.setattr(generator.llm, "generate", fake)
    row = db.content(generator.generate_daily(db, DAY)[0])
    assert len(calls) == 1 and row["issues"] == "[]"


def test_writer_is_told_to_answer_first_and_be_concrete():
    s = generator._system()
    assert "kalimat pertama" in s and "tabel" in s and "contoh hitungan" in s


def test_brief_places_keyword_in_a_heading_when_plan_forgot():
    text = seo_plan.brief(_plan())
    assert "H2 nomor 1 wajib memuat persis" in text and "cara menghitung dana darurat keluarga" in text


def test_brief_keeps_plan_heading_that_already_has_keyword():
    plan = _plan("dana darurat keluarga")
    plan.sections[2].heading = "Berapa dana darurat keluarga yang cukup?"
    assert "H2 nomor 3 wajib memuat persis" in seo_plan.brief(plan)


def test_inline_numbering_becomes_a_list():
    text = "Langkahnya: 1) Buka laporan. 2) Salin angkanya. 3) Cocokkan total Rp. 1.000.000."
    assert seo.split_inline_lists(text) == (
        "Langkahnya:\n\n1. Buka laporan.\n2. Salin angkanya.\n3. Cocokkan total Rp. 1.000.000.")


@pytest.mark.parametrize("text", [
    "Ada 2) satu saja.", "1. a\n2. b", "| 1) a | 2) b | 3) c |", "Pilih (1) tabungan atau (2) deposito.",
])
def test_other_text_is_not_turned_into_a_list(text):
    assert seo.split_inline_lists(text) == text
