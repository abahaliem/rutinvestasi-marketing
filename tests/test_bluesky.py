"""Bluesky OAuth (AT Protocol): PAR + PKCE + DPoP, verifikasi sub/iss, tanpa password."""
import base64
import hashlib
import json
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from fastapi.testclient import TestClient

from rmkt.config import get_settings
from rmkt.db import DB
from rmkt.publish import bluesky

TOKEN = "t" * 32
DID = "did:plc:kita"
PDS = "https://pds.example"
AS = "https://bsky.social"


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _verify_jwt(jwt: str, jwk: dict) -> tuple[dict, dict]:
    """Periksa tanda tangan ES256 dengan kunci publik JWK; kembalikan (header, payload)."""
    h, p, sig = jwt.split(".")
    pub = ec.EllipticCurvePublicNumbers(int.from_bytes(_unb64(jwk["x"]), "big"),
                                        int.from_bytes(_unb64(jwk["y"]), "big"), ec.SECP256R1()).public_key()
    raw = _unb64(sig)
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    pub.verify(der, f"{h}.{p}".encode(), ec.ECDSA(hashes.SHA256()))
    return json.loads(_unb64(h)), json.loads(_unb64(p))


class Resp:
    def __init__(self, data, status=200, headers=None):
        self._data, self.status_code, self.text = data, status, json.dumps(data)
        self.headers = {"content-type": "application/json", **(headers or {})}

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("DASHBOARD_TOKEN", TOKEN)
    monkeypatch.setenv("DASHBOARD_PUBLIC_URL", "https://mkt.example.com")
    get_settings.cache_clear()
    bluesky._nonces.clear()
    log, state = [], {"sub": DID}

    def fake_get(url, params=None, **kw):
        if url.endswith("resolveHandle"):
            return Resp({"did": DID})
        if url == f"https://plc.directory/{DID}":
            return Resp({"id": DID, "alsoKnownAs": ["at://rutinvestasi.bsky.social"],
                         "service": [{"id": "#atproto_pds", "serviceEndpoint": PDS}]})
        if url.endswith("oauth-protected-resource"):
            return Resp({"authorization_servers": [AS]})
        if url.endswith("oauth-authorization-server"):
            return Resp({"issuer": AS, "pushed_authorization_request_endpoint": f"{AS}/oauth/par",
                         "authorization_endpoint": f"{AS}/oauth/authorize", "token_endpoint": f"{AS}/oauth/token"})
        raise AssertionError(url)

    def fake_request(method, url, headers=None, data=None, json=None, params=None, **kw):
        log.append({"method": method, "url": url, "headers": headers, "data": data, "json": json})
        if url.endswith("/oauth/par"):
            if "nonce" not in _verify_jwt(headers["DPoP"], json_jwk(headers["DPoP"]))[1]:
                return Resp({"error": "use_dpop_nonce"}, 400, {"dpop-nonce": "n-as"})
            return Resp({"request_uri": "urn:req:1"}, 201, {"dpop-nonce": "n-as"})
        if url.endswith("/oauth/token"):
            return Resp({"access_token": "acc-1", "refresh_token": "ref-1", "expires_in": 3600,
                         "sub": state["sub"], "scope": "atproto transition:generic"}, 200, {"dpop-nonce": "n-as"})
        if url == f"{PDS}/xrpc/app.bsky.feed.getPosts":
            return Resp({"posts": [{"uri": "at://x/app.bsky.feed.post/induk", "cid": "c1", "record": {}}]},
                        200, {"dpop-nonce": "n-pds"})
        if url == f"{PDS}/xrpc/com.atproto.repo.createRecord":
            return Resp({"uri": "at://kita/app.bsky.feed.post/baru"}, 200, {"dpop-nonce": "n-pds"})
        raise AssertionError(url)

    monkeypatch.setattr(bluesky.httpx, "get", fake_get)
    monkeypatch.setattr(bluesky.httpx, "request", fake_request)
    from rmkt.web.api import create_app
    db = DB(get_settings().db_path)
    c = TestClient(create_app(db), follow_redirects=False)
    c.headers["Authorization"] = f"Bearer {TOKEN}"
    yield db, c, log, state
    get_settings.cache_clear()


def json_jwk(jwt: str) -> dict:
    return json.loads(_unb64(jwt.split(".")[0]))["jwk"]


def _login(c):
    url = c.post("/api/bluesky/login", json={"handle": "@rutinvestasi.bsky.social"}).json()["url"]
    q = parse_qs(urlparse(url).query)
    assert q["client_id"] == ["https://mkt.example.com/oauth/bluesky/client-metadata.json"]
    assert q["request_uri"] == ["urn:req:1"]
    return url


