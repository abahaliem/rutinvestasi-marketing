"""Hasil DeepSeek harus konsisten: panggilan tahan gangguan, format dirapikan kode, fakta diperiksa penyunting."""
import importlib
import json
from datetime import date

import httpx
import pytest
import seo_sample
from pydantic import BaseModel

from rmkt import guardrails, llm
from rmkt.config import get_settings
from rmkt.content import editor, generator, seo
from rmkt.db import DB


class Out(BaseModel):
    ok: bool


GOOD = {"choices": [{"message": {"content": '{"ok": true}'}, "finish_reason": "stop"}]}


@pytest.fixture
def server(monkeypatch):
    """Server AI palsu: tiap panggilan mengambil satu jawaban dari daftar."""
    monkeypatch.setattr(llm, "ai_settings", lambda: {
        "llm_provider": "openai_compatible", "llm_base_url": "http://ai/v1", "llm_api_key": "", "llm_model": "m"})
    state = {"replies": [], "bodies": [], "sleeps": []}

    def post(url, json, **kw):
        state["bodies"].append({**json, "messages": list(json["messages"])})
        r = state["replies"].pop(0)
        if isinstance(r, Exception):
            raise r
        status, body = r if isinstance(r, tuple) else (200, r)
        kw = {"text": body} if isinstance(body, str) else {"json": body}
        return httpx.Response(status, request=httpx.Request("POST", url), **kw)
    monkeypatch.setattr(llm.httpx, "post", post)
    monkeypatch.setattr(llm.time, "sleep", state["sleeps"].append)
    return state


def reply(content, finish="stop"):
    return {"choices": [{"message": {"content": content}, "finish_reason": finish}]}


@pytest.mark.parametrize("first", [
    httpx.ReadTimeout("lama"), httpx.ConnectError("putus"), (503, "sibuk"), (429, "antre"),
    reply('{"ok": tr', "length"), reply("     "), "bukan json",
])
def test_temporary_trouble_is_retried(server, first):
    server["replies"] = [first, GOOD]
    assert llm.generate("s", "p", Out).ok is True
    assert len(server["bodies"][1]["messages"]) == 2  # tidak mengirim balik jawaban kosong/terpotong


def test_busy_server_gets_a_growing_pause(server):
    server["replies"] = [(503, "x"), (503, "x"), GOOD]
    llm.generate("s", "p", Out)
    assert len(server["sleeps"]) == 2 and 0 < server["sleeps"][0] < server["sleeps"][1]


def test_wrong_key_is_not_retried(server):
    server["replies"] = [(401, "x"), GOOD]
    with pytest.raises(httpx.HTTPStatusError):
        llm.generate("s", "p", Out)
    assert len(server["bodies"]) == 1


def test_temperature_is_sent_and_dropped_when_unsupported(server):
    server["replies"] = [(400, "temperature is not supported"), GOOD]
    llm.generate("s", "p", Out, temperature=0.2)
    assert server["bodies"][0]["temperature"] == 0.2 and "temperature" not in server["bodies"][1]


# ---------------- format dirapikan kode ----------------

def test_list_after_intro_line_is_not_torn_apart():
    text = "Ini yang sering terjadi:\n" + "\n".join(
        f"- Kesalahan nomor {i} yang cukup panjang untuk dibaca. Perbaiki dengan langkah yang jelas dan mudah." for i in range(6))
    out = seo.tidy_markdown(text)
    assert out == text.replace(":\n-", ":\n\n-") and seo._paragraphs(out) == ["Ini yang sering terjadi:"]


def test_table_without_separator_is_repaired():
    out = seo.tidy_markdown("Contoh:\n\n| A | B |\n| 1 | 2 |\n| 3 | 4 |")
    assert out == "Contoh:\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |"


def test_valid_markdown_is_left_alone():
    md = seo_sample.article()["markdown"]
    assert seo.tidy_markdown(md) == md and seo.tidy_markdown("```\n| a |\n| b |\n```") == "```\n| a |\n| b |\n```"


def test_reader_is_always_called_kamu():
    assert guardrails.use_kamu("Anda bisa. Pola Anda, andalan dan ANDA.") == "Kamu bisa. Pola kamu, andalan dan ANDA."


# ---------------- penyunting ----------------

@pytest.fixture
def real_editor(monkeypatch):
    monkeypatch.undo()
    return importlib.reload(editor)


def _edits(mod, monkeypatch, *items):
    monkeypatch.setattr(mod.llm, "generate", lambda *a, **k: mod.Review(
        fixes=[mod.Fix(quote=q, reason="keliru", replacement=r) for q, r in items]))


def test_editor_replaces_only_the_wrong_sentence(real_editor, monkeypatch):
    _edits(real_editor, monkeypatch, ("Bumi datar.", "Bumi bulat."), ("tidak ada di teks", "x"))
    got = real_editor.review({"article": "Awal. Bumi datar. Akhir."}, "", lambda f, t: [])
    assert got == {"article": "Awal. Bumi bulat. Akhir."}


