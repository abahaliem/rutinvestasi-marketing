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
    assert client.get("/api/content?status=draft").json()[0]["channel"] == "x_thread"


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
    assert client.get("/api/leads").json()[0]["draft"] == "Coba catat tiap bulan."
    assert client.post(f"/api/leads/{lid}/skip").json()["status"] == "rejected"


def test_settings_hide_secrets(client):
    s = client.get("/api/settings").json()
    assert "dashboard_token" not in s and "llm_api_key" not in s
    assert all(TOKEN not in str(v) for v in s.values())
