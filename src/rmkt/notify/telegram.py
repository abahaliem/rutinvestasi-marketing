"""Bot Telegram: laporan harian, peringatan, dan tombol persetujuan satu ketukan."""
from __future__ import annotations

import logging
from typing import Callable

import httpx

from ..config import get_settings
from ..db import DB

log = logging.getLogger(__name__)


def _api(method: str, **body) -> dict:
    s = get_settings()
    if not s.telegram_bot_token:
        log.info("[telegram nonaktif] %s %s", method, str(body)[:200])
        return {}
    r = httpx.post(f"https://api.telegram.org/bot{s.telegram_bot_token}/{method}", json=body, timeout=40)
    r.raise_for_status()
    return r.json().get("result", {})


def send(text: str, buttons: list[tuple[str, str]] | None = None) -> None:
    body: dict = {"chat_id": get_settings().telegram_chat_id, "text": text[:4000],
                  "disable_web_page_preview": True}
    if buttons:
        body["reply_markup"] = {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in buttons]]}
    _api("sendMessage", **body)


Handler = Callable[[str, int], str]


def poll(db: DB, handlers: dict[str, Handler]) -> None:
    """Ambil tombol yang ditekan. callback_data = '<jenis>:<aksi>:<id>'."""
    s = get_settings()
    if not s.telegram_bot_token:
        return
    offset = int(db.get("tg_offset", "0") or 0)
    updates = _api("getUpdates", offset=offset, timeout=0, allowed_updates=["callback_query"]) or []
    for u in updates:
        db.set("tg_offset", str(u["update_id"] + 1))
        cq = u.get("callback_query")
        if not cq:
            continue
        chat_id = str(cq.get("message", {}).get("chat", {}).get("id", ""))
        if chat_id != str(s.telegram_chat_id):
            log.warning("callback dari chat tak dikenal diabaikan")
            continue
        try:
            kind, action, raw_id = cq["data"].split(":")
            result = handlers[kind](action, int(raw_id))
        except Exception as e:  # jangan sampai satu tombol menghentikan loop
            log.exception("callback gagal")
            result = f"Gagal: {e}"
        _api("answerCallbackQuery", callback_query_id=cq["id"], text=result[:190])
        _api("editMessageReplyMarkup", chat_id=chat_id, message_id=cq["message"]["message_id"],
             reply_markup={"inline_keyboard": []})
        send(result)
