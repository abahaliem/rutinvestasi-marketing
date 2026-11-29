"""API untuk dashboard (Vue 3) + penyaji file hasil build dashboard.

Jalankan: `rmkt dashboard` (default 127.0.0.1:8080). Pasang di belakang reverse proxy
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

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import pipeline
from ..brand import get_brand
from ..config import get_settings
from ..content import generator
from ..db import DB
from ..leads import hunter

log = logging.getLogger(__name__)
DIST = Path(__file__).resolve().parents[3] / "dashboard" / "dist"
CHANNELS = ("article", "x_thread", "tiktok")


# ------------------------------------------------------------------ auth

def require_token(request: Request) -> None:
    expected = get_settings().dashboard_token
    got = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not expected or not secrets.compare_digest(got.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="token dashboard salah")


# ------------------------------------------------------------------ jobs

JobName = Literal["generate", "publish", "mentions", "search"]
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
            d["has_video"] = r["channel"] == "tiktok" and pipeline.video_path(r["day"]).exists()
        return d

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
            if not tok:
                return {"connected": False}
            return {"connected": True, "username": tok.get("username"),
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
            "logins": {"x": login("x"), "tiktok": login("tiktok")},
            "schedule": {"generate_at": s.content_generate_at, "publish_at": s.content_publish_at,
                         "auto_publish": s.content_auto_publish},
        }

    # ---------------- konten ----------------
    @app.get("/api/content", dependencies=auth)
    def list_content(days: int = 30, status: str | None = None, channel: str | None = None):
        since = (pipeline.today() - timedelta(days=max(1, min(days, 365)))).isoformat()
        q, args = "SELECT * FROM content WHERE day>=?", [since]
        if status:
            q += " AND status=?"
            args.append(status)
        if channel:
            q += " AND channel=?"
            args.append(channel)
        with db.conn() as c:
            return [row_dict(r) for r in c.execute(q + " ORDER BY day DESC, id", args)]

    @app.get("/api/content/{content_id}", dependencies=auth)
    def content_detail(content_id: int):
        return row_dict(get_content(content_id), with_payload=True)

    @app.put("/api/content/{content_id}", dependencies=auth)
    def edit_content(content_id: int, body: ContentEdit):
        r = get_content(content_id)
        if r["status"] == "published":
            raise HTTPException(409, "konten yang sudah terbit tidak bisa diedit")
        try:
            issues = generator.check_channel(r["channel"], body.payload)
        except (KeyError, TypeError) as e:
            raise HTTPException(422, f"format konten tidak lengkap: {e}")
        status = "blocked" if issues else ("approved" if r["status"] == "approved" else "draft")
        db.update_content(content_id, payload=body.payload, issues=issues, status=status, error=None)
        if r["channel"] == "tiktok":
            pipeline.video_path(r["day"]).unlink(missing_ok=True)  # dirender ulang saat terbit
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
        if r["status"] not in ("approved", "failed", "draft", "blocked"):
            raise HTTPException(409, f"status {r['status']} tidak bisa diterbitkan")
        db.update_content(content_id, status="approved")
        return _start_job(f"publish-{content_id}", lambda: pipeline.publish_row(db, db.content(content_id)))

    @app.get("/api/content/{content_id}/video", dependencies=auth)
    def video(content_id: int):
        r = get_content(content_id)
        p = pipeline.video_path(r["day"])
        if r["channel"] != "tiktok" or not p.exists():
            raise HTTPException(404, "video belum ada")
        return FileResponse(p, media_type="video/mp4")

    # ---------------- lead ----------------
    @app.get("/api/leads", dependencies=auth)
    def list_leads(status: str | None = "pending", limit: int = 100):
        q, args = "SELECT * FROM leads", []
        if status:
            q += " WHERE status=?"
            args.append(status)
        q += " ORDER BY id DESC LIMIT ?"
        args.append(max(1, min(limit, 500)))
        with db.conn() as c:
            return [dict(r) for r in c.execute(q, args)]

    @app.put("/api/leads/{lead_id}", dependencies=auth)
    def edit_lead(lead_id: int, body: LeadEdit):
        r = get_lead(lead_id)
        if r["status"] == "replied":
            raise HTTPException(409, "sudah dibalas")
        from .. import guardrails
        issues = guardrails.check_text(body.draft) + guardrails.check_x_posts([body.draft])
        if issues:
            raise HTTPException(422, "; ".join(issues))
        db.update_lead(lead_id, draft=body.draft)
        return dict(db.lead(lead_id))

    @app.post("/api/leads/{lead_id}/send", dependencies=auth)
    def send_lead(lead_id: int):
        get_lead(lead_id)
        msg = hunter.send_reply(db, lead_id)
        return {"message": msg, "lead": dict(db.lead(lead_id))}

    @app.post("/api/leads/{lead_id}/skip", dependencies=auth)
    def skip_lead(lead_id: int):
        get_lead(lead_id)
        db.update_lead(lead_id, status="rejected")
        return dict(db.lead(lead_id))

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
            "search": lambda: hunter.scan_search(db),
        }
        return _start_job(name, fns[name])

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
            "timezone": s.tz_name,
            "llm_provider": s.llm_provider,
            "llm_model": s.llm_model,
            "llm_filter_model": s.llm_filter_model,
            "content_generate_at": s.content_generate_at,
            "content_publish_at": s.content_publish_at,
            "content_auto_publish": s.content_auto_publish,
            "x_mention_autoreply": s.x_mention_autoreply,
            "x_lead_search_enabled": s.x_lead_search_enabled,
            "x_max_replies_per_day": s.x_max_replies_per_day,
            "tiktok_privacy_level": s.tiktok_privacy_level,
            "website_endpoint_configured": bool(s.website_publish_url),
            "telegram_configured": bool(s.telegram_bot_token and s.telegram_chat_id),
        }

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