def test_editor_cannot_break_the_rules(real_editor, monkeypatch):
    _edits(real_editor, monkeypatch, ("Aman.", "Pasti untung."), ("Salah.", "Benar."))
    got = real_editor.review({"a": "Aman. Salah."}, "", lambda f, t: ["janji untung"] if "Pasti" in t else [])
    assert got == {"a": "Aman. Benar."}


def test_editor_skips_ambiguous_and_oversized_fixes(real_editor, monkeypatch):
    _edits(real_editor, monkeypatch, ("sama", "beda"), ("Pendek.", "kata " * 200))
    assert real_editor.review({"a": "sama sama. Pendek."}, "", lambda f, t: []) == {"a": "sama sama. Pendek."}


def test_editor_failure_keeps_text(real_editor, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("mati")
    monkeypatch.setattr(real_editor.llm, "generate", boom)
    assert real_editor.review({"a": "Teks."}, "", lambda f, t: []) == {"a": "Teks."}


def _db(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    monkeypatch.setattr(generator.news, "fetch_news", lambda: [])
    return DB(tmp_path / "t.db")


def test_daily_article_and_thread_go_through_the_editor(tmp_path, monkeypatch):
    db = _db(tmp_path, monkeypatch)
    monkeypatch.setattr(generator, "active_channels", lambda db: ["article", "threads"])
    thread = ["Gaji habis di tanggal muda?", "Coba catat dulu.", "Kamu tim mana?"]

    def fake(system, prompt, output, **k):
        data = {"image": generator.ImageBrief(photo_query="money", headline="Total aset?", highlight="", alt_text="Uang"),
                "article": generator.Article(**seo_sample.article()), "threads": thread}
        return output(**{f: data[f] for f in output.model_fields})
    monkeypatch.setattr(generator.llm, "generate", fake)
    monkeypatch.setattr(editor, "review", lambda texts, facts, check: {
        k: v.replace("Cukup sebulan sekali.", "Cukup tiap bulan.").replace("Coba catat dulu.", "Coba tulis dulu.")
        for k, v in texts.items()})
    rows = [db.content(i) for i in generator.generate_daily(db, date(2026, 12, 1))]
    got = {r["channel"]: json.loads(r["payload"]) for r in rows}
    assert "Cukup tiap bulan." in got["article"]["markdown"]
    assert got["threads"]["posts"][1] == "Coba tulis dulu."


# ---------------- Threads tambahan ----------------

def test_extra_post_gets_second_rewrite_and_keeps_the_best(tmp_path, monkeypatch):
    db = _db(tmp_path, monkeypatch)
    good = "Gaji habis sebelum akhir bulan. Kamu mulai catat dari mana?"
    replies = ["Pasti untung. Mau?", "Pasti untung 2 juta. Mau?", good]
    calls = []

    def fake(system, prompt, output, **k):
        calls.append(prompt)
        return output(**{f: replies[len(calls) - 1] for f in output.model_fields})
    monkeypatch.setattr(generator.llm, "generate", fake)
    row = db.content(generator.generate_threads_extra(db, date(2026, 12, 1), ["threads_pagi"])[0])
    assert json.loads(row["payload"])["posts"] == [good] and row["issues"] == "[]" and len(calls) == 3


# ---------------- tingkat berpikir dan skema ketat (dokumentasi Netra) ----------------

def test_effort_and_strict_schema_are_always_sent(server):
    server["replies"] = [GOOD]
    llm.generate("s", "p", Out, effort="high")
    body = server["bodies"][0]
    fmt = body["response_format"]
    assert body["reasoning_effort"] == "high" and fmt["type"] == "json_schema" and fmt["json_schema"]["strict"] is True
    assert fmt["json_schema"]["schema"]["additionalProperties"] is False


def test_strict_schema_requires_every_field_in_nested_models():
    s = llm.strict_schema(generator.pack_model(["article", "tiktok"]))
    objects = [s, *s["$defs"].values()]
    assert all(o["additionalProperties"] is False and o["required"] == list(o["properties"]) for o in objects)
    assert "default" not in json.dumps([p for o in objects for p in o["properties"].values()])


@pytest.mark.parametrize("message,gone", [
    ("json_schema not supported", "response_format"), ("unknown field reasoning_effort", "reasoning_effort"),
])
def test_server_without_a_feature_still_works(server, message, gone):
    server["replies"] = [(400, message), GOOD]
    assert llm.generate("s", "p", Out).ok
    second = server["bodies"][1]
    assert second.get("response_format") == {"type": "json_object"} if gone == "response_format" else gone not in second


def test_truncated_answer_gets_more_room(server):
    server["replies"] = [reply('{"ok"', "length"), GOOD]
    llm.generate("s", "p", Out, max_tokens=1000)
    assert [b["max_tokens"] for b in server["bodies"]] == [1000, 2000]


def test_retry_after_is_respected(server, monkeypatch):
    real = llm.httpx.post
    def post(url, **kw):
        r = real(url, **kw)
        if r.status_code == 429:
            r.headers["Retry-After"] = "7"
        return r
    monkeypatch.setattr(llm.httpx, "post", post)
    server["replies"] = [(429, "x"), GOOD]
    llm.generate("s", "p", Out)
    assert server["sleeps"] == [7]
