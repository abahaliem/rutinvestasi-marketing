"""API untuk dashboard (Vue 3) + penyaji file hasil build dashboard.

Jalankan: `rmkt dashboard` (default 127.0.0.1:8081). Pasang di belakang reverse proxy
HTTPS (nginx/caddy). Semua endpoint /api butuh header `Authorization: Bearer <DASHBOARD_TOKEN>`.
"""
from __future__ import annotations

import json
import logging
import secrets
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Literal
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import metrics, pipeline
from ..brand import get_brand
from .. import llm
from ..config import AI_PROVIDERS, ai_overrides, ai_settings, get_settings, save_ai_settings
from ..content import generator
from ..content import image as content_image
from ..db import DB
from ..leads import comments, hunter, search
from ..publish import bluesky, oauth

log = logging.getLogger(__name__)
DIST = Path(__file__).resolve().parents[3] / "dashboard" / "dist"
CHANNELS = generator.ALL_CHANNELS
VIDEO_CHANNELS = ("tiktok", *generator.VIDEO_CHANNELS, *generator.VIDEO_NOON)
PLATFORMS = ("x", "tiktok", "threads", "instagram", "facebook", "youtube", "bluesky")
# Bluesky memakai OAuth AT Protocol (modul publish/bluesky.py), bukan penyedia di oauth.PROVIDERS.
ATPROTO_PLATFORMS = ("bluesky",)


# ------------------------------------------------------------------ auth

def require_token(request: Request) -> None:
    expected = get_settings().dashboard_token
    got = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not expected or not secrets.compare_digest(got.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="token dashboard salah")


# ------------------------------------------------------------------ jobs

JobName = Literal["generate", "publish", "mentions", "comments", "search", "metrics"]
_jobs: dict[str, dict[str, Any]] = {}
_jobs_lock = threading.Lock()


def _start_job(name: str, fn: Callable[[], None]) -> dict:
    with _jobs_lock:
        cur = _jobs.get(name)
        if cur and cur["state"] == "running":
            raise HTTPException(409, f"job {name} masih berjalan")
        _jobs[name] = {"state": "running", "started_at": _now(), "finished_at": None, "error": None}

    def run():
        try:
            fn()
            result = {"state": "done", "error": None}
        except Exception as e:
            log.exception("job %s gagal", name)
            result = {"state": "failed", "error": str(e)[:500]}
        with _jobs_lock:
            _jobs[name].update(result, finished_at=_now())

    threading.Thread(target=run, daemon=True, name=f"job-{name}").start()
    return _jobs[name]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------ models

class ContentEdit(BaseModel):
    payload: dict[str, Any]


class LeadEdit(BaseModel):
    draft: str


class LeadBulk(BaseModel):
    ids: list[int]


class WatchIn(BaseModel):
    platform: Literal["x", "threads", "youtube", "bluesky"]
    handle: str
    label: str = ""


class WatchPatch(BaseModel):
    active: bool


class AISettingsIn(BaseModel):
    llm_provider: str
    llm_base_url: str = ""
    llm_model: str
    llm_filter_model: str = ""
    # None = tidak diubah, "" = hapus key dari dashboard (kembali ke .env), lainnya = key baru
    llm_api_key: str | None = None


class BlueskyLogin(BaseModel):
    handle: str


class _Ping(BaseModel):
    ok: bool


# ------------------------------------------------------------------ app

