"""Konfigurasi dari environment / file .env di server."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    tz_name: str = "Asia/Jakarta"
    data_dir: Path = Path("./data")
    output_dir: Path = Path("./output")
    site_url: str = "https://rutinvestasi.com"
    utm_enabled: bool = True          # tandai link ke situs dengan utm_source/medium/campaign
    metrics_days: int = Field(default=30, ge=1, le=90)  # ambil metrik postingan sekian hari terakhir
    metrics_feedback: bool = True     # pakai performa konten lama sebagai acuan konten berikutnya

    # anthropic | openai_compatible
    llm_provider: str = "anthropic"
    llm_api_key: str = ""
    llm_base_url: str = ""          # wajib untuk openai_compatible
    llm_model: str = "claude-opus-5-5"
    llm_filter_model: str = "claude-haiku-5-5"

    content_generate_at: str = "05:30"
    content_publish_at: str = "19:00"   # sosmed: puncak pemakaian malam
    article_publish_at: str = "07:00"   # artikel website: pembaca blog paling aktif pagi hari kerja
    content_auto_publish: bool = True
    # Dua postingan pendek tambahan di Threads, di luar postingan utama jam CONTENT_PUBLISH_AT.
    threads_extra_posts: bool = True
    threads_morning_at: str = "07:30"
    threads_noon_at: str = "12:00"

    # Laporan pengikut harian (Instagram + Facebook + Threads) ke Telegram terhadap target.
    follower_report_at: str = "08:00"
    follower_target: int = 1000
    follower_target_date: str = "2027-02-02"

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    x_client_id: str = ""
    x_client_secret: str = ""
    x_redirect_uri: str = ""
    x_lead_search_enabled: bool = False
    # Pencarian lead di platform lain (draft balasan selalu dikirim manual).
    threads_lead_search_enabled: bool = False    # butuh izin threads_keyword_search (App Review)
    youtube_lead_search_enabled: bool = False    # memakai kuota YouTube Data API
    instagram_lead_search_enabled: bool = False   # butuh Instagram Public Content Access (App Review)
    bluesky_lead_search_enabled: bool = True      # gratis, tanpa review; jalan bila Bluesky sudah login
    x_mention_autoreply: bool = True
    x_max_replies_per_day: int = Field(default=20, ge=0, le=100)

    # Balas otomatis komentar di postingan kita (Threads, Instagram, Facebook, YouTube).
    comment_autoreply: bool = True
    comment_max_replies_per_day: int = Field(default=50, ge=0, le=300)  # per platform
    # Pantau postingan influencer (daftar diisi di dashboard). Draft selalu dikirim manual.
    watch_enabled: bool = True
    watch_days: int = Field(default=3, ge=1, le=14)
    watch_post_comment: bool = True  # draft satu komentar dari akun kita di tiap postingan baru
    comment_watch_days: int = Field(default=7, ge=1, le=30)  # pantau postingan sekian hari terakhir

    tiktok_client_key: str = ""
    tiktok_client_secret: str = ""
    tiktok_redirect_uri: str = ""
    tiktok_privacy_level: str = "PUBLIC_TO_EVERYONE"

    # Threads API (app Threads di developers.facebook.com)
    threads_app_id: str = ""
    threads_app_secret: str = ""
    threads_redirect_uri: str = ""

    # Meta Graph API: satu login untuk Facebook Page dan Instagram (akun profesional
    # yang ditautkan ke Page tersebut).
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_redirect_uri: str = ""
    meta_page_id: str = ""          # wajib bila akun mengelola lebih dari satu Page
    meta_graph_version: str = "v27.0"

    # YouTube Data API v3 (Google Cloud OAuth client)
    youtube_client_id: str = ""
    youtube_client_secret: str = ""
    youtube_redirect_uri: str = ""
    # private | unlisted | public. App Google yang belum diverifikasi hanya boleh private.
    youtube_privacy_status: str = "public"

    website_publish_url: str = ""
    website_publish_token: str = ""

    # False: tanpa skrip dan render video. Instagram dan Facebook memakai gambar harian; TikTok dan YouTube dilewati.
    # Dengan video aktif, Instagram dan Facebook mendapat dua video: jam ini (musik) dan malam (suara orang).
    video_enabled: bool = False
    video_noon_at: str = "12:00"
    video_keep_days: int = 14  # video yang lebih tua dihapus tiap malam; platform menyimpan salinannya sendiri
    image_morning_at: str = "07:30"  # gambar harian di Instagram dan Facebook saat video aktif
    tts_voice: str = "id-ID-GadisNeural,id-ID-ArdiNeural"  # bergantian, dipisah koma

    # Foto stok untuk gambar konten (gratis: https://pixabay.com/api/docs/). Kosong = latar brand polos.
    pixabay_api_key: str = ""

    # Dashboard web (Vue 3). Token panjang acak, mis. `openssl rand -hex 32`.
    dashboard_token: str = ""
    # Alamat dashboard yang dibuka di browser. Redirect URI OAuth default:
    # <DASHBOARD_PUBLIC_URL>/oauth/<x|tiktok|threads|meta|youtube>/callback
    dashboard_public_url: str = "http://127.0.0.1:8081"

    def redirect_uri(self, provider: str) -> str:
        explicit = getattr(self, f"{provider}_redirect_uri", "")
        return explicit or f"{self.dashboard_public_url.rstrip('/')}/oauth/{provider}/callback"

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.tz_name)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "rmkt.db"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    s.output_dir.mkdir(parents=True, exist_ok=True)
    return s


# ---------------------------------------------------------------- pengaturan AI dari dashboard
# Penyedia, endpoint, API key, dan model AI bisa diisi dari dashboard (menu Pengaturan) supaya tidak
# perlu mengedit .env. Nilai dari dashboard disimpan di database lokal (data/rmkt.db, tidak pernah
# di-commit) dan MENIMPA nilai .env. Dibaca ulang tiap panggilan, jadi proses `rmkt run` yang sedang
# berjalan langsung memakai nilai baru tanpa restart.

AI_KEYS = ("llm_provider", "llm_base_url", "llm_api_key", "llm_model", "llm_filter_model")
AI_PROVIDERS = ("anthropic", "openai_compatible")
_AI_PREFIX = "config:"


def ai_overrides() -> dict[str, str]:
    """Nilai AI yang diisi dari dashboard (hanya yang ada)."""
    from .db import DB  # impor di sini: db tidak bergantung pada config

    db = DB(get_settings().db_path)
    out = {}
    for k in AI_KEYS:
        v = db.get(_AI_PREFIX + k)
        if v is not None:
            out[k] = v
    return out


def ai_settings() -> dict[str, str]:
    """Pengaturan AI efektif: nilai dashboard, bila tidak ada pakai .env."""
    s = get_settings()
    return {**{k: getattr(s, k) for k in AI_KEYS}, **ai_overrides()}


def save_ai_settings(values: dict[str, str | None]) -> None:
    """Simpan nilai dari dashboard. None = hapus (kembali ke .env)."""
    from .db import DB

    db = DB(get_settings().db_path)
    for k, v in values.items():
        if k not in AI_KEYS:
            raise KeyError(k)
        if v is None:
            db.pop(_AI_PREFIX + k)
        else:
            db.set(_AI_PREFIX + k, v)
