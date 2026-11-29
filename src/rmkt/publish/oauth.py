"""Login OAuth resmi untuk X dan TikTok.

Login dilakukan SEKALI lewat `rmkt auth x` / `rmkt auth tiktok`. Setelah itu sistem
memperbarui token sendiri (refresh token), jadi tidak perlu login ulang dan
password akun tidak pernah disimpan.
"""
from __future__ import annotations

import base64
import hashlib
import secrets
import time
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from ..config import get_settings
from ..db import DB

X_AUTH_URL = "https://x.com/i/oauth2/authorize"
X_TOKEN_URL = "https://api.x.com/2/oauth2/token"
X_SCOPES = "tweet.read tweet.write users.read offline.access"

TT_AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
TT_TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
TT_SCOPES = "user.info.basic,video.publish"


class NotLoggedIn(RuntimeError):
    pass


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def _code_from_redirect(redirected_url: str, expected_state: str) -> str:
    qs = parse_qs(urlparse(redirected_url.strip()).query)
    if qs.get("state", [""])[0] != expected_state:
        raise ValueError("state tidak cocok; ulangi proses login")
    if "error" in qs:
        raise ValueError(f"login ditolak: {qs['error'][0]}")
    return qs["code"][0]


def _store(db: DB, platform: str, tok: dict) -> dict:
    tok = dict(tok)
    tok["expires_at"] = int(time.time()) + int(tok.get("expires_in", 3600)) - 120
    old = db.load_token(platform) or {}
    tok.setdefault("refresh_token", old.get("refresh_token"))
    for k in ("user_id", "username"):
        if k in old and k not in tok:
            tok[k] = old[k]
    db.save_token(platform, tok)
    return tok


# ------------------------------ X ------------------------------

def _x_auth() -> httpx.BasicAuth | None:
    s = get_settings()
    return httpx.BasicAuth(s.x_client_id, s.x_client_secret) if s.x_client_secret else None


def x_login_interactive(db: DB) -> dict:
    s = get_settings()
    verifier, challenge = _pkce()
    state = secrets.token_urlsafe(16)
    url = X_AUTH_URL + "?" + urlencode({
        "response_type": "code", "client_id": s.x_client_id, "redirect_uri": s.x_redirect_uri,
        "scope": X_SCOPES, "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    })
    print("1) Buka URL ini di browser dan login ke akun X Rutinvestasi:\n\n" + url + "\n")
    print("2) Setelah menyetujui, browser diarahkan ke redirect URI (halaman boleh gagal dimuat).")
    redirected = input("3) Tempel URL lengkap dari address bar di sini: ")
    code = _code_from_redirect(redirected, state)
    r = httpx.post(X_TOKEN_URL, auth=_x_auth(), data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": s.x_redirect_uri,
        "code_verifier": verifier, "client_id": s.x_client_id,
    }, timeout=30)
    r.raise_for_status()
    tok = _store(db, "x", r.json())
    me = httpx.get("https://api.x.com/2/users/me", headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=30)
    me.raise_for_status()
    tok["user_id"], tok["username"] = me.json()["data"]["id"], me.json()["data"]["username"]
    db.save_token("x", tok)
    print(f"Berhasil login sebagai @{tok['username']}")
    return tok


def x_token(db: DB) -> dict:
    tok = db.load_token("x")
    if not tok:
        raise NotLoggedIn("X belum login. Jalankan: rmkt auth x")
    if time.time() < tok.get("expires_at", 0):
        return tok
    s = get_settings()
    r = httpx.post(X_TOKEN_URL, auth=_x_auth(), data={
        "grant_type": "refresh_token", "refresh_token": tok["refresh_token"], "client_id": s.x_client_id,
    }, timeout=30)
    r.raise_for_status()
    return _store(db, "x", r.json())


# ---------------------------- TikTok ----------------------------

def tiktok_login_interactive(db: DB) -> dict:
    s = get_settings()
    state = secrets.token_urlsafe(16)
    url = TT_AUTH_URL + "?" + urlencode({
        "client_key": s.tiktok_client_key, "scope": TT_SCOPES, "response_type": "code",
        "redirect_uri": s.tiktok_redirect_uri, "state": state,
    })
    print("1) Buka URL ini di browser dan login ke akun TikTok Rutinvestasi:\n\n" + url + "\n")
    redirected = input("2) Tempel URL lengkap hasil redirect di sini: ")
    code = _code_from_redirect(redirected, state)
    r = httpx.post(TT_TOKEN_URL, data={
        "client_key": s.tiktok_client_key, "client_secret": s.tiktok_client_secret, "code": code,
        "grant_type": "authorization_code", "redirect_uri": s.tiktok_redirect_uri,
    }, headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=30)
    r.raise_for_status()
    data = r.json()
    if "access_token" not in data:
        raise RuntimeError(f"login TikTok gagal: {data}")
    tok = _store(db, "tiktok", data)
    print("Berhasil login ke TikTok")
    return tok


def tiktok_token(db: DB) -> dict:
    tok = db.load_token("tiktok")
    if not tok:
        raise NotLoggedIn("TikTok belum login. Jalankan: rmkt auth tiktok")
    if time.time() < tok.get("expires_at", 0):
        return tok
    s = get_settings()
    r = httpx.post(TT_TOKEN_URL, data={
        "client_key": s.tiktok_client_key, "client_secret": s.tiktok_client_secret,
        "grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
    }, headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=30)
    r.raise_for_status()
    return _store(db, "tiktok", r.json())
