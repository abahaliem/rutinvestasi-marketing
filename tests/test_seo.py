"""Aturan SEO artikel blog: kata kunci utama, FAQ, link internal, panjang, slug, dan meta."""
import pytest

import seo_sample as sample
from rmkt.content import seo

SITE = "https://rutinvestasi.com"


def check(article, **kw):
    return seo.check_article(article, SITE, **kw)


def test_good_article_passes():
    assert check(sample.article()) == []


def test_word_count_ignores_markdown_syntax():
    assert seo.word_count("## Judul dua\n\nSatu [dua](https://x.y/z) **tiga**.") == 5


def test_keyword_must_be_in_title():
    issues = check(sample.article(title="Biar nggak bingung total aset"))
    assert any("judul" in i for i in issues)


def test_keyword_must_be_in_first_paragraph():
    md = sample.markdown(opening="Pernah nggak sih kamu bingung total aset kamu berapa?")
    assert any("paragraf pertama" in i for i in check(sample.article(markdown=md)))


def test_keyword_must_be_in_an_h2():
    md = sample.markdown(h2="Kenapa ini bikin tenang")
    assert any("H2" in i for i in check(sample.article(markdown=md)))


def test_keyword_match_ignores_case():
    md = sample.markdown(opening="Mencatat Investasi itu soal kebiasaan, bukan soal rajin.")
    assert check(sample.article(markdown=md)) == []


def test_faq_section_required():
    assert any("FAQ" in i for i in check(sample.article(markdown=sample.markdown(faq=False))))


def test_internal_link_required():
    md = sample.markdown(link="https://contoh.com/kalkulator")
    assert any("link internal" in i for i in check(sample.article(markdown=md)))


def test_internal_link_to_unknown_page_flagged():
    md = sample.markdown(link="https://rutinvestasi.com/fitur-ajaib")
    assert any("/fitur-ajaib" in i for i in check(sample.article(markdown=md)))


def test_internal_link_to_published_article_allowed():
    md = sample.markdown(link="https://rutinvestasi.com/blog/cara-hitung-nilai-aset")
    art = sample.article(markdown=md)
    assert any("/blog/cara-hitung-nilai-aset" in i for i in check(art))
    assert check(art, blog_slugs={"cara-hitung-nilai-aset"}) == []


def test_relative_internal_link_counts():
    assert check(sample.article(markdown=sample.markdown(link="/kalkulator/fire"))) == []


@pytest.mark.parametrize("n, ok", [(4, False), (20, True), (40, False)])
def test_word_count_range(n, ok):
    issues = check(sample.article(markdown=sample.markdown(body_paragraphs=n)))
    assert (not any("kata" in i for i in issues)) == ok, issues


@pytest.mark.parametrize("slug", ["Pakai Spasi", "huruf_besar", "-strip-depan", "a" * 121])
def test_slug_must_match_web_rules(slug):
    assert any("slug" in i for i in check(sample.article(slug=slug)))


def test_title_too_long():
    assert any("judul" in i for i in check(sample.article(title="Mencatat investasi " + "x" * 60)))


@pytest.mark.parametrize("meta", ["Terlalu pendek soal mencatat investasi.", "m" * 161])
def test_meta_description_length(meta):
    assert any("meta description" in i for i in check(sample.article(meta_description=meta)))


def test_focus_keyword_not_reused():
    issues = check(sample.article(), used_keywords={"Mencatat Investasi"})
    assert any("sudah dipakai" in i for i in issues)


def test_missing_focus_keyword_flagged():
    assert any("kata kunci utama" in i for i in check(sample.article(focus_keyword=" ")))


def test_legacy_article_without_focus_keyword_skipped():
    legacy = sample.article()
    del legacy["focus_keyword"]
    assert check(legacy) == []


def test_internal_pages_prompt_lists_pages_and_history():
    text = seo.prompt_context(SITE, used_keywords={"dana darurat"}, blog_slugs={"apa-itu-reksa-dana"})
    assert "https://rutinvestasi.com/kalkulator/fire" in text
    assert "https://rutinvestasi.com/blog/apa-itu-reksa-dana" in text
    assert "dana darurat" in text


# ---------------- sambungan ke generator, DB, dan dashboard ----------------

