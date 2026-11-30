"""YouTube Data API v3: unggah video vertikal sebagai Shorts (resumable upload).

Catatan: selama project Google Cloud belum lolos audit API YouTube, YouTube sendiri mengunci video
unggahan API menjadi privat walau YOUTUBE_PRIVACY_STATUS=public. Setelah lolos, otomatis publik.
"""
from __future__ import annotations

import logging
from pathlib import Path

import httpx

from ..config import get_settings
from ..db import DB
from .oauth import youtube_token

log = logging.getLogger(__name__)
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
TITLE_LIMIT = 100
EDUCATION_CATEGORY = "27"


class YouTubeClient:
    def __init__(self, db: DB):
        self.db = db

    def publish_short(self, video: Path, title: str, description: str, tags: list[str]) -> str:
        tok = youtube_token(self.db)
        size = video.stat().st_size
        meta = {
            "snippet": {
                "title": title[:TITLE_LIMIT],
                "description": description[:5000],
                "tags": tags[:15],
                "categoryId": EDUCATION_CATEGORY,
                "defaultLanguage": "id",
            },
            "status": {
                "privacyStatus": get_settings().youtube_privacy_status,
                "selfDeclaredMadeForKids": False,
                "containsSyntheticMedia": True,  # suara & visual dibuat otomatis oleh AI
            },
        }
        auth = {"Authorization": f"Bearer {tok['access_token']}"}
        init = httpx.post(UPLOAD_URL, params={"uploadType": "resumable", "part": "snippet,status"}, json=meta,
                          headers={**auth, "X-Upload-Content-Type": "video/mp4",
                                   "X-Upload-Content-Length": str(size)}, timeout=60)
        if init.status_code >= 400:
            raise RuntimeError(f"YouTube mulai unggah gagal: {init.text[:300]}")
        session = init.headers["Location"]
        r = httpx.put(session, content=video.read_bytes(),
                      headers={**auth, "Content-Type": "video/mp4"}, timeout=900)
        if r.status_code >= 400:
            raise RuntimeError(f"YouTube unggah video gagal: {r.text[:300]}")
        return r.json()["id"]


# ------------------------------ komentar (balas otomatis) ------------------------------

API = "https://www.googleapis.com/youtube/v3"


def youtube_comments(db: DB, video_id: str) -> list[dict]:
    tok = youtube_token(db)
    r = httpx.get(f"{API}/commentThreads", params={
        "part": "snippet,replies", "videoId": video_id, "order": "time", "maxResults": 50,
        "textFormat": "plainText",
    }, headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(f"YouTube baca komentar gagal: {r.text[:300]}")
    channel = tok.get("user_id")
    out = []
    for t in r.json().get("items", []):
        top = t["snippet"]["topLevelComment"]
        sn = top["snippet"]
        author_ch = (sn.get("authorChannelId") or {}).get("value")
        replied = any((x["snippet"].get("authorChannelId") or {}).get("value") == channel
                      for x in (t.get("replies") or {}).get("comments", []))
        out.append({"id": top["id"], "author": sn.get("authorDisplayName", ""), "text": sn.get("textDisplay", ""),
                    "own": author_ch == channel or replied,
                    "url": f"https://www.youtube.com/watch?v={video_id}&lc={top['id']}"})
    return out


def youtube_top_comment(db: DB, video_id: str, text: str) -> str:
    """Komentar baru (bukan balasan) di sebuah video."""
    tok = youtube_token(db)
    r = httpx.post(f"{API}/commentThreads", params={"part": "snippet"},
                   json={"snippet": {"videoId": video_id, "topLevelComment": {"snippet": {"textOriginal": text}}}},
                   headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(f"YouTube kirim komentar gagal: {r.text[:300]}")
    return r.json()["id"]


def youtube_reply(db: DB, comment_id: str, text: str) -> str:
    tok = youtube_token(db)
    r = httpx.post(f"{API}/comments", params={"part": "snippet"},
                   json={"snippet": {"parentId": comment_id, "textOriginal": text}},
                   headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=30)
    if r.status_code >= 400:
        raise RuntimeError(f"YouTube balas komentar gagal: {r.text[:300]}")
    return r.json()["id"]
