"""Keandalan: kekurangan kecil tidak menahan artikel, generate dicoba ulang, database dicadangkan."""
import sqlite3
from datetime import date, datetime, timedelta

import pytest
import seo_sample
from fastapi.testclient import TestClient

from rmkt import backup, guardrails, pipeline, scheduler
from rmkt.config import get_settings
from rmkt.content import generator, seo
from rmkt.db import DB

DAY = date(2026, 12, 1)  # hari kalender (ordinal ganjil)


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setattr(generator.news, "fetch_news", lambda: [])
    get_settings.cache_clear()
    yield DB(get_settings().db_path)
    get_settings.cache_clear()


# ---------------- kekurangan kecil ----------------

@pytest.mark.parametrize("issue", [
    "artikel 840 kata (harus 850-1200)", "artikel 1272 kata (harus 850-1200)",
    "kata kunci utama 'dana darurat' tidak ada di paragraf pertama",
    "kata kunci utama 'dana darurat' tidak ada di subjudul H2 mana pun",
    "1 paragraf lebih dari 60 kata (terpanjang 75); pecah jadi paragraf pendek",
])
def test_small_shortfalls_do_not_block(issue):
    assert generator.blocking_issues([issue]) == []


@pytest.mark.parametrize("issue", [
    "artikel 567 kata (harus 850-1200)", "artikel 1500 kata (harus 850-1200)",
    "1 paragraf lebih dari 60 kata (terpanjang 140); pecah jadi paragraf pendek",
    "kata kunci utama 'dana darurat' tidak ada di judul",
    "kata kunci utama 'dana darurat' sudah dipakai artikel lain; pilih yang berbeda",
    "terdengar seperti ajakan/janji investasi: 'bebas risiko'",
    "nominal disingkat: '10 juta' (tulis penuh, mis. Rp. 1.000.000)",
    "disclaimer tidak ada di artikel", "belum ada link ke artikel terkait di /blog",
    "link luar hanya boleh ke sumber resmi yang terdaftar: https://a.id",
    "gambar: artikel 840 kata (harus 850-1200)",
])
def test_rule_violations_still_block(issue):
    assert generator.blocking_issues([issue]) == [issue]


def test_real_check_messages_are_recognised():
    """Pesan asli dari check_article harus dikenali; kalau kalimatnya berubah, tes ini gagal."""
    art = seo_sample.article()
    art["markdown"] = art["markdown"].replace(art["focus_keyword"], "hal itu")
    art["markdown"] = art["markdown"].replace(art["focus_keyword"].capitalize(), "Hal itu")
    found = [i for i in seo.check_article(art, "https://rutinvestasi.com") if "kata kunci" in i]
    assert len(found) == 2 and generator.blocking_issues(found) == []


def test_rupiah_inside_source_url_is_not_a_format_error():
    url = "https://www.cnbcindonesia.com/market/rupiah-tembus-rp18400-per-dolar"
    assert guardrails.check_text(f"Baca [beritanya]({url}).") == []
    assert guardrails.check_text(f"Harganya Rp18.400. {url}") != []


# ---------------- tulis ulang ----------------

def _pack(model, **article):
    art = {**seo_sample.article(), **article}
    data = {"image": generator.ImageBrief(photo_query="money", headline="Bingung total aset?", highlight="",
                                          alt_text="Uang di meja"),
            "article": generator.Article(**art)}
    return model(**{f: data[f] for f in model.model_fields})


def _ai(monkeypatch, *replies):
    """Tiap balasan: dict isian artikel, atau Exception."""
    calls, left = [], list(replies)

    def fake(system, prompt, output, **kw):
        calls.append(prompt)
        r = left.pop(0)
        if isinstance(r, Exception):
            raise r
        return _pack(output, **r)
    monkeypatch.setattr(generator.llm, "generate", fake)
    return calls


def _md(extra=""):
    return seo_sample.article()["markdown"] + extra


def _article(db):
    ids = generator.generate_daily(db, DAY)
    return db.content(ids[0])


RISK = {"markdown": _md("\n\nIni bebas risiko.")}
LONG = {"markdown": _md("\n\n" + "kata " * 70)}


def test_second_repair_when_still_blocked(db, monkeypatch):
    calls = _ai(monkeypatch, RISK, RISK, {})
    assert _article(db)["status"] == "approved" and len(calls) == 3


def test_repairs_stop_at_two_and_block(db, monkeypatch):
    calls = _ai(monkeypatch, RISK, RISK, RISK)
    assert _article(db)["status"] == "blocked" and len(calls) == 3


def test_minor_issue_gets_one_repair_then_publishes_with_note(db, monkeypatch):
    calls = _ai(monkeypatch, LONG, LONG)
    row = _article(db)
    assert len(calls) == 2 and row["status"] == "approved" and "paragraf" in row["issues"]


def test_worse_repair_is_discarded(db, monkeypatch):
    _ai(monkeypatch, LONG, RISK)
    row = _article(db)
    assert row["status"] == "approved" and "bebas risiko" not in row["payload"]


def test_failed_repair_keeps_first_version(db, monkeypatch):
    _ai(monkeypatch, RISK, RuntimeError("API mati"), RuntimeError("API mati"))
    assert _article(db)["status"] == "blocked"


