"""Lapisan AI yang bisa diganti penyedianya lewat .env (LLM_PROVIDER).

- `anthropic`          : Claude API (SDK resmi `anthropic`).
- `openai_compatible`  : endpoint /chat/completions bergaya OpenAI. Dipakai untuk
                         OpenAI, Google Gemini (endpoint OpenAI-compatible), DeepSeek,
                         Groq, OpenRouter, atau model lokal lewat Ollama/vLLM.

Semua pemanggil cukup memakai `generate(system, prompt, OutputModel)` dan menerima
objek Pydantic yang sudah tervalidasi, apa pun penyedianya.
"""
from __future__ import annotations

import json
import logging
import re
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from .config import get_settings

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)


class LLMRefusal(RuntimeError):
    pass


def generate(
    system: str,
    prompt: str,
    output: type[T],
    *,
    model: str | None = None,
    effort: str = "medium",
    max_tokens: int = 16000,
) -> T:
    s = get_settings()
    provider = s.llm_provider.lower()
    if provider == "anthropic":
        return _anthropic(system, prompt, output, model or s.llm_model, effort, max_tokens)
    if provider in ("openai_compatible", "openai"):
        return _openai_compatible(system, prompt, output, model or s.llm_model, max_tokens)
    raise ValueError(f"LLM_PROVIDER tidak dikenal: {s.llm_provider}")


# ------------------------------------------------------------------ Claude

FALLBACK_BETA = "server-side-fallback-2026-07-01"
_FALLBACK_FAMILIES = ("claude-opus-5", "claude-sonnet-5", "claude-fable-5")
_anthropic_client = None


def _anthropic(system: str, prompt: str, output: type[T], model: str, effort: str, max_tokens: int) -> T:
    import anthropic  # hanya dibutuhkan bila provider = anthropic

    global _anthropic_client
    if _anthropic_client is None:
        _anthropic_client = anthropic.Anthropic(api_key=get_settings().llm_api_key or None, max_retries=4)

    kwargs: dict = {}
    if model.startswith(_FALLBACK_FAMILIES):
        kwargs = {"betas": [FALLBACK_BETA], "fallbacks": "default"}

    resp = _anthropic_client.beta.messages.parse(
        model=model,
        max_tokens=max_tokens,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": effort},
        output_format=output,
        **kwargs,
    )
    if resp.stop_reason == "refusal":
        raise LLMRefusal(f"model menolak permintaan (request {resp._request_id})")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError(f"keluaran terpotong max_tokens (request {resp._request_id})")
    if resp.parsed_output is None:
        raise RuntimeError(f"keluaran tidak bisa diparse (request {resp._request_id})")
    log.info("llm anthropic model=%s in=%s out=%s", resp.model, resp.usage.input_tokens, resp.usage.output_tokens)
    return resp.parsed_output


# ------------------------------------------------- OpenAI-compatible (umum)

_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)


def _extract_json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("\n") + 1:] if "\n" in text else text
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = _JSON_BLOCK.search(text)
        if not m:
            raise
        return json.loads(m.group(0))


def _openai_compatible(system: str, prompt: str, output: type[T], model: str, max_tokens: int) -> T:
    s = get_settings()
    if not s.llm_base_url:
        raise ValueError("LLM_BASE_URL wajib diisi untuk provider openai_compatible")
    schema = json.dumps(output.model_json_schema(), ensure_ascii=False)
    sys_msg = (
        system
        + "\n\nBalas HANYA dengan satu objek JSON valid (tanpa teks lain, tanpa ```), "
        + "sesuai JSON Schema berikut:\n" + schema
    )
    messages = [{"role": "system", "content": sys_msg}, {"role": "user", "content": prompt}]
    headers = {"Content-Type": "application/json"}
    if s.llm_api_key:
        headers["Authorization"] = f"Bearer {s.llm_api_key}"
    url = s.llm_base_url.rstrip("/") + "/chat/completions"

    last_err: Exception | None = None
    for attempt in range(3):
        body = {"model": model, "messages": messages, "max_tokens": max_tokens,
                "response_format": {"type": "json_object"}}
        r = httpx.post(url, json=body, headers=headers, timeout=300)
        if r.status_code == 400 and "response_format" in r.text:
            body.pop("response_format")  # beberapa server tidak mendukung JSON mode
            r = httpx.post(url, json=body, headers=headers, timeout=300)
        if r.status_code in (429, 500, 502, 503, 504):
            last_err = RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
            continue
        r.raise_for_status()
        choice = r.json()["choices"][0]
        text = choice["message"].get("content") or ""
        if choice.get("finish_reason") == "length":
            raise RuntimeError("keluaran terpotong max_tokens")
        try:
            result = output.model_validate(_extract_json(text))
            log.info("llm openai_compatible model=%s ok", model)
            return result
        except (json.JSONDecodeError, ValidationError) as e:
            last_err = e
            messages += [
                {"role": "assistant", "content": text},
                {"role": "user", "content": f"JSON tidak valid terhadap schema: {str(e)[:500]}. Kirim ulang JSON yang benar saja."},
            ]
    raise RuntimeError(f"gagal mendapat JSON valid dari model: {last_err}")
