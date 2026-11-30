"""Bluesky (AT Protocol) lewat OAuth resmi: PAR + PKCE + DPoP, tanpa menyimpan password.

Alur login (tombol Login di dashboard -> handle -> halaman login Bluesky):
1. Handle -> DID -> dokumen DID -> PDS -> Authorization Server (metadata well-known).
2. Pushed Authorization Request (PAR) dengan PKCE, DPoP, dan `login_hint`.
3. Pengguna login & menyetujui di halaman resmi Bluesky, lalu diarahkan ke
   `/oauth/bluesky/callback`. State acak sekali pakai (15 menit) dicek, `iss` harus cocok.
4. Kode ditukar token; `sub` (DID) wajib sama dengan akun yang diminta.

Jenis klien:
- Server publik (DASHBOARD_PUBLIC_URL https): klien *confidential*. Metadata di
  `/oauth/bluesky/client-metadata.json`, kunci publik di `/oauth/bluesky/jwks.json`, dan setiap
  permintaan token membawa client assertion ES256 (`private_key_jwt`). Sesi bisa bertahan lama.
- Lokal (DASHBOARD_PUBLIC_URL http://localhost / 127.0.0.1): klien *loopback* sesuai pengecualian
  pengembangan di spesifikasi AT Protocol. Sesi lebih pendek; untuk mencoba di komputer sendiri.

Semua permintaan ke PDS memakai `Authorization: DPoP <token>` + bukti DPoP (dengan `ath`).
Kunci klien disimpan di DATA_DIR/bluesky_client_key.pem; kunci DPoP per sesi di database lokal.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import urlencode, urlparse

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from ..config import get_settings
from ..db import DB
from .oauth import STATE_TTL, NotLoggedIn, _pkce

log = logging.getLogger(__name__)

SCOPE = "atproto transition:generic"
POST_LIMIT = 300  # batas grafem per post Bluesky
RESOLVER = "https://bsky.social"
PLC = "https://plc.directory"
CLIENT_KID = "rmkt-1"


# ------------------------------------------------------------------ kunci & JWT (ES256)

def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _new_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


def _pem(key: ec.EllipticCurvePrivateKey) -> str:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()


def _load(pem: str) -> ec.EllipticCurvePrivateKey:
    return serialization.load_pem_private_key(pem.encode(), password=None)  # type: ignore[return-value]


def _public_jwk(key: ec.EllipticCurvePrivateKey) -> dict:
    nums = key.public_key().public_numbers()
    return {"kty": "EC", "crv": "P-256", "x": _b64u(nums.x.to_bytes(32, "big")),
            "y": _b64u(nums.y.to_bytes(32, "big"))}


def _sign(key: ec.EllipticCurvePrivateKey, header: dict, payload: dict) -> str:
    signing_input = (_b64u(json.dumps(header, separators=(",", ":")).encode()) + "."
                     + _b64u(json.dumps(payload, separators=(",", ":")).encode()))
    r, s = decode_dss_signature(key.sign(signing_input.encode(), ec.ECDSA(hashes.SHA256())))
    return signing_input + "." + _b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))


# ------------------------------------------------------------------ identitas klien

def _base() -> str:
    return get_settings().dashboard_public_url.rstrip("/")


def is_loopback() -> bool:
    return urlparse(_base()).hostname in ("localhost", "127.0.0.1")


def redirect_uri() -> str:
    if is_loopback():  # spesifikasi: redirect loopback memakai IP 127.0.0.1, bukan "localhost"
        port = urlparse(_base()).port
        return f"http://127.0.0.1{':' + str(port) if port else ''}/oauth/bluesky/callback"
    return f"{_base()}/oauth/bluesky/callback"


def client_id() -> str:
    if is_loopback():
        return "http://localhost?" + urlencode({"redirect_uri": redirect_uri(), "scope": SCOPE})
    return f"{_base()}/oauth/bluesky/client-metadata.json"


def client_key() -> ec.EllipticCurvePrivateKey:
    """Kunci autentikasi klien (confidential). Dibuat sekali, disimpan di DATA_DIR (tidak di-commit)."""
    path = get_settings().data_dir / "bluesky_client_key.pem"
    if not path.exists():
        path.write_text(_pem(_new_key()), encoding="utf-8")
    return _load(path.read_text(encoding="utf-8"))


def jwks() -> dict:
    return {"keys": [{**_public_jwk(client_key()), "kid": CLIENT_KID, "use": "sig", "alg": "ES256"}]}


def client_metadata() -> dict:
    return {
        "client_id": client_id(),
        "client_name": "Rutinvestasi Marketing",
        "client_uri": _base(),
        "application_type": "web",
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "redirect_uris": [redirect_uri()],
        "scope": SCOPE,
        "token_endpoint_auth_method": "private_key_jwt",
        "token_endpoint_auth_signing_alg": "ES256",
        "jwks_uri": f"{_base()}/oauth/bluesky/jwks.json",
        "dpop_bound_access_tokens": True,
    }


def _client_auth(issuer: str) -> dict:
    if is_loopback():
        return {"client_id": client_id()}
    now = int(time.time())
    assertion = _sign(client_key(), {"alg": "ES256", "kid": CLIENT_KID},
                      {"iss": client_id(), "sub": client_id(), "aud": issuer, "jti": str(uuid.uuid4()),
                       "iat": now, "exp": now + 300})
    return {"client_id": client_id(),
            "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
            "client_assertion": assertion}


# ------------------------------------------------------------------ DPoP

_nonces: dict[str, str] = {}  # nonce DPoP per server (origin); berumur pendek, cukup di memori


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


def _dpop_proof(key: ec.EllipticCurvePrivateKey, method: str, url: str, access_token: str | None) -> str:
    payload = {"jti": secrets.token_urlsafe(16), "htm": method, "htu": url.split("?")[0], "iat": int(time.time())}
    nonce = _nonces.get(_origin(url))
    if nonce:
        payload["nonce"] = nonce
    if access_token:
        payload["ath"] = _b64u(hashlib.sha256(access_token.encode()).digest())
    return _sign(key, {"typ": "dpop+jwt", "alg": "ES256", "jwk": _public_jwk(key)}, payload)


def _needs_nonce(r: httpx.Response) -> bool:
    if r.status_code not in (400, 401):
        return False
    if "use_dpop_nonce" in r.headers.get("www-authenticate", ""):
        return True
    try:
        return r.json().get("error") == "use_dpop_nonce"
    except ValueError:
        return False


def _dpop(method: str, url: str, key: ec.EllipticCurvePrivateKey, access_token: str | None = None,
          **kw) -> httpx.Response:
    """Kirim permintaan dengan bukti DPoP; ulangi sekali bila server meminta nonce baru."""
    for _ in range(2):
        headers = {**kw.pop("headers", {}), "DPoP": _dpop_proof(key, method, url, access_token)}
        if access_token:
            headers["Authorization"] = f"DPoP {access_token}"
        r = httpx.request(method, url, headers=headers, timeout=30, **kw)
        nonce = r.headers.get("dpop-nonce")
        if nonce:
            _nonces[_origin(url)] = nonce
        if not _needs_nonce(r):
            return r
        kw["headers"] = {k: v for k, v in headers.items() if k not in ("DPoP", "Authorization")}
    return r


# ------------------------------------------------------------------ resolusi identitas

def resolve_did(handle_or_did: str) -> str:
    h = handle_or_did.strip().lstrip("@").removeprefix("https://bsky.app/profile/").strip("/")
    if h.startswith("did:"):
        return h
    r = httpx.get(f"{RESOLVER}/xrpc/com.atproto.identity.resolveHandle", params={"handle": h}, timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(f"handle Bluesky '{h}' tidak ditemukan")
    return r.json()["did"]


def did_document(did: str) -> dict:
    if did.startswith("did:plc:"):
        url = f"{PLC}/{did}"
    elif did.startswith("did:web:"):
        url = f"https://{did.removeprefix('did:web:')}/.well-known/did.json"
    else:
        raise RuntimeError(f"jenis DID tidak didukung: {did}")
    r = httpx.get(url, timeout=30)
    r.raise_for_status()
    return r.json()


def pds_of(doc: dict) -> str:
    for svc in doc.get("service", []):
        if svc.get("id", "").endswith("#atproto_pds"):
            return svc["serviceEndpoint"].rstrip("/")
    raise RuntimeError("dokumen DID tidak punya PDS")


def handle_of(doc: dict) -> str:
    for aka in doc.get("alsoKnownAs", []):
        if aka.startswith("at://"):
            return aka.removeprefix("at://")
    return doc.get("id", "")


def auth_server(pds: str) -> dict:
    r = httpx.get(f"{pds}/.well-known/oauth-protected-resource", timeout=30)
    r.raise_for_status()
    issuer = r.json()["authorization_servers"][0].rstrip("/")
    m = httpx.get(f"{issuer}/.well-known/oauth-authorization-server", timeout=30)
    m.raise_for_status()
    meta = m.json()
    if meta.get("issuer", "").rstrip("/") != issuer:
        raise RuntimeError("metadata Authorization Server Bluesky tidak valid (issuer tidak cocok)")
    return meta


# ------------------------------------------------------------------ login

def begin_login(db: DB, handle: str) -> str:
    did = resolve_did(handle)
    pds = pds_of(did_document(did))
    meta = auth_server(pds)
    dpop_key = _new_key()
    verifier, challenge = _pkce()
    state = secrets.token_urlsafe(24)
    r = _dpop("POST", meta["pushed_authorization_request_endpoint"], dpop_key, data={
        "response_type": "code", "code_challenge": challenge, "code_challenge_method": "S256",
        "state": state, "redirect_uri": redirect_uri(), "scope": SCOPE, "login_hint": handle.strip().lstrip("@"),
        **_client_auth(meta["issuer"]),
    })
    if r.status_code >= 400:
        raise RuntimeError(f"Bluesky menolak permintaan login: {r.text[:300]}")
    db.set(f"oauth_state:{state}", json.dumps({
        "provider": "bluesky", "verifier": verifier, "ts": time.time(), "did": did, "pds": pds,
        "issuer": meta["issuer"], "token_endpoint": meta["token_endpoint"], "dpop_key": _pem(dpop_key),
    }))
    return meta["authorization_endpoint"] + "?" + urlencode({"client_id": client_id(),
                                                            "request_uri": r.json()["request_uri"]})


def _save_tokens(db: DB, data: dict, st: dict, handle: str) -> dict:
    tok = {
        "access_token": data["access_token"], "refresh_token": data.get("refresh_token"),
        "expires_at": int(time.time()) + int(data.get("expires_in", 300)) - 60,
        "user_id": st["did"], "username": handle, "pds": st["pds"], "issuer": st["issuer"],
        "token_endpoint": st["token_endpoint"], "dpop_key": st["dpop_key"],
    }
    db.save_token("bluesky", tok)
    return tok


def complete_login(db: DB, state: str, code: str, iss: str) -> str:
    raw = db.pop(f"oauth_state:{state}") if state else None
    if not raw:
        raise ValueError("sesi login tidak dikenal atau sudah dipakai; klik Login lagi")
    st = json.loads(raw)
    if st.get("provider") != "bluesky":
        raise ValueError("sesi login tidak cocok dengan platform; klik Login lagi")
    if time.time() - st["ts"] > STATE_TTL:
        raise ValueError("sesi login kedaluwarsa; klik Login lagi")
    if iss.rstrip("/") != st["issuer"].rstrip("/"):
        raise ValueError("penerbit (iss) tidak cocok; login dibatalkan")
    r = _dpop("POST", st["token_endpoint"], _load(st["dpop_key"]), data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri(),
        "code_verifier": st["verifier"], **_client_auth(st["issuer"]),
    })
    if r.status_code >= 400:
        raise RuntimeError(f"penukaran kode Bluesky gagal (HTTP {r.status_code})")
    data = r.json()
    if data.get("sub") != st["did"]:  # wajib menurut spesifikasi: akun harus yang diminta
        raise ValueError("akun yang login berbeda dengan handle yang diminta")
    if "atproto" not in data.get("scope", "").split():
        raise ValueError("izin 'atproto' tidak diberikan")
    handle = handle_of(did_document(st["did"]))
    _save_tokens(db, data, st, handle)
    return f"Berhasil login ke Bluesky sebagai @{handle}"


def token(db: DB, force_refresh: bool = False) -> dict:
    tok = db.load_token("bluesky")
    if not tok:
        raise NotLoggedIn("Bluesky belum login. Klik Login di dashboard.")
    if not force_refresh and time.time() < tok.get("expires_at", 0):
        return tok
    if not tok.get("refresh_token"):
        raise NotLoggedIn("Sesi Bluesky habis. Klik Login ulang di dashboard.")
    r = _dpop("POST", tok["token_endpoint"], _load(tok["dpop_key"]), data={
        "grant_type": "refresh_token", "refresh_token": tok["refresh_token"], **_client_auth(tok["issuer"]),
    })
    if r.status_code >= 400:
        raise NotLoggedIn("Sesi Bluesky habis. Klik Login ulang di dashboard.")
    data = r.json()
    if data.get("sub") and data["sub"] != tok["user_id"]:
        raise NotLoggedIn("Token Bluesky tidak cocok dengan akun; login ulang.")
    return _save_tokens(db, data, {k: tok[k] for k in ("pds", "issuer", "token_endpoint", "dpop_key")}
                        | {"did": tok["user_id"]}, tok["username"])


def _xrpc(db: DB, method: str, nsid: str, *, params: dict | None = None, body: dict | None = None) -> dict:
    """Panggilan XRPC ke PDS dengan token DPoP; perbarui token sekali bila ditolak."""
    for attempt in range(2):
        tok = token(db, force_refresh=attempt == 1)
        r = _dpop(method, f"{tok['pds']}/xrpc/{nsid}", _load(tok["dpop_key"]), tok["access_token"],
                  params=params, json=body)
        if r.status_code == 401 and attempt == 0:
            continue
        if r.status_code >= 400:
            raise RuntimeError(f"Bluesky {nsid} gagal: {r.text[:300]}")
        return r.json()
    raise RuntimeError(f"Bluesky {nsid} gagal: token ditolak")


# ------------------------------------------------------------------ klien

class BlueskyClient:
    def __init__(self, db: DB):
        self.db = db

    def _get(self, nsid: str, **params) -> dict:
        return _xrpc(self.db, "GET", nsid, params=params)

    @staticmethod
    def url(post: dict) -> str:
        rkey = post["uri"].rsplit("/", 1)[-1]
        return f"https://bsky.app/profile/{post['author']['handle']}/post/{rkey}"

    @classmethod
    def simple(cls, post: dict) -> dict:
        """Bentuk seragam: {"id", "author", "text", "url"}; id = AT URI post."""
        return {"id": post["uri"], "author": post["author"]["handle"],
                "text": (post.get("record") or {}).get("text", ""), "url": cls.url(post)}

    def search(self, q: str, since: datetime, limit: int = 25) -> list[dict]:
        data = self._get("app.bsky.feed.searchPosts", q=q, sort="latest", lang="id", limit=limit,
                         since=since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        me = token(self.db)["user_id"]
        return [self.simple(p) for p in data.get("posts", []) if p["author"]["did"] != me]

    def author_posts(self, handle: str, since: datetime, limit: int = 3) -> list[dict]:
        data = self._get("app.bsky.feed.getAuthorFeed", actor=handle.lstrip("@"), filter="posts_no_replies",
                         limit=10)
        out = []
        for item in data.get("feed", []):
            post = item["post"]
            if item.get("reason"):  # repost, bukan post milik akun ini
                continue
            created = (post.get("record") or {}).get("createdAt", "")
            if created and datetime.fromisoformat(created.replace("Z", "+00:00")) < since:
                continue
            out.append(self.simple(post))
            if len(out) >= limit:
                break
        return out

    def replies(self, uri: str) -> list[dict]:
        data = self._get("app.bsky.feed.getPostThread", uri=uri, depth=1, parentHeight=0)
        me = token(self.db)["user_id"]
        return [self.simple(r["post"]) for r in (data.get("thread") or {}).get("replies", [])
                if r.get("post") and r["post"]["author"]["did"] != me]

    def reply(self, parent_uri: str, text: str) -> str:
        """Balas post `parent_uri`; root thread diambil dari record induk."""
        posts = self._get("app.bsky.feed.getPosts", uris=parent_uri).get("posts", [])
        if not posts:
            raise RuntimeError("post Bluesky yang dibalas sudah tidak ada")
        parent = posts[0]
        root = ((parent.get("record") or {}).get("reply") or {}).get("root") or \
            {"uri": parent["uri"], "cid": parent["cid"]}
        record = {
            "$type": "app.bsky.feed.post", "text": text[:POST_LIMIT], "langs": ["id"],
            "createdAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "reply": {"root": root, "parent": {"uri": parent["uri"], "cid": parent["cid"]}},
        }
        return _xrpc(self.db, "POST", "com.atproto.repo.createRecord",
                     body={"repo": token(self.db)["user_id"], "collection": "app.bsky.feed.post",
                           "record": record})["uri"]


# Bentuk seragam untuk modul lead (sama seperti meta/youtube).
def bluesky_comments(db: DB, uri: str) -> list[dict]:
    return [{**c, "own": False} for c in BlueskyClient(db).replies(uri)]


def bluesky_reply(db: DB, uri: str, text: str) -> str:
    return BlueskyClient(db).reply(uri, text)
