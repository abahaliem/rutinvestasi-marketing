"""Publikasi lewat API resmi Meta: Threads (thread teks), Instagram Reels, dan Facebook Page video.

- Threads: post pertama terbit, post berikutnya dibalas berantai ke post sebelumnya.
- Instagram: gambar lewat URL publik (JPEG, rasio 4:5 sampai 1.91:1), atau Reels yang diunggah langsung
  dari file lokal (resumable upload).
- Facebook: video diunggah ke Page lewat endpoint /videos.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

import httpx

from ..db import DB
from .oauth import TH_GRAPH, facebook_token, instagram_token, meta_graph, threads_token

log = logging.getLogger(__name__)
THREADS_LIMIT = 500


def _check(r: httpx.Response, what: str) -> dict:
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code >= 400 or "error" in data:
        err = data.get("error", {})
        msg = err.get("message") if isinstance(err, dict) else None
        raise RuntimeError(f"{what} gagal: {msg or r.text[:300]}")
    return data


# ------------------------------ Threads ------------------------------

class ThreadsClient:
    LIMIT = THREADS_LIMIT

    def __init__(self, db: DB):
        self.db = db

    def _post(self, path: str, data: dict) -> dict:
        tok = threads_token(self.db)
        r = httpx.post(f"{TH_GRAPH}/v1.0{path}", data={**data, "access_token": tok["access_token"]}, timeout=60)
        return _check(r, f"Threads {path}")

    def post(self, text: str, reply_to: str | None = None, image_url: str | None = None,
             alt: str = "", topic_tag: str = "") -> str:
        body = {"media_type": "TEXT", "text": text}
        if image_url:
            body = {"media_type": "IMAGE", "text": text, "image_url": image_url}
            if alt:
                body["alt_text"] = alt[:1000]
        if topic_tag:
            body["topic_tag"] = topic_tag
        if reply_to:
            body["reply_to_id"] = reply_to
        try:
            container = self._post("/me/threads", body)["id"]
        except RuntimeError as e:
            if not topic_tag:
                raise
            log.warning("Threads menolak postingan dengan topik %r, coba tanpa topik: %s", topic_tag, e)
            body.pop("topic_tag")
            container = self._post("/me/threads", body)["id"]
        time.sleep(10 if image_url else 3)  # beri waktu server memproses container sebelum diterbitkan
        return self._post("/me/threads_publish", {"creation_id": container})["id"]

    def post_thread(self, posts: list[str], image_url: str | None = None, alt: str = "",
                    topic_tag: str = "") -> list[str]:
        """Thread berantai; gambar (URL publik https) dan topik menempel di post pertama."""
        ids: list[str] = []
        prev = None
        for i, p in enumerate(posts):
            prev = self.post(p, reply_to=prev, image_url=image_url if i == 0 else None, alt=alt,
                             topic_tag=topic_tag if i == 0 else "")
            ids.append(prev)
        return ids


# ------------------------------ Instagram ------------------------------

class InstagramClient:
    def __init__(self, db: DB):
        self.db = db

    def publish_photo(self, image_url: str, caption: str, alt: str = "", timeout_s: int = 300) -> str:
        """Post satu gambar. Server Meta mengambil gambarnya dari `image_url` (harus publik)."""
        tok = instagram_token(self.db)
        g, auth = meta_graph(), {"Authorization": f"OAuth {tok['access_token']}"}
        data = {"image_url": image_url, "caption": caption[:2200]}
        if alt:
            data["alt_text"] = alt[:1000]
        container = _check(httpx.post(f"{g}/{tok['user_id']}/media", headers=auth, data=data, timeout=60),
                           "Instagram buat container")["id"]
        return self._publish(container, tok["user_id"], auth, timeout_s, wait=5)

    def publish_reel(self, video: Path, caption: str, timeout_s: int = 900) -> str:
        tok = instagram_token(self.db)
        g, ig, at = meta_graph(), tok["user_id"], tok["access_token"]
        auth = {"Authorization": f"OAuth {at}"}

        container = _check(httpx.post(f"{g}/{ig}/media", headers=auth, data={
            "media_type": "REELS", "upload_type": "resumable", "caption": caption[:2200],
            "share_to_feed": "true",
        }, timeout=60), "Instagram buat container")["id"]

        size = video.stat().st_size
        version = g.rsplit("/", 1)[1]
        up = httpx.post(f"https://rupload.facebook.com/ig-api-upload/{version}/{container}",
                        headers={**auth, "offset": "0", "file_size": str(size)},
                        content=video.read_bytes(), timeout=600)
        if up.status_code >= 400:
            raise RuntimeError(f"Instagram unggah video gagal: {up.text[:300]}")
        return self._publish(container, ig, auth, timeout_s, wait=10)

    def _publish(self, container: str, ig: str, auth: dict, timeout_s: int, wait: int) -> str:
        """Tunggu Meta selesai memproses container, lalu terbitkan."""
        g = meta_graph()
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            st = _check(httpx.get(f"{g}/{container}", headers=auth,
                                  params={"fields": "status_code,status"}, timeout=30), "Instagram status")
            code = st.get("status_code")
            if code == "FINISHED":
                break
            if code in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"Instagram gagal memproses media: {st.get('status')}")
            time.sleep(wait)
        else:
            raise TimeoutError(f"Instagram belum selesai memproses container {container}")

        return _check(httpx.post(f"{g}/{ig}/media_publish", headers=auth, data={"creation_id": container},
                                 timeout=60), "Instagram terbitkan")["id"]


# ------------------------------ Facebook Page ------------------------------

class FacebookClient:
    def __init__(self, db: DB):
        self.db = db

    def publish_photo(self, image: dict, caption: str) -> str:
        """Post foto ke Page dengan caption. `image` = {"path", "alt"}."""
        tok = facebook_token(self.db)
        with Path(image["path"]).open("rb") as f:
            r = httpx.post(f"{meta_graph()}/{tok['page_id']}/photos",
                           data={"message": caption, "alt_text_custom": image.get("alt", ""),
                                 "access_token": tok["access_token"]},
                           files={"source": ("image.jpg", f, "image/jpeg")}, timeout=120)
        data = _check(r, "Facebook unggah foto")
        return data.get("post_id") or data["id"]

    def publish_video(self, video: Path, title: str, description: str) -> str:
        tok = facebook_token(self.db)
        version = meta_graph().rsplit("/", 1)[1]
        with video.open("rb") as f:
            r = httpx.post(f"https://graph-video.facebook.com/{version}/{tok['page_id']}/videos",
                           data={"title": title[:255], "description": description,
                                 "access_token": tok["access_token"]},
                           files={"source": (video.name, f, "video/mp4")}, timeout=600)
        return _check(r, "Facebook unggah video")["id"]


# ------------------------------ komentar (balas otomatis) ------------------------------
# Setiap fungsi mengembalikan komentar dalam bentuk seragam:
# {"id", "author", "text", "own": bool, "url"}

def threads_comments(db: DB, media_id: str) -> list[dict]:
    tok = threads_token(db)
    r = httpx.get(f"{TH_GRAPH}/v1.0/{media_id}/replies", params={
        "fields": "id,text,username,permalink,is_reply_owned_by_me,hide_status",
        "access_token": tok["access_token"],
    }, timeout=30)
    out = []
    for c in _check(r, "Threads baca balasan").get("data", []):
        if c.get("hide_status") in ("HIDDEN", "BLOCKED", "RESTRICTED") or not c.get("text"):
            continue
        out.append({"id": c["id"], "author": c.get("username", ""), "text": c["text"],
                    "own": bool(c.get("is_reply_owned_by_me")) or c.get("username") == tok.get("username"),
                    "url": c.get("permalink", "")})
    return out


def threads_reply(db: DB, comment_id: str, text: str) -> str:
    return ThreadsClient(db).post(text, reply_to=comment_id)


def instagram_comments(db: DB, media_id: str) -> list[dict]:
    tok = instagram_token(db)
    r = httpx.get(f"{meta_graph()}/{media_id}/comments", params={
        "fields": "id,text,username,hidden,replies{username}", "access_token": tok["access_token"],
    }, timeout=30)
    out = []
    for c in _check(r, "Instagram baca komentar").get("data", []):
        if c.get("hidden") or not c.get("text"):
            continue
        replied = any(x.get("username") == tok.get("username") for x in c.get("replies", {}).get("data", []))
        out.append({"id": c["id"], "author": c.get("username", ""), "text": c["text"],
                    "own": c.get("username") == tok.get("username") or replied, "url": ""})
    return out


def instagram_reply(db: DB, comment_id: str, text: str) -> str:
    tok = instagram_token(db)
    r = httpx.post(f"{meta_graph()}/{comment_id}/replies",
                   data={"message": text, "access_token": tok["access_token"]}, timeout=30)
    return _check(r, "Instagram balas komentar")["id"]


def facebook_comments(db: DB, post_id: str) -> list[dict]:
    tok = facebook_token(db)
    r = httpx.get(f"{meta_graph()}/{post_id}/comments", params={
        "fields": "id,message,from{id,name},permalink_url,comments.limit(25){from{id}}",
        "filter": "toplevel", "access_token": tok["access_token"],
    }, timeout=30)
    out = []
    page_id = tok.get("page_id")
    for c in _check(r, "Facebook baca komentar").get("data", []):
        if not c.get("message"):
            continue
        frm = c.get("from") or {}
        replied = any((x.get("from") or {}).get("id") == page_id for x in c.get("comments", {}).get("data", []))
        out.append({"id": c["id"], "author": frm.get("name", "seseorang"), "text": c["message"],
                    "own": frm.get("id") == page_id or replied, "url": c.get("permalink_url", "")})
    return out


def facebook_reply(db: DB, comment_id: str, text: str) -> str:
    tok = facebook_token(db)
    r = httpx.post(f"{meta_graph()}/{comment_id}/comments",
                   data={"message": text, "access_token": tok["access_token"]}, timeout=30)
    return _check(r, "Facebook balas komentar")["id"]
