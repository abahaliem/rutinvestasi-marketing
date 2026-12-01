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

from .config import ai_settings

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
    ai = ai_settings()  # nilai dari dashboard menimpa .env, dibaca ulang tiap panggilan
    provider = ai["llm_provider"].lower()
    if provider == "anthropic":
        return _anthropic(system, prompt, output, model or ai["llm_model"], effort, max_tokens, ai)
    if provider in ("openai_compatible", "openai"):
        return _openai_compatible(system, prompt, output, model or ai["llm_model"], max_tokens, ai)
    raise ValueError(f"penyedia AI tidak dikenal: {ai['llm_provider']}")


# ------------------------------------------------------------------ Claude

FALLBACK_BETA = "server-side-fallback-2026-07-01"
_FALLBACK_FAMILIES = ("claude-opus-5", "claude-sonnet-5", "claude-fable-5")
_anthropic_clients: dict[tuple[str, str], object] = {}


def _anthropic(system: str, prompt: str, output: type[T], model: str, effort: str, max_tokens: int,
               ai: dict[str, str]) -> T:
    import anthropic  # hanya dibutuhkan bila provider = anthropic

    # Klien per (key, endpoint): mengganti key di dashboard langsung dipakai.
    cache_key = (ai["llm_api_key"], ai["llm_base_url"])
    if cache_key not in _anthropic_clients:
        _anthropic_clients[cache_key] = anthropic.Anthropic(
            api_key=ai["llm_api_key"] or None, base_url=ai["llm_base_url"] or None, max_retries=4)
    _anthropic_client = _anthropic_clients[cache_key]

    kwargs: dict = {}
    if model.startswith(_FALLBACK_FAMILIES):
        kwargs = {"betas": [FALLBACK_BETA], "fallbacks": "default"}

    # Streaming: SDK menolak permintaan non-streaming dengan max_tokens besar (> ~21.000),
    # padahal paket konten harian memakai 32.000.
    with _anthropic_client.beta.messages.stream(
        model=model,
        max_tokens=max_tokens,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": effort},
        output_format=output,
        **kwargs,
    ) as stream:
        resp = stream.get_final_message()
    if resp.stop_reason == "refusal":
        raise LLMRefusal(f"model menolak permintaan (request {resp._request_id})")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError(f"keluaran terpotong max_tokens (request {resp._request_id})")
    if resp.parsed_output is None:
        raise RuntimeError(f"keluaran tidak bisa diparse (request {resp._request_id})")
    u = resp.usage
    log.info("llm anthropic model=%s in=%s cache_read=%s cache_write=%s out=%s", resp.model, u.input_tokens,
             getattr(u, "cache_read_input_tokens", 0) or 0, getattr(u, "cache_creation_input_tokens", 0) or 0,
             u.output_tokens)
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


def _response_json(text: str) -> dict:
    """Objek JSON pertama dari body. Sebagian proxy menambahkan 'data: [DONE]' setelah JSON utuh."""
    text = text.strip()
    if text.startswith("data:"):
        text = text[len("data:"):].lstrip()
    data, _ = json.JSONDecoder().raw_decode(text)
    return data


def _openai_usage(usage: dict | None) -> tuple:
    """(input tanpa cache, input dari cache, output). Format DeepSeek dan OpenAI; '?' bila server tidak kirim."""
    if not usage:
        return "?", "?", "?"
    prompt = usage.get("prompt_tokens") or 0
    if "prompt_cache_hit_tokens" in usage:  # DeepSeek
        cached = usage.get("prompt_cache_hit_tokens") or 0
    else:  # OpenAI dan sebagian besar server kompatibel
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    return max(prompt - cached, 0), cached, usage.get("completion_tokens", "?")


def _openai_compatible(system: str, prompt: str, output: type[T], model: str, max_tokens: int,
                       ai: dict[str, str]) -> T:
    if not ai["llm_base_url"]:
        raise ValueError("LLM_BASE_URL wajib diisi untuk provider openai_compatible")
    schema = json.dumps(output.model_json_schema(), ensure_ascii=False)
    sys_msg = (
        system
        + "\n\nBalas HANYA dengan satu objek JSON valid (tanpa teks lain, tanpa ```), "
        + "sesuai JSON Schema berikut:\n" + schema
    )
    messages = [{"role": "system", "content": sys_msg}, {"role": "user", "content": prompt}]
    headers = {"Content-Type": "application/json"}
    if ai["llm_api_key"]:
        headers["Authorization"] = f"Bearer {ai['llm_api_key']}"
    url = ai["llm_base_url"].rstrip("/") + "/chat/completions"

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
        data = _response_json(r.text)
        inp, cached, out = _openai_usage(data.get("usage"))
        log.info("llm openai_compatible model=%s in=%s cache_read=%s out=%s", model, inp, cached, out)
        choice = data["choices"][0]
        text = choice["message"].get("content") or ""
        if choice.get("finish_reason") == "length":
            raise RuntimeError("keluaran terpotong max_tokens")
        try:
            return output.model_validate(_extract_json(text))
        except (json.JSONDecodeError, ValidationError) as e:
            last_err = e
            messages += [
                {"role": "assistant", "content": text},
                {"role": "user", "content": f"JSON tidak valid terhadap schema: {str(e)[:500]}. Kirim ulang JSON yang benar saja."},
            ]
    raise RuntimeError(f"gagal mendapat JSON valid dari model: {last_err}")
