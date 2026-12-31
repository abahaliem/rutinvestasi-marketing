"""Pantauan influencer: draft saja, tidak pernah kirim otomatis; kirim massal hanya id terpilih."""
import pytest
from fastapi.testclient import TestClient

from rmkt.config import get_settings
from rmkt.db import DB
from rmkt.leads import comments, hunter, watch

TOKEN = "t" * 32


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("DASHBOARD_TOKEN", TOKEN)
    get_settings.cache_clear()
    db = DB(get_settings().db_path)
    db.save_token("youtube", {"access_token": "a", "user_id": "UCkita"})

    post = {"id": "vid1", "text": "Cara mulai investasi reksa dana", "url": "https://youtu.be/vid1", "author": "Influencer"}
    feed = [
        {"id": "c1", "author": "Rina", "text": "Aku bingung total portofolio aku berapa", "url": "u1"},
        {"id": "c2", "author": "Dodi", "text": "Mantap bang videonya", "url": "u2"},  # tersaring lokal
    ]
    monkeypatch.setitem(watch.SOURCES, "youtube", ("youtube", lambda db_, h: [post], lambda db_, p: list(feed)))
    scored = []
    monkeypatch.setattr(hunter, "score_post", lambda t: scored.append(t) or hunter.Score(relevant=True, score=8, reason="r"))
    monkeypatch.setattr(hunter, "draft_reply", lambda a, t, k: hunter.Reply(text=f"draft {k}", mentions_product=False))
    monkeypatch.setattr(watch.telegram, "send", lambda *a, **k: None)
    sent = []
    monkeypatch.setitem(comments.SOURCES, "youtube", ("youtube", None, lambda db_, cid, t: sent.append(cid) or "r", 600))
    monkeypatch.setattr(comments.youtube, "youtube_top_comment", lambda db_, vid, t: sent.append(vid) or "r")

    from rmkt.web.api import create_app
    c = TestClient(create_app(db))
    c.headers["Authorization"] = f"Bearer {TOKEN}"
    yield db, c, sent, scored
    get_settings.cache_clear()


def test_watch_creates_drafts_only(env):
    db, c, sent, scored = env
    c.post("/api/watchlist", json={"platform": "youtube", "handle": "https://www.youtube.com/@Influencer", "label": "Inf"})
    assert db.watchlist()[0]["handle"] == "@Influencer"
    watch.scan_watchlist(db)
    leads = {r["source_id"]: dict(r) for r in c.get("/api/leads?status=pending").json()["items"]}
    assert set(leads) == {"vid1", "c1"}  # komentar kita di post + komentar relevan
    assert leads["vid1"]["kind"] == "watch_post" and leads["c1"]["kind"] == "watch"
    assert sent == []  # tidak ada yang terkirim otomatis
    watch.scan_watchlist(db)
    assert scored == ["Aku bingung total portofolio aku berapa"]  # tidak dinilai ulang


def test_bulk_send_only_selected(env):
    db, c, sent, _ = env
    db.add_watch("youtube", "@Influencer")
    watch.scan_watchlist(db)
    ids = {r["source_id"]: r["id"] for r in c.get("/api/leads?status=pending").json()["items"]}
    r = c.post("/api/leads-bulk/send", json={"ids": [ids["vid1"]]}).json()
    assert r["sent"] == 1 and sent == ["vid1"]  # komentar baru di video
    assert c.post("/api/leads-bulk/skip", json={"ids": [ids["c1"]]}).json() == {"skipped": 1}
    assert db.lead(ids["c1"])["status"] == "rejected"


def test_watchlist_crud(env):
    _, c, _, _ = env
    assert c.post("/api/watchlist", json={"platform": "x", "handle": "@akun_investasi"}).json()[0]["handle"] == "akun_investasi"
    assert c.post("/api/watchlist", json={"platform": "x", "handle": "akun_investasi"}).status_code == 409
    wid = c.get("/api/watchlist").json()[0]["id"]
    assert c.patch(f"/api/watchlist/{wid}", json={"active": False}).json()[0]["active"] == 0
    assert c.delete(f"/api/watchlist/{wid}").json() == []
