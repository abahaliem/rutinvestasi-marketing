"""Lead yang benar-benar ada: pertanyaan pemula di video yang ramai, bukan hanya keluhan mencatat."""
import httpx
import pytest
from fastapi.testclient import TestClient

from rmkt.config import get_settings
from rmkt.db import DB
from rmkt.leads import comments, hunter, search, watch

TOKEN = "t" * 32
BAD = "Modal 10 juta pasti untung."


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("DASHBOARD_TOKEN", TOKEN)
    monkeypatch.setenv("YOUTUBE_LEAD_SEARCH_ENABLED", "true")
    monkeypatch.setenv("THREADS_LEAD_SEARCH_ENABLED", "false")
    get_settings.cache_clear()
    db = DB(get_settings().db_path)
    for p in ("youtube", "threads"):
        db.save_token(p, {"access_token": "a", "user_id": "UCkita", "expires_at": 9_999_999_999})
    monkeypatch.setattr(search.telegram, "send", lambda *a, **k: None)
    monkeypatch.setattr(watch.telegram, "send", lambda *a, **k: None)
    monkeypatch.setattr(hunter, "score_post", lambda t: hunter.Score(relevant=True, score=8, reason="r"))
    monkeypatch.setattr(hunter, "draft_reply", lambda a, t, k: hunter.Reply(text="Mulai dari dana darurat dulu.",
                                                                          mentions_product=False))
    from rmkt.web.api import create_app
    c = TestClient(create_app(db))
    c.headers["Authorization"] = f"Bearer {TOKEN}"
    yield db, c, monkeypatch
    get_settings.cache_clear()


@pytest.mark.parametrize("text,ok", [
    ("Kak, aku baru mulai investasi bulan kemarin, kira-kira aman nggak?", True),
    ("Pakai aplikasi apa ya pak yang simple", True),
    ("Gimana cara nyatet saham biar nggak berantakan?", True),
    ("Gaji kecil mending nabung dulu atau reksa dana?", True),
    ("Mantap videonya bang", False),
    ("Apa kabar bang?", False),
    ("Belajar saham gimana? Daftar webinar di https://promo.example", False),  # promosi
])
def test_candidate_filter(text, ok):
    assert search.is_candidate(text) is ok


def test_youtube_search_reads_busy_videos_and_survives_one_failure(env):
    db, _, mp = env
    asked, read = [], []

    def get(url, params=None, **k):
        asked.append((url.rsplit("/", 1)[-1], params))
        if url.endswith("/search"):
            body = {"items": [{"id": {"videoId": v}} for v in ("sepi", "ramai", "mati")]}
        else:
            body = {"items": [{"id": "sepi", "statistics": {"commentCount": "0"}},
                              {"id": "ramai", "statistics": {"commentCount": "40"}},
                              {"id": "mati", "statistics": {"commentCount": "90"}}]}
        return httpx.Response(200, json=body)

    def read_comments(_db, vid):
        read.append(vid)
        if vid == "mati":
            raise RuntimeError("komentar dimatikan")
        q = {"author": "Rina", "text": "Pemula mulai reksa dana dari mana kak?", "url": "u"}
        return [{**q, "id": "c1", "own": False}, {**q, "id": "c2", "own": True}]
    mp.setattr(search.httpx, "get", get)
    mp.setattr(search.youtube, "youtube_comments", read_comments)
    assert [p["id"] for p in search.find_youtube(db)] == ["c1"]
    assert read == ["mati", "ramai"]  # paling ramai dulu, sekali saja, yang kosong dilewati
    assert all(p["order"] == "relevance" for name, p in asked if name == "search")


def test_scan_limits_ai_calls_and_continues_next_time(env):
    db, _, mp = env
    posts = [{"id": f"c{i}", "author": "a", "text": "mulai investasi gimana?", "url": "u"} for i in range(search.MAX_SCORED + 5)]
    mp.setitem(search.FINDERS, "youtube", ("youtube_lead_search_enabled", lambda db_: posts))
    n = []
    mp.setattr(hunter, "score_post", lambda t: n.append(1) or hunter.Score(relevant=False, score=1, reason="r"))
    search.scan(db, "youtube")
    assert len(n) == search.MAX_SCORED
    search.scan(db, "youtube")
    assert len(n) == len(posts)