def test_article_model_keeps_focus_keyword():
    from rmkt.content import generator

    assert generator.Article(**sample.article()).model_dump()["focus_keyword"] == sample.KEYWORD


def test_check_channel_article_runs_seo():
    from rmkt.content import generator

    assert generator.check_channel("article", sample.article()) == []
    no_faq = sample.article(markdown=sample.markdown(faq=False))
    assert any("FAQ" in i for i in generator.check_channel("article", no_faq))


def test_check_channel_article_uses_history():
    from rmkt.content import generator

    issues = generator.check_channel("article", sample.article(), used_keywords={sample.KEYWORD})
    assert any("sudah dipakai" in i for i in issues)


def _seed_articles(db):
    db.upsert_content("2026-11-29", "article", "t1",
                      sample.article(slug="dana-darurat-itu-apa", focus_keyword="dana darurat"), "published", [])
    db.upsert_content("2026-11-30", "article", "t2",
                      sample.article(slug="draft-belum-terbit", focus_keyword="reksa dana pasar uang"), "draft", [])
    db.upsert_content("2026-12-01", "article", "t3", sample.article(), "draft", [])
    db.upsert_content("2026-11-29", "x_thread", "t1", {"posts": ["a"]}, "published", [])


def test_seo_history_from_other_days(tmp_path):
    from rmkt.content import generator
    from rmkt.db import DB

    db = DB(tmp_path / "t.db")
    _seed_articles(db)
    used, slugs = generator.seo_history(db, "2026-12-01")
    assert used == {"dana darurat", "reksa dana pasar uang"}
    assert slugs == {"dana-darurat-itu-apa"}   # hanya yang sudah terbit boleh ditautkan


def test_build_prompt_includes_seo_context():
    from rmkt.content import generator

    assert "LINK-INTERNAL" in generator.build_prompt("pilar", "topik", "berita", seo_context="LINK-INTERNAL")


