"""Klien X API v2: posting thread, balasan, membaca mention, dan pencarian."""
from __future__ import annotations

import logging
import time

import httpx

from ..db import DB
from .oauth import x_token

log = logging.getLogger(__name__)
API = "https://api.x.com/2"


class XClient:
    def __init__(self, db: DB):
        self.db = db

    def _req(self, method: str, path: str, **kw) -> dict:
        tok = x_token(self.db)
        r = httpx.request(method, API + path, headers={"Authorization": f"Bearer {tok['access_token']}"},
                          timeout=30, **kw)
        if r.status_code == 429:
            reset = int(r.headers.get("x-rate-limit-reset", time.time() + 900))
            raise RuntimeError(f"X rate limit; coba lagi setelah {time.ctime(reset)}")
        r.raise_for_status()
        return r.json()

    @property
    def user_id(self) -> str:
        return x_token(self.db)["user_id"]

    @property
    def username(self) -> str:
        return x_token(self.db)["username"]

    def post(self, text: str, reply_to: str | None = None) -> str:
        body: dict = {"text": text}
        if reply_to:
            body["reply"] = {"in_reply_to_tweet_id": reply_to}
        return self._req("POST", "/tweets", json=body)["data"]["id"]

    def post_thread(self, posts: list[str]) -> list[str]:
        ids: list[str] = []
        prev = None
        for p in posts:
            prev = self.post(p, reply_to=prev)
            ids.append(prev)
            time.sleep(2)
        return ids

    def _with_authors(self, resp: dict) -> list[dict]:
        users = {u["id"]: u["username"] for u in resp.get("includes", {}).get("users", [])}
        out = []
        for t in resp.get("data", []):
            out.append({**t, "username": users.get(t.get("author_id"), "unknown")})
        return out

    def mentions(self, since_id: str | None = None) -> list[dict]:
        params = {"max_results": 50, "expansions": "author_id", "user.fields": "username",
                  "tweet.fields": "author_id,conversation_id,created_at,lang"}
        if since_id:
            params["since_id"] = since_id
        return self._with_authors(self._req("GET", f"/users/{self.user_id}/mentions", params=params))

    def search_recent(self, query: str, since_id: str | None = None) -> list[dict]:
        params = {"query": query, "max_results": 50, "expansions": "author_id", "user.fields": "username",
                  "tweet.fields": "author_id,conversation_id,created_at,lang"}
        if since_id:
            params["since_id"] = since_id
        return self._with_authors(self._req("GET", "/tweets/search/recent", params=params))

    @staticmethod
    def url(username: str, tweet_id: str) -> str:
        return f"https://x.com/{username}/status/{tweet_id}"