def test_watch_drafts_one_finance_comment_per_account_per_day(env):
    db, _, mp = env
    posts = [{"id": "v0", "text": "Main padel bareng teman", "url": "u", "author": "Inf"},
             {"id": "v1", "text": "Cara mulai investasi", "url": "u", "author": "Inf"},
             {"id": "v2", "text": "Belajar saham", "url": "u", "author": "Inf"}]
    mp.setitem(watch.SOURCES, "youtube", ("youtube", lambda d, h: posts, lambda d, p: []))
    db.add_watch("youtube", "@inf")
    watch.scan_watchlist(db)
    watch.scan_watchlist(db)
    with db.conn() as c:
        assert [r["source_id"] for r in c.execute("SELECT source_id FROM leads")] == ["v1"]


def _lead(db, sid, draft, score=5):
    i = db.add_lead("youtube", sid, "search", "u", "a", "teks")
    db.update_lead(i, status="pending", draft=draft, score=score)
    return i


def test_unsafe_draft_is_flagged_and_never_sent(env):
    db, c, mp = env
    sent = []
    mp.setitem(comments.SOURCES, "youtube", ("youtube", None, lambda d, cid, t: sent.append(cid) or "r", 600))
    bad, good = _lead(db, "bad", BAD), _lead(db, "good", "Catat dulu per jenis aset.")
    items = {r["id"]: r for r in c.get("/api/leads").json()["items"]}
    assert items[bad]["issues"] and not items[good]["issues"]
    assert c.post(f"/api/leads/{bad}/send").status_code == 422
    r = c.post("/api/leads-bulk/send", json={"ids": [bad, good]}).json()
    assert r["sent"] == 1 and sent == ["good"]


def test_pending_shows_best_lead_first(env):
    db, c, _ = env
    a, b = _lead(db, "a", "x", 9), _lead(db, "b", "x", 6)
    assert [r["id"] for r in c.get("/api/leads").json()["items"]] == [a, b]
    assert [r["id"] for r in c.get("/api/leads?status=").json()["items"]] == [b, a]


def test_overview_explains_sources_and_suggests_channels(env):
    db, c, mp = env
    _lead(db, "a", "x")
    mp.setattr(search, "FINDERS", {"youtube": ("youtube_lead_search_enabled", lambda d: [])})
    search.scan_all(db)
    o = c.get("/api/leads/overview").json()
    src = {s["platform"]: s for s in o["sources"]}
    assert src["youtube"]["state"] == "active"
    assert src["threads"]["state"] == "off" and "App Review" in src["threads"]["note"]
    assert src["bluesky"]["state"] == "login"
    assert o["counts"] == {"pending": 1} and o["last_search"]
    first = o["suggestions"][0]
    c.post("/api/watchlist", json={k: first[k] for k in ("platform", "handle", "label")})
    assert first["handle"] not in [s["handle"] for s in c.get("/api/leads/overview").json()["suggestions"]]


def test_many_leads_do_not_flood_telegram(env):
    db, _, mp = env
    posts = [{"id": f"c{i}", "author": "a", "text": "mulai investasi gimana?", "url": "u"} for i in range(8)]
    mp.setitem(search.FINDERS, "youtube", ("youtube_lead_search_enabled", lambda db_: posts))
    out = []
    mp.setattr(search.telegram, "send", lambda text, **k: out.append(text))
    search.scan(db, "youtube")
    assert len(out) == search.MAX_ALERTS + 1 and "5 lead lain" in out[-1]


def test_telegram_button_also_holds_unsafe_draft(env):
    db, _, mp = env
    sent = []
    mp.setitem(comments.SOURCES, "youtube", ("youtube", None, lambda d, cid, t: sent.append(cid) or "r", 600))
    bad, good = _lead(db, "bad", BAD), _lead(db, "good", "Catat dulu per jenis aset.")
    press = hunter.handle_callback(db)
    assert "dashboard" in press("ok", bad) and db.lead(bad)["status"] == "pending"
    press("ok", good)
    assert sent == ["good"]