def test_dashboard_edit_checks_keyword_against_other_articles(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from rmkt.config import get_settings
    from rmkt.db import DB
    from rmkt.web.api import create_app

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("DASHBOARD_TOKEN", "t" * 32)
    get_settings.cache_clear()
    try:
        db = DB(get_settings().db_path)
        _seed_articles(db)
        cid = db.content_for_day("2026-12-01")[0]["id"]
        c = TestClient(create_app(db), headers={"Authorization": "Bearer " + "t" * 32})
        reused = sample.article(focus_keyword="dana darurat")
        r = c.put(f"/api/content/{cid}", json={"payload": reused}).json()
        assert r["status"] == "blocked" and any("sudah dipakai" in i for i in r["issues"])
        related = sample.markdown(link="https://rutinvestasi.com/blog/dana-darurat-itu-apa")
        ok = c.put(f"/api/content/{cid}", json={"payload": sample.article(markdown=related)}).json()
        assert ok["issues"] == []
    finally:
        get_settings.cache_clear()


# ---------------- review artikel 2 Des 2026 (task Notion tim web) ----------------

@pytest.mark.parametrize("n, ok", [(14, False), (20, True), (24, False)])
def test_word_count_target_tightened(n, ok):
    """Prompt meminta 900-1.100 kata; pengecekan memberi kelonggaran 850-1.200."""
    issues = check(sample.article(markdown=sample.markdown(body_paragraphs=n)))
    assert (not any("kata)" in i or " kata (" in i for i in issues)) == ok, (seo.word_count(
        sample.markdown(body_paragraphs=n)), issues)


def test_long_paragraph_flagged():
    long = " ".join(["kata"] * 61)
    md = sample.markdown(opening=f"Soal {sample.KEYWORD}, {long}.")
    assert any("paragraf" in i and "60" in i for i in check(sample.article(markdown=md)))


def test_paragraph_of_60_words_ok():
    md = sample.markdown(opening=f"Soal {sample.KEYWORD}, " + " ".join(["kata"] * 57) + ".")
    assert check(sample.article(markdown=md)) == []


def test_official_source_link_required():
    md = sample.markdown(source="OJK")
    assert any("sumber resmi" in i for i in check(sample.article(markdown=md)))


@pytest.mark.parametrize("src", ["[LPS](https://www.lps.go.id)", "[BEI](https://idx.co.id/)",
                                 "[KSEI](https://www.ksei.co.id)"])
def test_official_sources_accepted(src):
    assert check(sample.article(markdown=sample.markdown(source=src))) == []


@pytest.mark.parametrize("src", ["[blog](https://contoh-blog.com/investasi)",
                                 "[OJK](https://www.ojk.go.id/id/halaman-karangan-ai)"])
def test_unknown_external_link_flagged(src):
    """Link luar hanya ke URL sumber resmi yang terdaftar, supaya AI tidak mengarang URL yang 404."""
    assert any("link luar" in i for i in check(sample.article(markdown=sample.markdown(source=src))))


@pytest.mark.parametrize("anchor", ["di sini", "klik di sini", "link ini", "Sini"])
def test_generic_anchor_flagged(anchor):
    md = sample.markdown(anchor=anchor)
    assert any("anchor" in i for i in check(sample.article(markdown=md)))


def test_related_article_link_required_when_blog_has_articles():
    issues = check(sample.article(), blog_slugs={"cara-hitung-nilai-aset"})
    assert any("artikel terkait" in i for i in issues)


def test_informal_nggak_allowed_occasionally():
    """'nggak' tidak dilarang, hanya dibatasi."""
    md = sample.markdown(opening=f"Pernah nggak kamu ragu? Soal {sample.KEYWORD}, nggak usah takut. Gak perlu ribet.")
    assert check(sample.article(markdown=md)) == []


def test_informal_nggak_overused_flagged():
    md = sample.markdown(opening=f"Soal {sample.KEYWORD}: " + "nggak, " * 4 + "gak, enggak.")
    issues = check(sample.article(markdown=md))
    assert any("nggak" in i for i in issues)


def test_prompt_context_lists_official_sources():
    text = seo.prompt_context(SITE)
    assert "https://www.ojk.go.id" in text and "https://www.lps.go.id" in text


def test_system_prompt_has_review_rules():
    from rmkt.content import generator

    s = generator.SYSTEM
    assert "900-1100 kata" in s and "60 kata" in s and "sumber resmi" in s
    assert "nggak" in s and "LPS" in s


# ---------------- artikel dari berita: wajib tautkan sumbernya ----------------

NEWS_URL = "https://finance.detik.com/sosok/d-8779090/warren-buffett-meninggal-di-usia-96-tahun"


def test_news_source_link_allowed_when_given():
    md = sample.markdown(source=f"[OJK](https://www.ojk.go.id), dan beritanya di [detikFinance]({NEWS_URL})")
    assert check(sample.article(markdown=md, source_urls=[NEWS_URL])) == []


def test_news_article_must_link_its_source():
    issues = check(sample.article(source_urls=[NEWS_URL]))
    assert any("sumber berita" in i for i in issues)


def test_news_link_not_given_still_rejected():
    md = sample.markdown(source=f"[OJK](https://www.ojk.go.id) dan [detik]({NEWS_URL})")
    assert any("link luar" in i for i in check(sample.article(markdown=md)))


def test_calendar_article_needs_no_news_source():
    assert check(sample.article(source_urls=[])) == []


def test_check_channel_reads_sources_from_payload():
    from rmkt.content import generator

    md = sample.markdown(source=f"[OJK](https://www.ojk.go.id) dan [detikFinance]({NEWS_URL})")
    assert generator.check_channel("article", sample.article(markdown=md, source_urls=[NEWS_URL])) == []


def test_dashboard_edit_keeps_news_sources(tmp_path, monkeypatch):
    """Edit dari dashboard tanpa field source_urls tetap memakai sumber berita yang tersimpan."""
    from fastapi.testclient import TestClient

    from rmkt.config import get_settings
    from rmkt.db import DB
    from rmkt.web.api import create_app

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("DASHBOARD_TOKEN", "t" * 32)
    get_settings.cache_clear()
    try:
        db = DB(get_settings().db_path)
        cid = db.upsert_content("2026-12-04", "article", "tren",
                                sample.article(source_urls=[NEWS_URL]), "blocked", [])
        c = TestClient(create_app(db), headers={"Authorization": "Bearer " + "t" * 32})
        r = c.put(f"/api/content/{cid}", json={"payload": sample.article()}).json()
        assert any("sumber berita" in i for i in r["issues"])
        stored = db.content(cid)
        import json
        assert json.loads(stored["payload"])["source_urls"] == [NEWS_URL]
    finally:
        get_settings.cache_clear()