def test_repair_prompt_says_how_to_fix():
    hints = generator.repair_hints(["artikel 712 kata (harus 850-1200)",
                                    "terdengar seperti ajakan/janji investasi: 'bebas risiko'"])
    assert "288" in hints            # tambahan kata menuju 1000
    assert "menyangkal" in hints     # frasa terlarang tetap dilarang walau dalam kalimat sangkalan
    assert "1272" not in hints and "Kurangi" in generator.repair_hints(["artikel 1272 kata (harus 850-1200)"])


def test_editing_with_small_shortfall_does_not_block(db, monkeypatch):
    from rmkt.web.api import create_app
    monkeypatch.setenv("DASHBOARD_TOKEN", "t" * 32)
    get_settings.cache_clear()
    c = TestClient(create_app(db))
    c.headers["Authorization"] = "Bearer " + "t" * 32
    cid = db.upsert_content("2026-12-01", "article", "t", seo_sample.article(), "blocked", ["x"])
    r = c.put(f"/api/content/{cid}", json={"payload": {**seo_sample.article(), **LONG}}).json()
    assert r["status"] == "draft" and r["issues"]
    r = c.put(f"/api/content/{cid}", json={"payload": {**seo_sample.article(), **RISK}}).json()
    assert r["status"] == "blocked"


# ---------------- coba ulang generate ----------------

@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(scheduler.telegram, "send", lambda text, *a, **k: out.append(text))
    return out


def _generate(monkeypatch, db, *results):
    left, calls = list(results), []

    def fake(db_, day=None):
        calls.append(day)
        r = left.pop(0)
        if isinstance(r, Exception):
            raise r
        db.upsert_content(day.isoformat(), "article", "t", {}, r, [])
    monkeypatch.setattr(pipeline, "run_generate", fake)
    monkeypatch.setattr(pipeline, "today", lambda: DAY)
    return calls


def test_early_failures_are_quiet_and_last_one_alerts(db, sent, monkeypatch):
    _generate(monkeypatch, db, RuntimeError("401"), RuntimeError("401"))
    scheduler._safe(db, "generate", pipeline.ensure_generated, db, False)()
    assert sent == []
    scheduler._safe(db, "generate", pipeline.ensure_generated, db, True)()
    assert len(sent) == 1 and "401" in sent[0] and "2026-12-01" in sent[0]


def test_same_failure_next_day_alerts_again(db, sent, monkeypatch):
    _generate(monkeypatch, db, RuntimeError("401"), RuntimeError("401"))
    job = scheduler._safe(db, "generate", pipeline.ensure_generated, db, True)
    job()
    monkeypatch.setattr(pipeline, "today", lambda: DAY + timedelta(days=1))
    job()
    assert len(sent) == 2


@pytest.mark.parametrize("status", ["approved", "blocked", "rejected", "published"])
def test_retry_skips_when_article_exists(db, monkeypatch, status):
    calls = _generate(monkeypatch, db, status)
    pipeline.ensure_generated(db, False)
    pipeline.ensure_generated(db, True)
    assert len(calls) == 1


def test_attempt_times_stay_before_article_publish():
    assert pipeline.generate_attempts("05:30", "07:00") == ["05:30", "05:50", "06:15", "06:45"]
    assert pipeline.generate_attempts("06:30", "07:00") == ["06:30", "06:50"]
    assert pipeline.generate_attempts("08:00", "07:00") == ["08:00"]


def test_scheduler_registers_attempts_and_backup(db, sent, monkeypatch):
    jobs = {}

    class Fake:
        def __init__(self, **k): ...
        def add_job(self, fn, trigger, **k): jobs[k["id"]] = str(trigger)
        def start(self): ...
    monkeypatch.setattr(scheduler, "BlockingScheduler", Fake)
    scheduler.main()
    assert [i for i in jobs if i.startswith("generate")] == ["generate", "generate_2", "generate_3", "generate_4"]
    assert "hour='6', minute='45'" in jobs["generate_4"] and "backup" in jobs


# ---------------- cadangan ----------------

def test_backup_is_readable_and_includes_login_key(db):
    db.save_token("threads", {"access_token": "a"})
    data = get_settings().data_dir
    (data / "bluesky_client_key.pem").write_text("kunci")
    folder = backup.run(now=datetime(2026, 12, 31, 3))
    assert folder == data / "backups" / "2026-12-31"
    assert DB(folder / "rmkt.db").load_token("threads")["access_token"] == "a"
    assert (folder / "bluesky_client_key.pem").read_text() == "kunci"
    backup.run(now=datetime(2026, 12, 31, 4))  # diulang di hari yang sama: menimpa, bukan gagal


def test_backup_keeps_last_seven_and_leaves_other_files(db):
    root = get_settings().data_dir / "backups"
    (root / "catatan").mkdir(parents=True)
    for i in range(9):
        backup.run(now=datetime(2026, 12, 1) + timedelta(days=i))
    assert sorted(p.name for p in root.iterdir()) == [f"2026-12-0{d}" for d in range(3, 10)] + ["catatan"]


def test_corrupt_backup_raises_and_keeps_previous(db, monkeypatch):
    good = backup.run(now=datetime(2026, 12, 1))
    monkeypatch.setattr(backup, "_healthy", lambda p: False)
    with pytest.raises(RuntimeError):
        backup.run(now=datetime(2026, 12, 2))
    assert [p.name for p in good.parent.iterdir()] == ["2026-12-01"]
    assert sqlite3.connect(good / "rmkt.db").execute("select 1").fetchone() == (1,)
