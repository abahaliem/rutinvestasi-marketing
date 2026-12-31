import pytest
from fastapi.testclient import TestClient

from rmkt import guardrails
from rmkt.config import get_settings
from rmkt.db import DB

TOKEN = "t" * 32


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("DASHBOARD_TOKEN", TOKEN)
    get_settings.cache_clear()
    from rmkt.web.api import create_app

    db = DB(get_settings().db_path)
    c = TestClient(create_app(db))
    c.headers["Authorization"] = f"Bearer {TOKEN}"
    c.db = db
    yield c
    get_settings.cache_clear()


def _thread(db, posts, status="draft"):
    from rmkt.pipeline import today
    return db.upsert_content(today().isoformat(), "x_thread", "topik", {"posts": posts}, status, [])


def test_requires_token(client):
    assert client.get("/api/summary", headers={"Authorization": "Bearer salah"}).status_code == 401
    assert client.get("/api/summary").status_code == 200


def test_summary_and_list(client):
    _thread(client.db, ["a", "b", "c"])
    s = client.get("/api/summary").json()
    assert len(s["today_content"]) == 1 and s["needs_attention"] == 1
    assert len(s["published_per_day"]) == 14
    assert client.get("/api/content?status=draft").json()["items"][0]["channel"] == "x_thread"


def test_edit_rechecks_guardrails(client):
    cid = _thread(client.db, ["a", "b", "c"])
    r = client.put(f"/api/content/{cid}", json={"payload": {"posts": ["modal 10 juta", "b", "c"]}}).json()
    assert r["status"] == "blocked" and r["issues"]
    r = client.put(f"/api/content/{cid}", json={"payload": {"posts": ["Mulai dari Rp. 100.000", "b", "c"]}}).json()
    assert r["status"] == "draft" and r["issues"] == []
    assert client.post(f"/api/content/{cid}/approve").json()["status"] == "approved"
    assert client.post(f"/api/content/{cid}/reject").json()["status"] == "rejected"


def test_published_content_is_locked(client):
    cid = _thread(client.db, ["a", "b", "c"], status="published")
    assert client.put(f"/api/content/{cid}", json={"payload": {"posts": ["x", "y", "z"]}}).status_code == 409


def test_lead_edit_blocks_bad_draft_and_skip(client):
    lid = client.db.add_lead("x", "1", "search", "https://x.com/a/status/1", "budi", "ribet nyatet")
    client.db.update_lead(lid, status="pending", draft="halo")
    assert client.put(f"/api/leads/{lid}", json={"draft": "pasti untung bro"}).status_code == 422
    assert client.put(f"/api/leads/{lid}", json={"draft": "Coba catat tiap bulan."}).status_code == 200
    assert client.get("/api/leads").json()["items"][0]["draft"] == "Coba catat tiap bulan."
    assert client.post(f"/api/leads/{lid}/skip").json()["status"] == "rejected"


def test_settings_hide_secrets(client):
    s = client.get("/api/settings").json()
    assert "dashboard_token" not in s and "llm_api_key" not in s
    assert all(TOKEN not in str(v) for v in s.values())


# ---------------- pagination ----------------

def _many_content(db, days):
    from datetime import timedelta

    from rmkt.pipeline import today
    for i in range(days):
        day = (today() - timedelta(days=i)).isoformat()
        db.upsert_content(day, "x_thread", f"topik {i}", {"posts": ["a"]}, "draft", [])
        db.upsert_content(day, "threads", f"topik {i}", {"posts": ["a"]}, "published", [])


def _many_leads(db, n):
    with db.conn() as c:
        for i in range(n):
            c.execute("INSERT INTO leads(platform,source_id,kind,url,author,text,status,created_at,updated_at) "
                      "VALUES('x',?,'search','','a','t','pending','2026-01-01','2026-01-01')", (str(i),))


def test_content_pages_cover_every_row_once(client):
    _many_content(client.db, 12)
    pages = [client.get(f"/api/content?per_page=10&page={p}").json() for p in (1, 2, 3)]
    assert [len(p["items"]) for p in pages] == [10, 10, 4]
    assert [p["page"] for p in pages] == [1, 2, 3]
    assert {p["total"] for p in pages} == {24}
    assert len({r["id"] for p in pages for r in p["items"]}) == 24


def test_content_total_follows_filter(client):
    _many_content(client.db, 12)
    r = client.get("/api/content?status=draft&channel=x_thread&per_page=5").json()
    assert r["total"] == 12 and len(r["items"]) == 5


def test_leads_pages_newest_first(client):
    _many_leads(client.db, 25)
    first = client.get("/api/leads?per_page=10").json()
    last = client.get("/api/leads?per_page=10&page=3").json()
    assert first["total"] == 25 and first["items"][0]["source_id"] == "24"
    assert [r["source_id"] for r in last["items"]] == ["4", "3", "2", "1", "0"]


def test_page_past_the_end_returns_last_page(client):
    """Item terakhir di halaman terakhir baru dikirim/dilewati: jangan tampilkan halaman kosong."""
    _many_leads(client.db, 11)
    r = client.get("/api/leads?per_page=5&page=9").json()
    assert r["page"] == 3 and len(r["items"]) == 1


@pytest.mark.parametrize("query", ["page=0&per_page=0", "page=-3&per_page=-1", "per_page=100000"])
def test_page_values_are_clamped(client, query):
    _many_leads(client.db, 120)
    r = client.get(f"/api/leads?{query}").json()
    assert r["page"] == 1 and 1 <= len(r["items"]) <= 100


def test_empty_list_is_page_one(client):
    assert client.get("/api/leads?page=4").json() == {"items": [], "total": 0, "page": 1, "per_page": 20}
