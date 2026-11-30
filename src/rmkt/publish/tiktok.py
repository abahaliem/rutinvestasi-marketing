"""TikTok Content Posting API (Direct Post, unggah file).

Catatan: sebelum aplikasi lolos audit TikTok, TikTok menolak video publik. Bila privasi publik
ditolak (belum diaudit, atau akun tidak mengizinkan), video otomatis diterbitkan sebagai
SELF_ONLY (privat) supaya tetap terbit, dan peringatannya dicatat di log.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

import httpx

from ..config import get_settings
from ..db import DB
from .oauth import tiktok_token

log = logging.getLogger(__name__)
API = "https://open.tiktokapis.com/v2"
MAX_SINGLE_CHUNK = 64 * 1024 * 1024
PRIVATE = "SELF_ONLY"
UNAUDITED = "unaudited_client_can_only_post_to_private_accounts"


class TikTokClient:
    def __init__(self, db: DB):
        self.db = db

    def _post(self, path: str, body: dict) -> dict:
        tok = tiktok_token(self.db)
        r = httpx.post(API + path, json=body, timeout=60, headers={
            "Authorization": f"Bearer {tok['access_token']}",
            "Content-Type": "application/json; charset=UTF-8",
        })
        data = r.json()
        err = data.get("error", {})
        if r.status_code >= 400 or (err and err.get("code") not in (None, "ok")):
            raise RuntimeError(f"TikTok {path} gagal: {err or r.text}")
        return data["data"]

    def creator_info(self) -> dict:
        return self._post("/post/publish/creator_info/query/", {})

    def publish_video(self, video: Path, title: str) -> str:
        info = self.creator_info()
        privacy = get_settings().tiktok_privacy_level
        allowed = info.get("privacy_level_options", [])
        if allowed and privacy not in allowed:
            if PRIVATE not in allowed:
                raise RuntimeError(f"privacy '{privacy}' tidak diizinkan akun ini; pilihan: {allowed}")
            log.warning("TikTok: privasi %s tidak diizinkan akun ini; terbit sebagai %s", privacy, PRIVATE)
            privacy = PRIVATE

        size = video.stat().st_size
        if size > MAX_SINGLE_CHUNK:
            raise RuntimeError("video > 64 MB; perkecil bitrate atau tambahkan unggah bertahap")
        try:
            init = self._init(title, privacy, size)
        except RuntimeError as e:
            if privacy == PRIVATE or UNAUDITED not in str(e):
                raise
            log.warning("TikTok: aplikasi belum lolos audit, video terbit sebagai %s", PRIVATE)
            init = self._init(title, PRIVATE, size)
        publish_id, upload_url = init["publish_id"], init["upload_url"]
        r = httpx.put(upload_url, content=video.read_bytes(), timeout=300, headers={
            "Content-Type": "video/mp4", "Content-Range": f"bytes 0-{size - 1}/{size}",
        })
        r.raise_for_status()
        return self.wait(publish_id)

    def _init(self, title: str, privacy: str, size: int) -> dict:
        return self._post("/post/publish/video/init/", {
            "post_info": {
                "title": title[:2200],
                "privacy_level": privacy,
                "disable_duet": False,
                "disable_comment": False,
                "disable_stitch": False,
                "is_aigc": True,  # label konten AI sesuai kebijakan TikTok
            },
            "source_info": {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": size,
                            "total_chunk_count": 1},
        })

    def wait(self, publish_id: str, timeout_s: int = 600) -> str:
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            st = self._post("/post/publish/status/fetch/", {"publish_id": publish_id})
            status = st.get("status")
            if status == "PUBLISH_COMPLETE":
                ids = st.get("publicaly_available_post_id") or st.get("publicly_available_post_id") or []
                return str(ids[0]) if ids else publish_id
            if status == "FAILED":
                raise RuntimeError(f"TikTok gagal memproses video: {st.get('fail_reason')}")
            time.sleep(10)
        raise TimeoutError(f"TikTok belum selesai memproses {publish_id}")
