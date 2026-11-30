"""Kanal tambahan: Threads, Instagram, Facebook, YouTube."""
from rmkt.content.generator import check_channel, derive_payloads, video_caption

BASE = {
    "article": {},
    "x_thread": {"posts": ["Hook kuat", "Isi edukasi", "Follow untuk edukasi harian"]},
    "tiktok": {"hook": "Kenapa nilai aset kamu susah dipantau?", "scenes": [], "caption": "Catat semua aset",
               "hashtags": ["investasi", "#keuangan"]},
}


def test_derive_only_requested_channels():
    out = derive_payloads(BASE, ["threads", "youtube"])
    assert set(out) == {"threads", "youtube"}
    assert out["threads"]["posts"] == BASE["x_thread"]["posts"]
    assert out["youtube"]["title"].endswith("#Shorts")
    assert len(out["youtube"]["title"]) <= 100


def test_derived_payloads_pass_checks():
    out = derive_payloads(BASE, ["threads", "instagram", "facebook", "youtube"])
    for ch, p in out.items():
        assert check_channel(ch, p) == [], ch


def test_video_caption_normalises_hashtags():
    assert video_caption(BASE["tiktok"]) == "Catat semua aset #investasi #keuangan"


def test_threads_limit_and_guardrails():
    issues = check_channel("threads", {"posts": ["x" * 501, "Untung 10 juta pasti untung"]})
    assert any("terlalu panjang" in i for i in issues)
    assert any("nominal disingkat" in i for i in issues)
    assert any("ajakan/janji" in i for i in issues)


def test_youtube_title_required():
    issues = check_channel("youtube", {"caption": "ok", "hashtags": [], "title": " "})
    assert "judul YouTube kosong" in issues


def test_summary_lists_all_platforms(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from rmkt.config import get_settings
    from rmkt.db import DB

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("DASHBOARD_TOKEN", "t" * 32)
    get_settings.cache_clear()
    from rmkt.web.api import create_app

    db = DB(get_settings().db_path)
    db.save_token("instagram", {"access_token": "a", "username": "rutinvestasi"})
    c = TestClient(create_app(db))
    logins = c.get("/api/summary", headers={"Authorization": "Bearer " + "t" * 32}).json()["logins"]
    get_settings.cache_clear()
    assert list(logins) == ["x", "tiktok", "threads", "instagram", "facebook", "youtube", "bluesky"]
    assert logins["instagram"] == {"connected": True, "configured": False, "username": "rutinvestasi",
                                   "refreshable": False}
    assert logins["youtube"] == {"connected": False, "configured": False}


# ---------------- login lewat dashboard ----------------

def _app(tmp_path, monkeypatch, **env):
    from fastapi.testclient import TestClient

    from rmkt.config import get_settings
    from rmkt.db import DB

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("DASHBOARD_TOKEN", "t" * 32)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    from rmkt.web.api import create_app

    db = DB(get_settings().db_path)
    c = TestClient(create_app(db), follow_redirects=False)
    c.headers["Authorization"] = "Bearer " + "t" * 32
    c.db = db
    return c


def test_start_requires_app_credentials(tmp_path, monkeypatch):
    c = _app(tmp_path, monkeypatch)
    r = c.post("/api/oauth/youtube/start")
    assert r.status_code == 409 and "belum diisi" in r.json()["detail"]


def test_start_and_callback_flow(tmp_path, monkeypatch):
    from urllib.parse import parse_qs, urlparse

    from rmkt.publish import oauth

    c = _app(tmp_path, monkeypatch, META_APP_ID="1", META_APP_SECRET="s",
             DASHBOARD_PUBLIC_URL="https://mkt.example.com")
    url = c.post("/api/oauth/instagram/start").json()["url"]
    qs = parse_qs(urlparse(url).query)
    assert qs["redirect_uri"] == ["https://mkt.example.com/oauth/meta/callback"]
    state = qs["state"][0]

    seen = {}

    def fake_finish(db, code, verifier):
        seen["code"] = code
        db.save_token("facebook", {"access_token": "p", "username": "Rutinvestasi"})
        return "Berhasil menghubungkan Facebook Page Rutinvestasi"

    monkeypatch.setitem(oauth.PROVIDERS, "meta", oauth.Provider("Meta", oauth.meta_auth_url, fake_finish,
                                                               lambda: True))
    del c.headers["Authorization"]  # redirect dari platform tidak membawa token dashboard
    r = c.get(f"/oauth/meta/callback?state={state}&code=abc")
    assert r.status_code == 303
    assert parse_qs(urlparse(r.headers["location"]).query)["ok"] == ["1"]
    assert seen["code"] == "abc"

    # state sekali pakai
    r = c.get(f"/oauth/meta/callback?state={state}&code=abc")
    assert parse_qs(urlparse(r.headers["location"]).query)["ok"] == ["0"]


def test_callback_rejects_unknown_state(tmp_path, monkeypatch):
    from urllib.parse import parse_qs, urlparse

    c = _app(tmp_path, monkeypatch)
    r = c.get("/oauth/x/callback?state=palsu&code=abc")
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["ok"] == ["0"] and "tidak dikenal" in q["msg"][0]


def test_disconnect_meta_removes_both(tmp_path, monkeypatch):
    c = _app(tmp_path, monkeypatch)
    c.db.save_token("facebook", {"access_token": "a"})
    c.db.save_token("instagram", {"access_token": "a"})
    assert c.delete("/api/oauth/instagram").json() == {"disconnected": ["facebook", "instagram"]}
    assert c.db.load_token("facebook") is None and c.db.load_token("instagram") is None


def _tiktok_settings(monkeypatch, tiktok):
    monkeypatch.setattr(tiktok, "get_settings",
                        lambda: type("S", (), {"tiktok_privacy_level": "PUBLIC_TO_EVERYONE"})())


def test_tiktok_falls_back_to_private_when_unaudited(tmp_path, monkeypatch):
    from rmkt.publish import tiktok

    _tiktok_settings(monkeypatch, tiktok)
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x" * 10)
    sent = []

    def fake_post(self, path, body):
        if path.endswith("creator_info/query/"):
            return {"privacy_level_options": ["PUBLIC_TO_EVERYONE", "SELF_ONLY"]}
        sent.append(body["post_info"]["privacy_level"])
        if body["post_info"]["privacy_level"] != "SELF_ONLY":
            raise RuntimeError("TikTok init gagal: " + tiktok.UNAUDITED)
        return {"publish_id": "p1", "upload_url": "https://up"}

    class Ok:
        def raise_for_status(self):
            pass

    monkeypatch.setattr(tiktok.TikTokClient, "_post", fake_post)
    monkeypatch.setattr(tiktok.TikTokClient, "wait", lambda self, pid: "123")
    monkeypatch.setattr(tiktok.httpx, "put", lambda *a, **k: Ok())
    assert tiktok.TikTokClient(None).publish_video(video, "judul") == "123"
    assert sent == ["PUBLIC_TO_EVERYONE", "SELF_ONLY"]


def test_tiktok_other_errors_not_hidden(tmp_path, monkeypatch):
    import pytest

    from rmkt.publish import tiktok

    _tiktok_settings(monkeypatch, tiktok)
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")

    def fake_post(self, path, body):
        if path.endswith("creator_info/query/"):
            return {}
        raise RuntimeError("TikTok gagal: spam_risk_too_many_posts")

    monkeypatch.setattr(tiktok.TikTokClient, "_post", fake_post)
    with pytest.raises(RuntimeError, match="spam_risk"):
        tiktok.TikTokClient(None).publish_video(video, "judul")
