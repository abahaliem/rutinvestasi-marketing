"""Pengaturan AI dari dashboard: menimpa .env, key tidak pernah dikirim ke browser."""
import pytest
from fastapi.testclient import TestClient

from rmkt import llm
from rmkt.config import ai_settings, get_settings

TOKEN = "t" * 32
KEY = "sk-test-1234567890abcdWXYZ"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("DASHBOARD_TOKEN", TOKEN)
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("LLM_MODEL", "claude-opus-5-5")
    monkeypatch.setenv("LLM_API_KEY", "")
    get_settings.cache_clear()
    from rmkt.web.api import create_app
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {TOKEN}"
    yield c
    get_settings.cache_clear()


def test_save_overrides_env_and_hides_key(client):
    r = client.put("/api/settings/ai", json={
        "llm_provider": "openai_compatible", "llm_base_url": "https://api.deepseek.com/v1",
        "llm_model": "deepseek-chat", "llm_filter_model": "", "llm_api_key": KEY}).json()
    assert KEY not in str(r)
    assert r["api_key_set"] and r["api_key_hint"] == "…WXYZ"
    assert r["llm_filter_model"] == "deepseek-chat"
    ai = ai_settings()
    assert ai["llm_provider"] == "openai_compatible" and ai["llm_api_key"] == KEY


def test_key_kept_when_omitted_and_cleared_with_empty(client):
    base = {"llm_provider": "anthropic", "llm_model": "claude-opus-5-5"}
    client.put("/api/settings/ai", json={**base, "llm_api_key": KEY})
    client.put("/api/settings/ai", json=base)  # tanpa key: tetap
    assert ai_settings()["llm_api_key"] == KEY
    client.put("/api/settings/ai", json={**base, "llm_api_key": ""})  # kosong: hapus
    assert ai_settings()["llm_api_key"] == ""


def test_validation(client):
    assert client.put("/api/settings/ai", json={"llm_provider": "openai_compatible", "llm_model": "m"}).status_code == 422
    assert client.put("/api/settings/ai", json={"llm_provider": "x", "llm_model": "m"}).status_code == 422


def test_reset_back_to_env(client):
    client.put("/api/settings/ai", json={"llm_provider": "anthropic", "llm_model": "lain", "llm_api_key": KEY})
    r = client.delete("/api/settings/ai").json()
    assert r["llm_model"] == "claude-opus-5-5" and not r["api_key_set"] and r["from_dashboard"] == []


def test_connection_error_does_not_leak_key(client, monkeypatch):
    client.put("/api/settings/ai", json={"llm_provider": "anthropic", "llm_model": "m", "llm_api_key": KEY})
    def boom(*a, **k):
        raise RuntimeError(f"invalid key {KEY}")
    monkeypatch.setattr(llm, "generate", boom)
    r = client.post("/api/settings/ai/test").json()
    assert r["ok"] is False and KEY not in r["message"]
