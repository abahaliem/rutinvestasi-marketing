"""Balas otomatis komentar: keputusan AI, pengaman, dan batas."""
import pytest

from rmkt.config import get_settings
from rmkt.db import DB
from rmkt.leads import comments


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("COMMENT_AUTOREPLY", "true")
    get_settings.cache_clear()
    db = DB(get_settings().db_path)
    db.save_token("instagram", {"access_token": "a", "username": "rutinvestasi"})
    from rmkt.pipeline import today
    cid = db.upsert_content(today().isoformat(), "instagram", "topik",
                            {"caption": "Rajin investasi tapi nggak tahu totalnya?", "hashtags": []},
                            "published", [])
    db.update_content(cid, external_id="IGMEDIA")

    sent, telegrams, feed, decisions = [], [], [], {}
    monkeypatch.setattr(comments.telegram, "send", lambda *a, **k: telegrams.append(a[0]))

    def fake_reply(db_, comment_id, text):
        sent.append((comment_id, text))
        return f"r-{comment_id}"

    monkeypatch.setitem(comments.SOURCES, "instagram",
                        ("instagram", lambda db_, mid: list(feed), fake_reply, 600))
    monkeypatch.setattr(comments, "draft",
                        lambda post, author, text, limit: decisions[text])
    yield db, feed, decisions, sent, telegrams
    get_settings.cache_clear()


def _c(id_, text, author="budi", own=False):
    return {"id": id_, "author": author, "text": text, "own": own, "url": ""}


def test_auto_reply_natural_comment(env):
    db, feed, decisions, sent, telegrams = env
    feed.append(_c("c1", "Iya nih, aku juga bingung totalnya berapa"))
    decisions["Iya nih, aku juga bingung totalnya berapa"] = comments.CommentReply(
        action="reply", reason="curhat", text="Wajar banget, apalagi kalau asetnya kepencar. Coba jumlahin sebulan sekali dulu.")
    comments.scan_comments(db)
    assert sent == [("c1", "Wajar banget, apalagi kalau asetnya kepencar. Coba jumlahin sebulan sekali dulu.")]
    assert db.lead(1)["status"] == "replied"
    comments.scan_comments(db)  # komentar yang sama tidak dibalas dua kali
    assert len(sent) == 1


def test_skip_own_and_spam(env):
    db, feed, decisions, sent, _ = env
    feed += [_c("c2", "balasan kami", author="rutinvestasi", own=True), _c("c3", "cek bio aku ya kak")]
    decisions["cek bio aku ya kak"] = comments.CommentReply(action="skip", reason="promosi", text="")
    comments.scan_comments(db)
    assert sent == []
    assert db.lead(1)["status"] == "skipped"


def test_escalate_goes_to_human(env):
    db, feed, decisions, sent, telegrams = env
    feed.append(_c("c4", "Saldo saya hilang di aplikasi!"))
    decisions["Saldo saya hilang di aplikasi!"] = comments.CommentReply(
        action="escalate", reason="keluhan akun", text="Maaf banget ya, boleh DM kami detailnya?")
    comments.scan_comments(db)
    assert sent == [] and db.lead(1)["status"] == "pending"
    assert "perlu dicek" in telegrams[-1]
    assert comments.send(db, 1).startswith("Balasan terkirim")  # setelah disetujui manusia


def test_guardrail_blocks_auto_reply(env):
    db, feed, decisions, sent, _ = env
    feed.append(_c("c5", "Saham apa yang bagus?"))
    decisions["Saham apa yang bagus?"] = comments.CommentReply(
        action="reply", reason="tanya", text="Beli sekarang aja, pasti untung 10 juta")
    comments.scan_comments(db)
    assert sent == [] and db.lead(1)["status"] == "pending"


def test_per_author_limit(env):
    db, feed, decisions, sent, _ = env
    for i in range(5):
        text = f"komentar {i}"
        feed.append(_c(f"k{i}", text))
        decisions[text] = comments.CommentReply(action="reply", reason="ok", text=f"balasan {i}")
    comments.scan_comments(db)
    assert len(sent) == comments.MAX_PER_AUTHOR_24H
