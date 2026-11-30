"""Pencarian lead Threads/YouTube/Instagram: selalu draft, tidak pernah kirim otomatis."""
import pytest

from rmkt.config import get_settings
from rmkt.db import DB
from rmkt.leads import comments, hunter, search


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    for p in ("THREADS", "YOUTUBE", "INSTAGRAM"):
        monkeypatch.setenv(f"{p}_LEAD_SEARCH_ENABLED", "true")
    get_settings.cache_clear()
    db = DB(get_settings().db_path)
    for p in ("threads", "youtube", "instagram"):
        db.save_token(p, {"access_token": "a", "username": "rutinvestasi"})

    telegrams, sent = [], []
    monkeypatch.setattr(search.telegram, "send", lambda text, **k: telegrams.append((text, k.get("buttons"))))
    monkeypatch.setattr(hunter, "score_post", lambda text: hunter.Score(
        relevant="excel" in text, score=8 if "excel" in text else 2, reason="r"))
    monkeypatch.setattr(hunter, "draft_reply", lambda a, t, k: hunter.Reply(
        text="Excel memang cepat berantakan. Coba pisahkan per jenis aset dulu.", mentions_product=False))
    monkeypatch.setitem(comments.SOURCES, "threads",
                        ("threads", None, lambda db_, cid, text: sent.append(cid) or "r1", 480))
    yield db, monkeypatch, telegrams, sent
    get_settings.cache_clear()


def _feed(monkeypatch, platform, posts):
    flag, _ = search.FINDERS[platform]
    monkeypatch.setitem(search.FINDERS, platform, (flag, lambda db: posts))


def test_relevant_post_becomes_draft_not_sent(env):
    db, mp, telegrams, sent = env
    _feed(mp, "threads", [{"id": "t1", "author": "ani", "text": "capek rekap investasi di excel", "url": "u"},
                          {"id": "t2", "author": "promo", "text": "sinyal saham hari ini", "url": "u"}])
    search.scan(db, "threads")
    assert db.lead(1)["status"] == "pending" and db.lead(2)["status"] == "skipped"
    assert sent == []  # tidak pernah otomatis
    assert telegrams[0][1][0][1] == "lead:ok:1"
    assert hunter.send_reply(db, 1).startswith("Balasan terkirim") and sent == ["t1"]


def test_instagram_is_manual(env):
    db, mp, telegrams, _ = env
    _feed(mp, "instagram", [{"id": "m1", "author": "akun Instagram", "text": "excel portofolio ribet", "url": "u"}])
    search.scan(db, "instagram")
    assert telegrams[0][1][0][1] == "lead:done:1"
    assert "tidak mengizinkan" in hunter.send_reply(db, 1)
    hunter.handle_callback(db)("done", 1)
    assert db.lead(1)["status"] == "replied"


def test_disabled_or_not_logged_in_skips(env, monkeypatch):
    db, mp, _, _ = env
    called = []
    flag, _ = search.FINDERS["youtube"]
    mp.setitem(search.FINDERS, "youtube", (flag, lambda db: called.append(1) or []))
    db.delete_token("youtube")
    assert search.scan(db, "youtube") == 0 and called == []


def test_prefilter():
    assert search._PREFILTER.search("Gimana cara nyatet saham biar nggak berantakan?")
    assert not search._PREFILTER.search("Mantap videonya bang")
