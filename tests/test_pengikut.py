"""Laporan pengikut harian ke Telegram terhadap target."""
from datetime import date

import pytest

from rmkt import followers
from rmkt.config import get_settings
from rmkt.db import DB


@pytest.fixture
def env(tmp_path, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "follower_target", 1000)
    monkeypatch.setattr(s, "follower_target_date", "2027-02-02")
    db = DB(tmp_path / "t.db")
    for p in ("instagram", "facebook", "threads"):
        db.save_token(p, {"access_token": "rahasia"})
    counts, sent = {"instagram": 0, "facebook": 0, "threads": 0}, []

    def reader(p):
        def read(_db):
            if isinstance(counts[p], Exception):
                raise counts[p]
            return counts[p]
        return read
    monkeypatch.setattr(followers, "READERS", {p: reader(p) for p in counts})
    monkeypatch.setattr(followers.telegram, "send", sent.append)
    return db, counts, sent


def _run(env, day, monkeypatch, **new):
    db, counts, sent = env
    counts.update(new)
    monkeypatch.setattr(followers, "today", lambda: date.fromisoformat(day))
    followers.report(db)
    return sent[-1] if sent else ""


def test_report_shows_change_total_and_needed_pace(env, monkeypatch):
    _run(env, "2027-01-03", monkeypatch)
    text = _run(env, "2027-01-04", monkeypatch, instagram=12, threads=8)
    assert "Instagram: 12 (+12)" in text and "Facebook: 0 (0)" in text and "Threads: 8 (+8)" in text
    assert "Total: 20 dari 1.000" in text
    assert "29 hari lagi" in text and "34 per hari" in text  # 980 / 29, dibulatkan ke atas


def test_change_is_measured_from_last_known_number(env, monkeypatch):
    _run(env, "2027-01-03", monkeypatch, instagram=10)
    failed = _run(env, "2027-01-04", monkeypatch, instagram=RuntimeError("https://x?access_token=rahasia"))
    assert "Instagram: tidak terbaca, terakhir 10" in failed and "Total: 10 dari" in failed
    assert "rahasia" not in failed
    assert "Instagram: 7 (-3)" in _run(env, "2027-01-05", monkeypatch, instagram=7)


def test_rerun_on_same_day_keeps_comparison_with_previous_day(env, monkeypatch):
    _run(env, "2027-01-03", monkeypatch, instagram=10)
    _run(env, "2027-01-04", monkeypatch, instagram=12)
    assert "Instagram: 13 (+3)" in _run(env, "2027-01-04", monkeypatch, instagram=13)


def test_target_reached_or_date_passed(env, monkeypatch):
    assert "tercapai" in _run(env, "2027-01-20", monkeypatch, instagram=1000)
    assert "per hari" not in _run(env, "2027-02-10", monkeypatch, instagram=5)


def test_platform_not_logged_in_is_left_out(env, monkeypatch):
    db, _, sent = env
    for p in ("facebook", "threads"):
        with db.conn() as c:
            c.execute("DELETE FROM tokens WHERE platform=?", (p,))
    text = _run(env, "2027-01-03", monkeypatch)
    assert "Instagram" in text and "Facebook" not in text
    with db.conn() as c:
        c.execute("DELETE FROM tokens")
    sent.clear()
    assert _run(env, "2027-01-04", monkeypatch) == ""
