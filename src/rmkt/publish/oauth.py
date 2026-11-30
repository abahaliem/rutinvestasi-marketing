"""Login OAuth resmi untuk X, TikTok, Threads, Facebook/Instagram (Meta), dan YouTube.

Login dilakukan SEKALI, lewat tombol "Login" di dashboard atau `rmkt auth <platform>`.
Pengguna sendiri yang login di halaman resmi platform; sistem hanya menerima kode OAuth
dari redirect, menukarnya dengan token, lalu memperbarui token sendiri (refresh token).
Password akun tidak pernah disimpan.

Setiap platform punya dua langkah:
- `auth_url(state, challenge)`: URL halaman login resmi.
- `finish(db, code, verifier)`: tukar kode dengan token, simpan, kembalikan pesan sukses.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass
from typing import Callable
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from ..config import get_settings
from ..db import DB

X_AUTH_URL = "https://x.com/i/oauth2/authorize"
X_TOKEN_URL = "https://api.x.com/2/oauth2/token"
X_SCOPES = "tweet.read tweet.write users.read media.write offline.access"

TT_AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
TT_TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
TT_SCOPES = "user.info.basic,video.publish,video.list"  # video.list: baca metrik video

TH_AUTH_URL = "https://threads.net/oauth/authorize"
TH_TOKEN_URL = "https://graph.threads.net/oauth/access_token"
TH_GRAPH = "https://graph.threads.com"
TH_SCOPES = ("threads_basic,threads_content_publish,threads_manage_replies,threads_read_replies,"
             "threads_keyword_search,threads_profile_discovery,threads_manage_insights")
TH_REFRESH_MARGIN = 7 * 86400  # perbarui token 7 hari sebelum kedaluwarsa

META_SCOPES = ",".join([
    "pages_show_list", "pages_read_engagement", "pages_manage_posts",
    "instagram_basic", "instagram_content_publish", "business_management",
    # balas komentar otomatis
    "instagram_manage_comments", "pages_manage_engagement", "pages_read_user_content",
    # metrik performa postingan
    "instagram_manage_insights",
])
NO_EXPIRY = 10 * 365 * 86400  # token Page dari token user jangka panjang tidak kedaluwarsa

YT_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
YT_TOKEN_URL = "https://oauth2.googleapis.com/token"
# youtube.force-ssl dibutuhkan untuk membaca dan membalas komentar.
YT_SCOPES = ("https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly "
             "https://www.googleapis.com/auth/youtube.force-ssl")

STATE_TTL = 15 * 60  # detik; login yang dimulai harus selesai dalam 15 menit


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
    return qs["code"][0].removesuffix("#_")


def _store(db: DB, platform: str, tok: dict) -> dict:
    tok = dict(tok)
    tok["expires_at"] = int(time.time()) + int(tok.get("expires_in", 3600)) - 120
    old = db.load_token(platform) or {}
    tok.setdefault("refresh_token", old.get("refresh_token"))
    for k in ("user_id", "username", "page_id"):
        if k in old and k not in tok:
            tok[k] = old[k]
    db.save_token(platform, tok)
    return tok


def _uri(platform: str) -> str:
    return get_settings().redirect_uri(platform)


# ------------------------------ X ------------------------------

def _x_auth() -> httpx.BasicAuth | None:
    s = get_settings()
    return httpx.BasicAuth(s.x_client_id, s.x_client_secret) if s.x_client_secret else None


def x_auth_url(state: str, challenge: str) -> str:
    return X_AUTH_URL + "?" + urlencode({
        "response_type": "code", "client_id": get_settings().x_client_id, "redirect_uri": _uri("x"),
        "scope": X_SCOPES, "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    })


def x_finish(db: DB, code: str, verifier: str) -> str:
    s = get_settings()
    r = httpx.post(X_TOKEN_URL, auth=_x_auth(), data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": _uri("x"),
        "code_verifier": verifier, "client_id": s.x_client_id,
    }, timeout=30)
    r.raise_for_status()
    tok = _store(db, "x", r.json())
    me = httpx.get("https://api.x.com/2/users/me", headers={"Authorization": f"Bearer {tok['access_token']}"},
                   timeout=30)
    me.raise_for_status()
    tok["user_id"], tok["username"] = me.json()["data"]["id"], me.json()["data"]["username"]
    db.save_token("x", tok)
    return f"Berhasil login ke X sebagai @{tok['username']}"


def x_token(db: DB) -> dict:
    tok = db.load_token("x")
    if not tok:
        raise NotLoggedIn("X belum login. Klik Login di dashboard atau jalankan: rmkt auth x")
    if time.time() < tok.get("expires_at", 0):
        return tok
    s = get_settings()
    r = httpx.post(X_TOKEN_URL, auth=_x_auth(), data={
        "grant_type": "refresh_token", "refresh_token": tok["refresh_token"], "client_id": s.x_client_id,
    }, timeout=30)
    r.raise_for_status()
    return _store(db, "x", r.json())


# ---------------------------- TikTok ----------------------------

def tiktok_auth_url(state: str, challenge: str) -> str:
    return TT_AUTH_URL + "?" + urlencode({
        "client_key": get_settings().tiktok_client_key, "scope": TT_SCOPES, "response_type": "code",
        "redirect_uri": _uri("tiktok"), "state": state,
    })


def tiktok_finish(db: DB, code: str, verifier: str) -> str:
    s = get_settings()
    r = httpx.post(TT_TOKEN_URL, data={
        "client_key": s.tiktok_client_key, "client_secret": s.tiktok_client_secret, "code": code,
        "grant_type": "authorization_code", "redirect_uri": _uri("tiktok"),
    }, headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=30)
    r.raise_for_status()
    data = r.json()
    if "access_token" not in data:
        raise RuntimeError(f"login TikTok gagal: {data.get('error_description') or data.get('error')}")
    tok = _store(db, "tiktok", data)
    try:
        me = httpx.get("https://open.tiktokapis.com/v2/user/info/", params={"fields": "display_name"},
                       headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=30)
        tok["username"] = me.json()["data"]["user"]["display_name"]
        db.save_token("tiktok", tok)
    except Exception:  # nama akun hanya untuk tampilan
        pass
    return "Berhasil login ke TikTok" + (f" sebagai {tok['username']}" if tok.get("username") else "")


def tiktok_token(db: DB) -> dict:
    tok = db.load_token("tiktok")
    if not tok:
        raise NotLoggedIn("TikTok belum login. Klik Login di dashboard atau jalankan: rmkt auth tiktok")
    if time.time() < tok.get("expires_at", 0):
        return tok
    s = get_settings()
    r = httpx.post(TT_TOKEN_URL, data={
        "client_key": s.tiktok_client_key, "client_secret": s.tiktok_client_secret,
        "grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
    }, headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=30)
    r.raise_for_status()
    return _store(db, "tiktok", r.json())


# ---------------------------- Threads ----------------------------

def threads_auth_url(state: str, challenge: str) -> str:
    return TH_AUTH_URL + "?" + urlencode({
        "client_id": get_settings().threads_app_id, "redirect_uri": _uri("threads"), "scope": TH_SCOPES,
        "response_type": "code", "state": state,
    })


def threads_finish(db: DB, code: str, verifier: str) -> str:
    s = get_settings()
    r = httpx.post(TH_TOKEN_URL, data={
        "client_id": s.threads_app_id, "client_secret": s.threads_app_secret, "code": code,
        "grant_type": "authorization_code", "redirect_uri": _uri("threads"),
    }, timeout=30)
    r.raise_for_status()
    r = httpx.get(TH_GRAPH + "/access_token", params={
        "grant_type": "th_exchange_token", "client_secret": s.threads_app_secret,
        "access_token": r.json()["access_token"],
    }, timeout=30)
    r.raise_for_status()
    tok = _threads_store(db, r.json())
    me = httpx.get(TH_GRAPH + "/v1.0/me", params={"fields": "id,username", "access_token": tok["access_token"]},
                   timeout=30)
    me.raise_for_status()
    tok["user_id"], tok["username"] = me.json()["id"], me.json()["username"]
    db.save_token("threads", tok)
    return f"Berhasil login ke Threads sebagai @{tok['username']}"


def _threads_store(db: DB, data: dict) -> dict:
    data = dict(data)
    data["expires_in"] = max(3600, int(data.get("expires_in", 5_184_000)) - TH_REFRESH_MARGIN)
    return _store(db, "threads", data)


def threads_token(db: DB) -> dict:
    tok = db.load_token("threads")
    if not tok:
        raise NotLoggedIn("Threads belum login. Klik Login di dashboard atau jalankan: rmkt auth threads")
    if time.time() < tok.get("expires_at", 0):
        return tok
    # Token jangka panjang Threads diperbarui dengan token itu sendiri (masih berlaku 7 hari).
    r = httpx.get(TH_GRAPH + "/refresh_access_token", params={
        "grant_type": "th_refresh_token", "access_token": tok["access_token"],
    }, timeout=30)
    r.raise_for_status()
    return _threads_store(db, r.json())


# ---------------------- Meta: Facebook Page + Instagram ----------------------

def meta_graph() -> str:
    return f"https://graph.facebook.com/{get_settings().meta_graph_version}"


def meta_auth_url(state: str, challenge: str) -> str:
    s = get_settings()
    return f"https://www.facebook.com/{s.meta_graph_version}/dialog/oauth?" + urlencode({
        "client_id": s.meta_app_id, "redirect_uri": _uri("meta"), "state": state,
        "scope": META_SCOPES, "response_type": "code",
    })


def meta_finish(db: DB, code: str, verifier: str) -> str:
    """Satu login Meta menghubungkan Facebook Page dan akun Instagram profesional yang ditautkan."""
    s = get_settings()
    g = meta_graph()
    r = httpx.get(g + "/oauth/access_token", params={
        "client_id": s.meta_app_id, "client_secret": s.meta_app_secret,
        "redirect_uri": _uri("meta"), "code": code,
    }, timeout=30)
    r.raise_for_status()
    r = httpx.get(g + "/oauth/access_token", params={
        "grant_type": "fb_exchange_token", "client_id": s.meta_app_id, "client_secret": s.meta_app_secret,
        "fb_exchange_token": r.json()["access_token"],
    }, timeout=30)
    r.raise_for_status()
    r = httpx.get(g + "/me/accounts", params={
        "fields": "id,name,access_token,instagram_business_account{id,username}",
        "access_token": r.json()["access_token"], "limit": 100,
    }, timeout=30)
    r.raise_for_status()
    pages = r.json().get("data", [])
    if not pages:
        raise RuntimeError("tidak ada Facebook Page yang diizinkan; ulangi login dan centang Page Rutinvestasi")
    page = _pick_page(pages, s.meta_page_id)

    _store(db, "facebook", {"access_token": page["access_token"], "expires_in": NO_EXPIRY,
                            "page_id": page["id"], "username": page["name"]})
    msg = f"Berhasil menghubungkan Facebook Page {page['name']}"
    ig = page.get("instagram_business_account")
    if ig:
        _store(db, "instagram", {"access_token": page["access_token"], "expires_in": NO_EXPIRY,
                                 "user_id": ig["id"], "username": ig.get("username"), "page_id": page["id"]})
        return msg + f" dan Instagram @{ig.get('username')}"
    return msg + ". Page ini belum ditautkan ke akun Instagram profesional, jadi Instagram belum terhubung."


def _pick_page(pages: list[dict], wanted: str) -> dict:
    if wanted:
        for p in pages:
            if p["id"] == wanted:
                return p
        raise RuntimeError(f"META_PAGE_ID {wanted} tidak ada di daftar Page yang diizinkan")
    if len(pages) == 1:
        return pages[0]
    names = ", ".join(f"{p['name']} (id {p['id']})" for p in pages)
    raise RuntimeError(f"ada {len(pages)} Page: {names}. Isi META_PAGE_ID di .env, lalu login ulang.")


def _meta_token(db: DB, platform: str) -> dict:
    tok = db.load_token(platform)
    if not tok:
        raise NotLoggedIn(f"{platform} belum login. Klik Login di dashboard atau jalankan: rmkt auth meta")
    return tok


def facebook_token(db: DB) -> dict:
    return _meta_token(db, "facebook")


def instagram_token(db: DB) -> dict:
    return _meta_token(db, "instagram")


# ---------------------------- YouTube ----------------------------

def youtube_auth_url(state: str, challenge: str) -> str:
    return YT_AUTH_URL + "?" + urlencode({
        "client_id": get_settings().youtube_client_id, "redirect_uri": _uri("youtube"), "response_type": "code",
        "scope": YT_SCOPES, "state": state, "access_type": "offline", "prompt": "consent",
        "code_challenge": challenge, "code_challenge_method": "S256",
    })


def youtube_finish(db: DB, code: str, verifier: str) -> str:
    s = get_settings()
    r = httpx.post(YT_TOKEN_URL, data={
        "client_id": s.youtube_client_id, "client_secret": s.youtube_client_secret, "code": code,
        "grant_type": "authorization_code", "redirect_uri": _uri("youtube"), "code_verifier": verifier,
    }, timeout=30)
    r.raise_for_status()
    tok = _store(db, "youtube", r.json())
    ch = httpx.get("https://www.googleapis.com/youtube/v3/channels", params={"part": "snippet", "mine": "true"},
                   headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=30)
    ch.raise_for_status()
    items = ch.json().get("items", [])
    if not items:
        raise RuntimeError("akun Google ini belum punya channel YouTube")
    tok["user_id"] = items[0]["id"]
    tok["username"] = items[0]["snippet"].get("customUrl") or items[0]["snippet"]["title"]
    db.save_token("youtube", tok)
    return f"Berhasil login ke YouTube: {tok['username']}"


def youtube_token(db: DB) -> dict:
    tok = db.load_token("youtube")
    if not tok:
        raise NotLoggedIn("YouTube belum login. Klik Login di dashboard atau jalankan: rmkt auth youtube")
    if time.time() < tok.get("expires_at", 0):
        return tok
    s = get_settings()
    r = httpx.post(YT_TOKEN_URL, data={
        "client_id": s.youtube_client_id, "client_secret": s.youtube_client_secret,
        "grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
    }, timeout=30)
    r.raise_for_status()
    return _store(db, "youtube", r.json())


# ---------------------------- registri ----------------------------

@dataclass(frozen=True)
class Provider:
    label: str
    auth_url: Callable[[str, str], str]
    finish: Callable[[DB, str, str], str]
    configured: Callable[[], bool]


PROVIDERS: dict[str, Provider] = {
    "x": Provider("X", x_auth_url, x_finish, lambda: bool(get_settings().x_client_id)),
    "tiktok": Provider("TikTok", tiktok_auth_url, tiktok_finish,
                       lambda: bool(get_settings().tiktok_client_key and get_settings().tiktok_client_secret)),
    "threads": Provider("Threads", threads_auth_url, threads_finish,
                        lambda: bool(get_settings().threads_app_id and get_settings().threads_app_secret)),
    "meta": Provider("Facebook & Instagram", meta_auth_url, meta_finish,
                     lambda: bool(get_settings().meta_app_id and get_settings().meta_app_secret)),
    "youtube": Provider("YouTube", youtube_auth_url, youtube_finish,
                        lambda: bool(get_settings().youtube_client_id and get_settings().youtube_client_secret)),
}
# Akun di dashboard -> penyedia login. Facebook dan Instagram lewat satu login Meta.
AUTH_FOR = {"x": "x", "tiktok": "tiktok", "threads": "threads", "instagram": "meta", "facebook": "meta",
            "meta": "meta", "youtube": "youtube"}


def begin_login(db: DB, platform: str) -> str:
    """Mulai login: simpan state + PKCE verifier sekali pakai, kembalikan URL login resmi."""
    provider = AUTH_FOR[platform]
    if not PROVIDERS[provider].configured():
        raise RuntimeError(f"kredensial app {PROVIDERS[provider].label} belum diisi di .env")
    verifier, challenge = _pkce()
    state = secrets.token_urlsafe(24)
    db.set(f"oauth_state:{state}", json.dumps({"provider": provider, "verifier": verifier, "ts": time.time()}))
    return PROVIDERS[provider].auth_url(state, challenge)


def complete_login(db: DB, provider: str, state: str, code: str) -> str:
    """Selesaikan login dari redirect. State hanya berlaku sekali dan 15 menit."""
    raw = db.pop(f"oauth_state:{state}") if state else None
    if not raw:
        raise ValueError("sesi login tidak dikenal atau sudah dipakai; klik Login lagi")
    st = json.loads(raw)
    if st["provider"] != provider:
        raise ValueError("sesi login tidak cocok dengan platform; klik Login lagi")
    if time.time() - st["ts"] > STATE_TTL:
        raise ValueError("sesi login kedaluwarsa; klik Login lagi")
    return PROVIDERS[provider].finish(db, code, st["verifier"])


def login_interactive(db: DB, platform: str) -> None:
    """Login lewat terminal: tempel URL hasil redirect (untuk server tanpa dashboard)."""
    provider = AUTH_FOR[platform]
    url = begin_login(db, platform)
    print(f"1) Buka URL ini di browser dan login ke akun {PROVIDERS[provider].label} Rutinvestasi:\n\n{url}\n")
    print("2) Setelah menyetujui, browser diarahkan ke redirect URI (halaman boleh gagal dimuat).")
    redirected = input("3) Tempel URL lengkap dari address bar di sini: ")
    qs = parse_qs(urlparse(redirected.strip()).query)
    if "error" in qs:
        raise ValueError(f"login ditolak: {qs['error'][0]}")
    print(complete_login(db, provider, qs.get("state", [""])[0], qs["code"][0].removesuffix("#_")))