def create_app(db: DB | None = None) -> FastAPI:
    s = get_settings()
    db = db or DB(s.db_path)
    app = FastAPI(title="Rutinvestasi Marketing", docs_url=None, redoc_url=None, openapi_url=None)
    auth = [Depends(require_token)]

    def row_dict(r, with_payload: bool = False) -> dict:
        d = {k: r[k] for k in r.keys() if k != "payload"}
        d["issues"] = json.loads(r["issues"])
        if with_payload:
            d["payload"] = json.loads(r["payload"])
            d["has_video"] = r["channel"] in VIDEO_CHANNELS and pipeline.video_path(r["day"], r["channel"]).exists()
            d["video_enabled"] = get_settings().video_enabled
            d["has_image"] = (r["channel"] in generator.IMAGE_CHANNELS
                              and content_image.image_path(r["day"]).exists())
            meta = content_image.load_brief(db, r["day"]) if r["channel"] in generator.IMAGE_CHANNELS else None
            d["image"] = ({k: meta.get(k, "") for k in ("headline", "highlight", "alt_text", "credit")}
                          if meta else None)
        return d

    def paginate(table: str, where: str, args: list, order: str, page: int, per_page: int,
                 to_dict: Callable[[Any], dict]) -> dict:
        """Satu halaman daftar. Halaman di luar batas dibulatkan ke halaman terdekat yang ada."""
        per_page = max(1, min(per_page, 100))
        with db.conn() as c:
            total = c.execute(f"SELECT COUNT(*) n FROM {table}{where}", args).fetchone()["n"]
            page = max(1, min(page, -(-total // per_page)))
            rows = c.execute(f"SELECT * FROM {table}{where} ORDER BY {order} LIMIT ? OFFSET ?",
                             [*args, per_page, (page - 1) * per_page])
            return {"items": [to_dict(r) for r in rows], "total": total, "page": page, "per_page": per_page}

    def get_content(content_id: int):
        r = db.content(content_id)
        if r is None:
            raise HTTPException(404, "konten tidak ditemukan")
        return r

    def get_lead(lead_id: int):
        r = db.lead(lead_id)
        if r is None:
            raise HTTPException(404, "lead tidak ditemukan")
        return r

    # ---------------- ringkasan ----------------
    @app.get("/api/summary", dependencies=auth)
    def summary():
        today = pipeline.today()
        start = today - timedelta(days=13)
        with db.conn() as c:
            published = {ch: 0 for ch in CHANNELS}
            for r in c.execute(
                "SELECT channel, COUNT(*) n FROM content WHERE status='published' AND day>=? GROUP BY channel",
                ((today - timedelta(days=29)).isoformat(),),
            ):
                published[r["channel"]] = r["n"]
            per_day = {(start + timedelta(days=i)).isoformat(): 0 for i in range(14)}
            for r in c.execute(
                "SELECT day, COUNT(*) n FROM content WHERE status='published' AND day>=? GROUP BY day",
                (start.isoformat(),),
            ):
                if r["day"] in per_day:
                    per_day[r["day"]] = r["n"]
            leads = {r["status"]: r["n"] for r in c.execute("SELECT status, COUNT(*) n FROM leads GROUP BY status")}
            attention = c.execute(
                "SELECT COUNT(*) n FROM content WHERE status IN ('draft','blocked','failed')"
            ).fetchone()["n"]
            today_rows = [row_dict(r) for r in c.execute("SELECT * FROM content WHERE day=? ORDER BY id",
                                                         (today.isoformat(),))]

        def login(platform: str) -> dict:
            tok = db.load_token(platform)
            configured = (platform in ATPROTO_PLATFORMS
                          or oauth.PROVIDERS[oauth.AUTH_FOR[platform]].configured())
            if not tok:
                return {"connected": False, "configured": configured}
            return {"connected": True, "configured": configured, "username": tok.get("username"),
                    "refreshable": bool(tok.get("refresh_token"))}

        return {
            "today": today.isoformat(),
            "today_content": today_rows,
            "published_30d": published,
            "published_per_day": [{"day": d, "count": n} for d, n in per_day.items()],
            "needs_attention": attention,
            "leads": leads,
            "replies_today": db.daily_count("x_reply", today.isoformat()),
            "reply_quota": s.x_max_replies_per_day,
            "logins": {p: login(p) for p in PLATFORMS},
            "schedule": {"generate_at": s.content_generate_at, "publish_at": s.content_publish_at,
                         "article_publish_at": s.article_publish_at,
                         "threads_extra_at": ([s.threads_morning_at, s.threads_noon_at]
                                              if s.threads_extra_posts else []),
                         "image_morning_at": s.image_morning_at if s.video_enabled else "",
                         "video_noon_at": s.video_noon_at if s.video_enabled else "",
                         "auto_publish": s.content_auto_publish},
        }

    # ---------------- konten ----------------
    @app.get("/api/content", dependencies=auth)
    def list_content(days: int = 30, status: str | None = None, channel: str | None = None,
                     page: int = 1, per_page: int = 20):
        since = (pipeline.today() - timedelta(days=max(1, min(days, 365)))).isoformat()
        where, args = " WHERE day>=?", [since]
        if status:
            where += " AND status=?"
            args.append(status)
        if channel:
            where += " AND channel=?"
            args.append(channel)
        return paginate("content", where, args, "day DESC, id", page, per_page, row_dict)

    @app.get("/api/content/{content_id}", dependencies=auth)
    def content_detail(content_id: int):
        return row_dict(get_content(content_id), with_payload=True)

    @app.put("/api/content/{content_id}", dependencies=auth)
    def edit_content(content_id: int, body: ContentEdit):
        r = get_content(content_id)
        if r["status"] == "published":
            raise HTTPException(409, "konten yang sudah terbit tidak bisa diedit")
        old = json.loads(r["payload"])
        if old.get("source_urls") and "source_urls" not in body.payload:
            body.payload["source_urls"] = old["source_urls"]  # sumber berita bukan isian dashboard
        try:
            used, slugs = generator.seo_history(db, r["day"]) if r["channel"] == "article" else ((), ())
            issues = generator.check_channel(r["channel"], body.payload, used_keywords=used, blog_slugs=slugs)
        except (KeyError, TypeError) as e:
            raise HTTPException(422, f"format konten tidak lengkap: {e}")
        status = "blocked" if generator.blocking_issues(issues) else ("approved" if r["status"] == "approved" else "draft")
        db.update_content(content_id, payload=body.payload, issues=issues, status=status, error=None)
        if r["channel"] in pipeline.SCRIPT_CHANNELS:
            pipeline.video_path(r["day"], r["channel"]).unlink(missing_ok=True)  # dirender ulang saat terbit
        return row_dict(db.content(content_id), with_payload=True)

    @app.post("/api/content/{content_id}/approve", dependencies=auth)
    def approve(content_id: int):
        r = get_content(content_id)
        if r["status"] == "published":
            raise HTTPException(409, "sudah terbit")
        db.update_content(content_id, status="approved")
        return row_dict(db.content(content_id))

    @app.post("/api/content/{content_id}/reject", dependencies=auth)
    def reject(content_id: int):
        r = get_content(content_id)
        if r["status"] == "published":
            raise HTTPException(409, "sudah terbit")
        db.update_content(content_id, status="rejected")
        return row_dict(db.content(content_id))

    @app.post("/api/content/{content_id}/publish", dependencies=auth)
    def publish_now(content_id: int):
        r = get_content(content_id)
        if r["channel"] == generator.NOON_SCRIPT:
            raise HTTPException(409, "naskah ini terbit lewat Instagram siang dan Facebook siang")
        if r["status"] not in ("approved", "failed", "draft", "blocked"):
            raise HTTPException(409, f"status {r['status']} tidak bisa diterbitkan")
        db.update_content(content_id, status="approved")
        return _start_job(f"publish-{content_id}", lambda: pipeline.publish_row(db, db.content(content_id)))

    @app.get("/api/content/{content_id}/video", dependencies=auth)
    def video(content_id: int):
        r = get_content(content_id)
        p = pipeline.video_path(r["day"], r["channel"])
        if r["channel"] not in VIDEO_CHANNELS or not p.exists():
            raise HTTPException(404, "video belum ada")
        return FileResponse(p, media_type="video/mp4")

    @app.get("/api/content/{content_id}/image", dependencies=auth)
    def content_image_file(content_id: int):
        r = get_content(content_id)
        p = content_image.image_path(r["day"], portrait=r["channel"] in ("instagram", "instagram_pagi"))
        if not p.exists():  # Instagram memakai versi melebar bila versi tegak belum ada
            p = content_image.image_path(r["day"])
        if r["channel"] not in generator.IMAGE_CHANNELS or not p.exists():
            raise HTTPException(404, "gambar belum ada")
        return FileResponse(p, media_type="image/jpeg")

    # Gambar publik untuk Threads dan Instagram (mengambil gambar lewat URL). Nama file acak per hari,
    # hanya gambar yang terdaftar yang bisa diakses.
    @app.get("/media/{name}", include_in_schema=False)
    def public_media(name: str):
        p = content_image.public_file(db, name)
        if not p:
            raise HTTPException(404, "tidak ada")
        return FileResponse(p, media_type="image/jpeg")

    # ---------------- lead ----------------
    def lead_issues(r, draft: str | None = None) -> list[str]:
        return hunter.draft_issues(r["platform"], r["draft"] if draft is None else draft)

    @app.get("/api/leads", dependencies=auth)
    def list_leads(status: str | None = "pending", page: int = 1, per_page: int = 20):
        where, args = (" WHERE status=?", [status]) if status else ("", [])
        order = "score DESC, id DESC" if status == "pending" else "id DESC"
        return paginate("leads", where, args, order, page, per_page,
                        lambda r: {**dict(r), "issues": lead_issues(r) if r["status"] == "pending" else []})

    @app.get("/api/leads/overview", dependencies=auth)
    def leads_overview():
        with db.conn() as c:
            counts = {r["status"]: r["n"] for r in c.execute("SELECT status, COUNT(*) n FROM leads GROUP BY status")}
        return {"sources": search.sources(db), "suggestions": search.suggestions(db), "counts": counts,
                "last_search": db.get(search.LAST_SEARCH)}

    @app.put("/api/leads/{lead_id}", dependencies=auth)
    def edit_lead(lead_id: int, body: LeadEdit):
        r = get_lead(lead_id)
        if r["status"] == "replied":
            raise HTTPException(409, "sudah dibalas")
        if issues := lead_issues(r, body.draft):
            raise HTTPException(422, "; ".join(issues))
        db.update_lead(lead_id, draft=body.draft)
        return dict(db.lead(lead_id))

    @app.post("/api/leads/{lead_id}/send", dependencies=auth)
    def send_lead(lead_id: int):
        if issues := lead_issues(get_lead(lead_id)):
            raise HTTPException(422, "Perbaiki draft dulu: " + "; ".join(issues))
        msg = hunter.approve(db, lead_id)
        return {"message": msg, "lead": dict(db.lead(lead_id))}

    # Kirim/lewati banyak sekaligus. Tetap persetujuan manusia: hanya id yang dipilih di dashboard.
    @app.post("/api/leads-bulk/send", dependencies=auth)
    def bulk_send(body: LeadBulk):
        results, sent, queued = [], 0, 0
        for lead_id in body.ids[:50]:
            r = db.lead(lead_id)
            if r is None or r["status"] != "pending":
                results.append({"id": lead_id, "ok": False, "message": "bukan lead yang menunggu"})
                continue
            if r["platform"] == "instagram" and r["kind"] == "search":
                results.append({"id": lead_id, "ok": False, "message": "Instagram dibalas manual"})
                continue
            if issues := lead_issues(r):
                results.append({"id": lead_id, "ok": False, "message": "perbaiki draft dulu: " + "; ".join(issues)})
                continue
            try:
                msg = hunter.approve(db, lead_id)
            except Exception as e:
                msg = f"gagal: {str(e)[:200]}"
            state = db.lead(lead_id)["status"]
            sent += state == "replied"
            queued += state == "queued"
            results.append({"id": lead_id, "ok": state in ("replied", "queued"), "message": msg})
        return {"sent": sent, "queued": queued, "results": results}

    @app.post("/api/leads/{lead_id}/unqueue", dependencies=auth)
    def unqueue_lead(lead_id: int):
        """Batalkan balasan yang masih antre; kembali ke daftar menunggu."""
        if get_lead(lead_id)["status"] != "queued":
            raise HTTPException(409, "tidak ada di antrean")
        db.update_lead(lead_id, status="pending")
        return dict(db.lead(lead_id))

    @app.post("/api/leads-bulk/skip", dependencies=auth)
    def bulk_skip(body: LeadBulk):
        n = 0
        for lead_id in body.ids[:200]:
            r = db.lead(lead_id)
            if r is not None and r["status"] == "pending":
                db.update_lead(lead_id, status="rejected")
                n += 1
        return {"skipped": n}

    # ---------------- daftar pantauan influencer ----------------
    @app.get("/api/watchlist", dependencies=auth)
    def watchlist():
        return db.watchlist()

    @app.post("/api/watchlist", dependencies=auth)
    def add_watch(body: WatchIn):
        handle = body.handle.strip().removeprefix("https://").removeprefix("www.")
        for prefix in ("x.com/", "twitter.com/", "threads.com/", "threads.net/", "youtube.com/", "bsky.app/profile/"):
            handle = handle.removeprefix(prefix)
        handle = handle.strip("/").split("/")[0].split("?")[0]
        if body.platform != "youtube":
            handle = handle.lstrip("@")
        if not handle:
            raise HTTPException(422, "username atau channel kosong")
        if db.add_watch(body.platform, handle, body.label.strip()) is None:
            raise HTTPException(409, "akun ini sudah ada di daftar")
        return db.watchlist()

    @app.patch("/api/watchlist/{watch_id}", dependencies=auth)
    def patch_watch(watch_id: int, body: WatchPatch):
        db.set_watch_active(watch_id, body.active)
        return db.watchlist()

    @app.delete("/api/watchlist/{watch_id}", dependencies=auth)
    def delete_watch(watch_id: int):
        db.delete_watch(watch_id)
        return db.watchlist()

    @app.post("/api/leads/{lead_id}/done", dependencies=auth)
    def lead_done(lead_id: int):
        """Tandai sudah dibalas manual (Instagram tidak mengizinkan balasan lewat API)."""
        get_lead(lead_id)
        db.update_lead(lead_id, status="replied")
        return dict(db.lead(lead_id))

    @app.post("/api/leads/{lead_id}/skip", dependencies=auth)
    def skip_lead(lead_id: int):
        get_lead(lead_id)
        db.update_lead(lead_id, status="rejected")
        return dict(db.lead(lead_id))

    # ---------------- performa ----------------
    @app.get("/api/performance", dependencies=auth)
    def performance(days: int = 30):
        return metrics.summary(db, max(1, min(days, 90)))

    # ---------------- job manual ----------------
    @app.get("/api/jobs", dependencies=auth)
    def jobs():
        with _jobs_lock:
            return dict(_jobs)

    @app.post("/api/jobs/{name}", dependencies=auth)
    def run_job(name: JobName):
        fns: dict[str, Callable[[], None]] = {
            "generate": lambda: pipeline.run_generate(db),
            "publish": lambda: pipeline.run_publish(db),
            "mentions": lambda: hunter.scan_mentions(db),
            "comments": lambda: comments.scan_comments(db),
            "search": lambda: search.scan_all(db),
            "metrics": lambda: metrics.refresh(db),
        }
        return _start_job(name, fns[name])

    # ---------------- login akun platform (OAuth) ----------------
    @app.post("/api/oauth/{platform}/start", dependencies=auth)
    def oauth_start(platform: str):
        if platform not in PLATFORMS:
            raise HTTPException(404, "platform tidak dikenal")
        if platform in ATPROTO_PLATFORMS:
            raise HTTPException(409, "Bluesky login lewat /api/bluesky/login dengan handle")
        try:
            return {"url": oauth.begin_login(db, platform)}
        except RuntimeError as e:
            raise HTTPException(409, str(e))

    @app.delete("/api/oauth/{platform}", dependencies=auth)
    def oauth_disconnect(platform: str):
        if platform not in PLATFORMS:
            raise HTTPException(404, "platform tidak dikenal")
        # Facebook dan Instagram memakai satu login Meta: putuskan keduanya.
        targets = ("facebook", "instagram") if oauth.AUTH_FOR.get(platform) == "meta" else (platform,)
        for p in targets:
            db.delete_token(p)
        return {"disconnected": list(targets)}

    # ---- Bluesky: OAuth AT Protocol (PAR + PKCE + DPoP) ----
    @app.post("/api/bluesky/login", dependencies=auth)
    def bluesky_login(body: BlueskyLogin):
        if not body.handle.strip():
            raise HTTPException(422, "isi handle Bluesky, mis. rutinvestasi.bsky.social")
        try:
            return {"url": bluesky.begin_login(db, body.handle)}
        except Exception as e:
            log.warning("mulai login Bluesky gagal: %s", type(e).__name__)
            raise HTTPException(422, str(e)[:300])

    # Dokumen publik yang diambil server Bluesky (tanpa token dashboard).
    @app.get("/oauth/bluesky/client-metadata.json", include_in_schema=False)
    def bluesky_client_metadata():
        return bluesky.client_metadata()

    @app.get("/oauth/bluesky/jwks.json", include_in_schema=False)
    def bluesky_jwks():
        return bluesky.jwks()

    @app.get("/oauth/bluesky/callback", include_in_schema=False)
    def bluesky_callback(state: str = "", code: str = "", iss: str = "", error: str = "",
                         error_description: str = ""):
        # Alamat absolut: callback loopback datang di 127.0.0.1, dashboard mungkin di localhost.
        def back(ok: bool, msg: str):
            base = get_settings().dashboard_public_url.rstrip("/")
            return RedirectResponse(f"{base}/?" + urlencode({"oauth": "bluesky", "ok": int(ok), "msg": msg[:300]}),
                                    status_code=303)
        if error or not code:
            db.pop(f"oauth_state:{state}")
            return back(False, f"Login dibatalkan atau ditolak: {error_description or error or 'tanpa kode'}")
        try:
            return back(True, bluesky.complete_login(db, state, code, iss))
        except Exception as e:
            log.warning("login Bluesky gagal: %s", type(e).__name__)
            return back(False, f"Login gagal: {str(e)[:200]}")

    # Halaman redirect dari platform. Tanpa token dashboard (browser datang dari situs platform);
    # keamanannya dari `state` acak sekali pakai yang hanya dibuat lewat /api/oauth/.../start.
    @app.get("/oauth/{provider}/callback", include_in_schema=False)
    def oauth_callback(provider: str, state: str = "", code: str = "", error: str = "",
                       error_description: str = ""):
        def back(ok: bool, msg: str):
            return RedirectResponse("/?" + urlencode({"oauth": provider, "ok": int(ok), "msg": msg[:300]}),
                                    status_code=303)

        if provider not in oauth.PROVIDERS:
            raise HTTPException(404, "platform tidak dikenal")
        if error or not code:
            db.pop(f"oauth_state:{state}")
            return back(False, f"Login dibatalkan atau ditolak: {error_description or error or 'tanpa kode'}")
        try:
            return back(True, oauth.complete_login(db, provider, state, code))
        except Exception as e:
            log.warning("login %s gagal: %s", provider, type(e).__name__)
            detail = str(e)
            if hasattr(e, "response"):  # httpx.HTTPStatusError: jangan tampilkan URL bertoken
                detail = f"platform menolak penukaran kode (HTTP {e.response.status_code})"
            return back(False, f"Login gagal: {detail}")

    # ---------------- brand & pengaturan ----------------
    @app.get("/api/brand")
    def brand():
        b = get_brand()
        return {"name": b.name, "primary": b.primary, "accent": b.accent,
                "primary_deep": b.primary_deep, "navy": b.navy, "has_logo": b.logo_png is not None}

    @app.get("/api/brand/logo")
    def brand_logo():
        b = get_brand()
        if not b.logo_png:
            raise HTTPException(404, "logo belum diunduh")
        return FileResponse(b.logo_png, media_type="image/png")

    @app.get("/api/settings", dependencies=auth)
    def settings():
        # Hanya nilai yang tidak rahasia.
        return {
            "site_url": s.site_url,
            "utm_enabled": s.utm_enabled,
            "metrics_days": s.metrics_days,
            "metrics_feedback": s.metrics_feedback,
            "timezone": s.tz_name,
            "content_generate_at": s.content_generate_at,
            "content_publish_at": s.content_publish_at,
            "article_publish_at": s.article_publish_at,
            "threads_extra_posts": s.threads_extra_posts,
            "threads_morning_at": s.threads_morning_at,
            "threads_noon_at": s.threads_noon_at,
            "content_auto_publish": s.content_auto_publish,
            "x_mention_autoreply": s.x_mention_autoreply,
            "x_lead_search_enabled": s.x_lead_search_enabled,
            "threads_lead_search_enabled": s.threads_lead_search_enabled,
            "youtube_lead_search_enabled": s.youtube_lead_search_enabled,
            "instagram_lead_search_enabled": s.instagram_lead_search_enabled,
            "bluesky_lead_search_enabled": s.bluesky_lead_search_enabled,
            "x_max_replies_per_day": s.x_max_replies_per_day,
            "comment_autoreply": s.comment_autoreply,
            "comment_max_replies_per_day": s.comment_max_replies_per_day,
            "video_enabled": s.video_enabled,
            "tiktok_privacy_level": s.tiktok_privacy_level,
            "youtube_privacy_status": s.youtube_privacy_status,
            "threads_configured": bool(s.threads_app_id and s.threads_app_secret),
            "meta_configured": bool(s.meta_app_id and s.meta_app_secret),
            "youtube_configured": bool(s.youtube_client_id and s.youtube_client_secret),
            "website_endpoint_configured": bool(s.website_publish_url),
            "telegram_configured": bool(s.telegram_bot_token and s.telegram_chat_id),
        }

    # ---------------- pengaturan AI (bisa diisi dari dashboard) ----------------
    def ai_view() -> dict:
        ai, over = ai_settings(), ai_overrides()
        key = ai["llm_api_key"]
        return {
            "llm_provider": ai["llm_provider"],
            "llm_base_url": ai["llm_base_url"],
            "llm_model": ai["llm_model"],
            "llm_filter_model": ai["llm_filter_model"],
            # API key tidak pernah dikirim ke browser: hanya status dan 4 karakter terakhir.
            "api_key_set": bool(key),
            "api_key_hint": f"…{key[-4:]}" if len(key) >= 12 else "",
            "from_dashboard": sorted(over),
        }

    @app.get("/api/settings/ai", dependencies=auth)
    def get_ai():
        return ai_view()

    @app.put("/api/settings/ai", dependencies=auth)
    def put_ai(body: AISettingsIn):
        provider = body.llm_provider.strip()
        if provider not in AI_PROVIDERS:
            raise HTTPException(422, f"penyedia harus salah satu dari: {', '.join(AI_PROVIDERS)}")
        base = body.llm_base_url.strip()
        if provider == "openai_compatible" and not base:
            raise HTTPException(422, "endpoint wajib diisi untuk penyedia OpenAI-compatible")
        if base and not base.startswith(("https://", "http://")):
            raise HTTPException(422, "endpoint harus diawali https:// atau http://")
        if not body.llm_model.strip():
            raise HTTPException(422, "model wajib diisi")
        values: dict[str, str | None] = {
            "llm_provider": provider, "llm_base_url": base, "llm_model": body.llm_model.strip(),
            "llm_filter_model": body.llm_filter_model.strip() or body.llm_model.strip(),
        }
        if body.llm_api_key is not None:
            values["llm_api_key"] = body.llm_api_key.strip() or None
        save_ai_settings(values)
        log.info("pengaturan AI diubah dari dashboard: %s", ", ".join(k for k in values if k != "llm_api_key"))
        return ai_view()

    @app.delete("/api/settings/ai", dependencies=auth)
    def reset_ai():
        """Hapus semua nilai AI dari dashboard; kembali memakai .env."""
        save_ai_settings({k: None for k in ("llm_provider", "llm_base_url", "llm_api_key", "llm_model",
                                            "llm_filter_model")})
        return ai_view()

    @app.post("/api/settings/ai/test", dependencies=auth)
    def test_ai():
        """Panggilan kecil untuk memastikan endpoint, key, dan model bekerja."""
        ai = ai_settings()
        if ai["llm_provider"] == "anthropic" and not ai["llm_api_key"]:
            return {"ok": False, "message": "API key belum diisi. Tempel key dari console.anthropic.com lalu Simpan."}
        t0 = time.time()
        try:
            llm.generate("Balas dengan JSON sesuai schema.", "Jawab ok=true.", _Ping, effort="low", max_tokens=512)
        except Exception as e:
            msg = str(e)
            ai = ai_settings()
            if ai["llm_api_key"]:
                msg = msg.replace(ai["llm_api_key"], "***")  # jangan bocorkan key di pesan error
            return {"ok": False, "message": f"{type(e).__name__}: {msg[:300]}"}
        return {"ok": True, "message": f"Terhubung ({time.time() - t0:.1f} detik)"}

    # ---------------- file dashboard (SPA) ----------------
    if DIST.exists():
        app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            f = (DIST / path).resolve()
            if path and f.is_file() and DIST in f.parents:
                return FileResponse(f)
            return FileResponse(DIST / "index.html")

    return app


def serve(host: str, port: int) -> None:
    import uvicorn

    if not get_settings().dashboard_token:
        raise SystemExit("DASHBOARD_TOKEN belum diisi di .env; dashboard tidak dijalankan.")
    uvicorn.run(create_app(), host=host, port=port, log_level="info")