def test_confidential_client_metadata_and_jwks(env):
    _, c, _, _ = env
    m = c.get("/oauth/bluesky/client-metadata.json").json()
    assert m["client_id"] == "https://mkt.example.com/oauth/bluesky/client-metadata.json"
    assert m["redirect_uris"] == ["https://mkt.example.com/oauth/bluesky/callback"]
    assert m["token_endpoint_auth_method"] == "private_key_jwt" and m["dpop_bound_access_tokens"] is True
    key = c.get("/oauth/bluesky/jwks.json").json()["keys"][0]
    assert key["kty"] == "EC" and key["alg"] == "ES256" and "d" not in key  # tanpa bagian rahasia


def test_full_login_with_dpop_nonce_and_client_assertion(env):
    db, c, log, _ = env
    _login(c)
    par = [x for x in log if x["url"].endswith("/oauth/par")]
    assert len(par) == 2  # pertama ditolak minta nonce, kedua berhasil
    _, payload = _verify_jwt(par[1]["headers"]["DPoP"], json_jwk(par[1]["headers"]["DPoP"]))
    assert payload["nonce"] == "n-as" and payload["htm"] == "POST" and payload["htu"] == f"{AS}/oauth/par"
    body = par[1]["data"]
    assert body["code_challenge_method"] == "S256" and body["login_hint"] == "rutinvestasi.bsky.social"
    jwk = c.get("/oauth/bluesky/jwks.json").json()["keys"][0]
    _, assertion = _verify_jwt(body["client_assertion"], jwk)
    assert assertion["aud"] == AS and assertion["iss"] == assertion["sub"] == body["client_id"]

    state = body["state"]
    r = c.get(f"/oauth/bluesky/callback?state={state}&code=abc&iss={AS}")
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["ok"] == ["1"] and "rutinvestasi.bsky.social" in q["msg"][0]
    tok = db.load_token("bluesky")
    assert tok["user_id"] == DID and tok["access_token"] == "acc-1" and "password" not in json.dumps(tok)
    summary = c.get("/api/summary").json()["logins"]["bluesky"]
    assert summary["connected"] and summary["username"] == "rutinvestasi.bsky.social"
    assert "acc-1" not in json.dumps(summary)


def test_rejects_wrong_account_and_wrong_issuer(env):
    db, c, log, st = env
    _login(c)
    state = [x for x in log if x["url"].endswith("/oauth/par")][-1]["data"]["state"]
    r = c.get(f"/oauth/bluesky/callback?state={state}&code=abc&iss=https://evil.example")
    assert parse_qs(urlparse(r.headers["location"]).query)["ok"] == ["0"]
    _login(c)
    state = [x for x in log if x["url"].endswith("/oauth/par")][-1]["data"]["state"]
    st["sub"] = "did:plc:orang-lain"
    r = c.get(f"/oauth/bluesky/callback?state={state}&code=abc&iss={AS}")
    assert parse_qs(urlparse(r.headers["location"]).query)["ok"] == ["0"]
    assert db.load_token("bluesky") is None


def test_reply_uses_dpop_with_access_token_hash(env):
    db, c, log, _ = env
    _login(c)
    state = [x for x in log if x["url"].endswith("/oauth/par")][-1]["data"]["state"]
    c.get(f"/oauth/bluesky/callback?state={state}&code=abc&iss={AS}")
    bluesky.BlueskyClient(db).reply("at://x/app.bsky.feed.post/induk", "Coba catat sebulan sekali.")
    call = [x for x in log if x["url"].endswith("createRecord")][0]
    assert call["headers"]["Authorization"] == "DPoP acc-1"
    _, payload = _verify_jwt(call["headers"]["DPoP"], json_jwk(call["headers"]["DPoP"]))
    assert payload["ath"] == base64.urlsafe_b64encode(hashlib.sha256(b"acc-1").digest()).rstrip(b"=").decode()
    rec = call["json"]["record"]
    assert rec["reply"]["root"] == rec["reply"]["parent"] == {"uri": "at://x/app.bsky.feed.post/induk", "cid": "c1"}


def test_loopback_client_for_local_dev(env, monkeypatch):
    monkeypatch.setenv("DASHBOARD_PUBLIC_URL", "http://localhost:8081")
    get_settings.cache_clear()
    assert bluesky.redirect_uri() == "http://127.0.0.1:8081/oauth/bluesky/callback"
    cid = urlparse(bluesky.client_id())
    assert cid.scheme == "http" and cid.netloc == "localhost" and cid.port is None
    assert parse_qs(cid.query)["redirect_uri"] == ["http://127.0.0.1:8081/oauth/bluesky/callback"]
    assert "client_assertion" not in bluesky._client_auth(AS)
