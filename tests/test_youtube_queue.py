"""Balasan YouTube: tanpa alamat situs (pernah hilang setelah terkirim) dan berjeda lewat antrean."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from rmkt import guardrails
from rmkt.config import get_settings
from rmkt.db import DB
from rmkt.leads import comments, hunter

TOKEN = "t" * 32


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("DASHBOARD_TOKEN", TOKEN)
    get_settings.cache_clear()
    db = DB(get_settings().db_path)
    db.save_token("youtube", {"access_token": "a", "user_id": "UCkita", "expires_at": 9_999_999_999})
    sent, alerts = [], []
    for p in ("youtube", "threads"):
        monkeypatch.setitem(comments.SOURCES, p, (p, None, lambda d, cid, t: sent.append(cid) or "r", 600))
    monkeypatch.setattr(hunter.telegram, "send", lambda text, **k: alerts.append(text))
    from rmkt.web.api import create_app
    c = TestClient(create_app(db))
    c.headers["Authorization"] = f"Bearer {TOKEN}"
    yield db, c, sent, alerts, monkeypatch
    get_settings.cache_clear()


def _lead(db, sid, draft="Mulai dari dana darurat dulu.", platform="youtube", kind="search"):
    i = db.add_lead(platform, sid, kind, "u", f"@{sid}", "teks")
    db.update_lead(i, status="pending", draft=draft)
    return i


def _age(db, minutes):
    """Geser waktu kirim terakhir ke masa lalu."""
    t = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(timespec="seconds")
    with db.conn() as c:
        c.execute("UPDATE leads SET updated_at=? WHERE status='replied'", (t,))


@pytest.mark.parametrize("text,found", [
    ("Cek izinnya di situs ojk.go.id.", True),
    ("Cek di kontak157.ojk.go.id atau telepon 157", True),
    ("Lihat https://contoh.example/a", True),
    ("Buka WWW.contoh.org ya", True),
    ("Coba rutinvestasi.com", True),
    ("Cek izinnya lewat kontak OJK 157.", False),
    ("Modal Rp. 1.000.000 cukup.Coba mulai kecil, mis. 5.5% setahun.", False),
])
def test_site_address_detected(text, found):
    assert bool(guardrails.check_no_links(text)) is found


def test_youtube_draft_with_site_is_held_other_platform_not(env):
    db, c, sent, *_ = env
    link = "Cek izinnya di ojk.go.id."
    yt, th = _lead(db, "a", link), _lead(db, "b", link, "threads")
    assert c.post(f"/api/leads/{yt}/send").status_code == 422
    assert "alamat situs" in hunter.handle_callback(db)("ok", yt)
    assert c.post(f"/api/leads/{th}/send").status_code == 200 and sent == ["b"]


def test_auto_reply_on_own_video_with_site_waits_for_human(env):
    db, _, sent, _, mp = env
    mp.setattr(comments, "draft", lambda *a: comments.CommentReply(action="reply", reason="r", text="Cek ojk.go.id"))
    row = {"payload": '{"title": "t"}'}
    comments._handle(db, "youtube", row, {"id": "k", "url": "u", "author": "A", "text": "tanya"}, 600)
    assert sent == [] and db.lead(1)["status"] == "pending"


def test_bulk_sends_one_and_queues_the_rest(env):
    db, c, sent, *_ = env
    ids = [_lead(db, s) for s in ("a", "b", "c")] + [_lead(db, "t", platform="threads")]
    r = c.post("/api/leads-bulk/send", json={"ids": ids}).json()
    assert sent == ["a", "t"] and (r["sent"], r["queued"]) == (2, 2)
    assert all(x["ok"] for x in r["results"])
    hunter.send_queued(db)
    assert sent == ["a", "t"]  # jeda belum lewat
    for want in ("b", "c"):
        _age(db, hunter.YOUTUBE_GAP_MINUTES + 1)
        hunter.send_queued(db)
        hunter.send_queued(db)
        assert sent[-1] == want
    assert sent == ["a", "t", "b", "c"]


def test_single_and_telegram_sends_also_queue_within_gap(env):
    db, c, sent, *_ = env
    a, b, d = (_lead(db, s) for s in ("a", "b", "d"))
    c.post(f"/api/leads/{a}/send")
    assert "antrean" in c.post(f"/api/leads/{b}/send").json()["message"]
    assert "antrean" in hunter.handle_callback(db)("ok", d)
    assert sent == ["a"] and db.lead(b)["status"] == db.lead(d)["status"] == "queued"
    _age(db, 60)
    e = _lead(db, "e")
    c.post(f"/api/leads/{e}/send")  # tidak menyerobot antrean
    assert sent == ["a"] and db.lead(e)["status"] == "queued"


def test_own_video_replies_do_not_delay_or_queue(env):
    db, c, sent, *_ = env
    a, b = _lead(db, "a", kind="comment"), _lead(db, "b")
    c.post(f"/api/leads/{a}/send")
    c.post(f"/api/leads/{b}/send")
    assert sent == ["a", "b"]


def test_queued_reply_can_be_cancelled(env):
    db, c, sent, *_ = env
    a, b = _lead(db, "a"), _lead(db, "b")
    c.post("/api/leads-bulk/send", json={"ids": [a, b]})
    assert c.post(f"/api/leads/{b}/unqueue").json()["status"] == "pending"
    assert c.post(f"/api/leads/{a}/unqueue").status_code == 409
    _age(db, 60)
    hunter.send_queued(db)
    assert sent == ["a"]


def test_failed_queue_item_returns_to_pending_and_next_continues(env):
    db, c, _, alerts, mp = env
    a, b, d = (_lead(db, s) for s in ("a", "b", "d"))
    c.post("/api/leads-bulk/send", json={"ids": [a, b, d]})
    _age(db, 60)
    ok = []

    def reply(_db, cid, t):
        if cid == "b":
            raise RuntimeError("komentar dimatikan")
        ok.append(cid)
        return "r"
    mp.setitem(comments.SOURCES, "youtube", ("youtube", None, reply, 600))
    hunter.send_queued(db)
    assert db.lead(b)["status"] == "pending" and "komentar dimatikan" in alerts[0]
    hunter.send_queued(db)
    assert ok == ["d"]


def test_queue_waits_while_youtube_logged_out(env):
    db, c, sent, *_ = env
    a, b = _lead(db, "a"), _lead(db, "b")
    c.post("/api/leads-bulk/send", json={"ids": [a, b]})
    _age(db, 60)
    with db.conn() as conn:
        conn.execute("DELETE FROM tokens")
    hunter.send_queued(db)
    assert sent == ["a"] and db.lead(b)["status"] == "queued"
