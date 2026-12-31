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
import time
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
    temperature: float = 0.7,  # hanya openai_compatible; diabaikan model yang sedang berpikir
) -> T:
    ai = ai_settings()  # nilai dari dashboard menimpa .env, dibaca ulang tiap panggilan
    provider = ai["llm_provider"].lower()
    if provider == "anthropic":
        return _anthropic(system, prompt, output, model or ai["llm_model"], effort, max_tokens, ai)
    if provider in ("openai_compatible", "openai"):
        return _openai_compatible(system, prompt, output, model or ai["llm_model"], effort, max_tokens, ai, temperature)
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


ATTEMPTS = 3


def strict_schema(output: type[BaseModel]) -> dict:
    """JSON Schema mode ketat: semua field wajib, tanpa field tambahan, tanpa nilai bawaan."""
    def walk(node):
        if isinstance(node, list):
            return [walk(n) for n in node]
        if not isinstance(node, dict):
            return node
        out = {k: walk(v) for k, v in node.items() if not (k == "default" and "properties" not in node)}
        if isinstance(node.get("properties"), dict):
            out["required"] = list(node["properties"])
            out["additionalProperties"] = False
        return out
    return walk(output.model_json_schema())


def _drop_unsupported(options: dict, error: str) -> None:
    """Kurangi opsi yang ditolak server (HTTP 400); opsi yang tidak dikenali penyebabnya dilepas semua."""
    if re.search(r"response_format|schema", error) and "response_format" in options:
        if options["response_format"]["type"] == "json_schema":
            options["response_format"] = {"type": "json_object"}
        else:
            del options["response_format"]
        return
    named = [k for k in options if k in error or k.split("_")[0] in error]
    for k in named or list(options):
        del options[k]


def _pause(attempt: int, retry_after: str | None = None) -> None:
    if attempt < ATTEMPTS:
        wait = int(retry_after) if (retry_after or "").isdigit() else 3 * 3 ** (attempt - 1)
        time.sleep(min(wait, 60))


def _openai_compatible(system: str, prompt: str, output: type[T], model: str, effort: str, max_tokens: int,
                       ai: dict[str, str], temperature: float) -> T:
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
    # Tingkat berpikir selalu dikirim: tanpa itu penyedia boleh memilih sendiri tiap permintaan (dok. Netra),
    # dan model DeepSeek tanpa berpikir sering salah hitung.
    options: dict = {"reasoning_effort": effort, "temperature": temperature, "response_format": {
        "type": "json_schema",
        "json_schema": {"name": output.__name__, "strict": True, "schema": strict_schema(output)}}}

    last_err: Exception | None = None
    attempt = 0
    while attempt < ATTEMPTS:
        body = {"model": model, "messages": messages, "max_tokens": max_tokens, **options}
        try:
            r = httpx.post(url, json=body, headers=headers, timeout=300)
        except httpx.TransportError as e:
            last_err = e
            attempt += 1
            _pause(attempt)
            continue
        if r.status_code == 400 and options:
            _drop_unsupported(options, r.text)  # tidak dihitung sebagai percobaan; options selalu menyusut
            continue
        attempt += 1
        if r.status_code in (429, 500, 502, 503, 504):
            last_err = RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
            _pause(attempt, r.headers.get("retry-after"))
            continue
        r.raise_for_status()
        try:
            data = _response_json(r.text)
            choice = data["choices"][0]
        except (json.JSONDecodeError, KeyError, IndexError) as e:
            last_err = e
            continue
        inp, cached, out = _openai_usage(data.get("usage"))
        log.info("llm openai_compatible model=%s in=%s cache_read=%s out=%s", model, inp, cached, out)
        text = choice["message"].get("content") or ""
        if choice.get("finish_reason") == "length":
            last_err = RuntimeError("keluaran terpotong max_tokens")
            max_tokens *= 2  # token berpikir ikut memakai jatah ini
            continue
        if not text.strip():  # mode JSON DeepSeek mengosongkan jawaban yang bukan JSON
            last_err = RuntimeError("jawaban kosong")
            continue
        try:
            return output.model_validate(_extract_json(text))
        except (json.JSONDecodeError, ValidationError) as e:
            last_err = e
            messages += [
                {"role": "assistant", "content": text},
                {"role": "user", "content": f"JSON tidak valid terhadap schema: {str(e)[:500]}. Kirim ulang JSON yang benar saja."},
            ]
    raise RuntimeError(f"gagal mendapat JSON valid dari model: {last_err}")
