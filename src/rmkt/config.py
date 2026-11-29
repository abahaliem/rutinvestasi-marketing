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

    # anthropic | openai_compatible
    llm_provider: str = "anthropic"
    llm_api_key: str = ""
    llm_base_url: str = ""          # wajib untuk openai_compatible
    llm_model: str = "claude-opus-5-5"
    llm_filter_model: str = "claude-haiku-5-5"

    content_generate_at: str = "05:30"
    content_publish_at: str = "19:00"
    content_auto_publish: bool = True

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    x_client_id: str = ""
    x_client_secret: str = ""
    x_redirect_uri: str = "http://127.0.0.1:8765/callback"
    x_lead_search_enabled: bool = False
    x_mention_autoreply: bool = True
    x_max_replies_per_day: int = Field(default=20, ge=0, le=100)

    tiktok_client_key: str = ""
    tiktok_client_secret: str = ""
    tiktok_redirect_uri: str = "https://rutinvestasi.com/oauth/tiktok/callback"
    tiktok_privacy_level: str = "SELF_ONLY"

    website_publish_url: str = ""
    website_publish_token: str = ""

    tts_voice: str = "id-ID-GadisNeural"

    # Dashboard web (Vue 3). Token panjang acak, mis. `openssl rand -hex 32`.
    dashboard_token: str = ""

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
