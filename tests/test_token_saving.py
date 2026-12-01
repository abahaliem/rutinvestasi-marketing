"""Hemat token: percobaan ulang hanya membuat ulang bagian yang gagal, dan log memuat token cache."""
import logging
from datetime import date
from types import SimpleNamespace

import pytest
import seo_sample

from rmkt import llm
from rmkt.config import get_settings
from rmkt.content import generator
from rmkt.db import DB


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _pack(thread=None, headline="Pernah bingung total nilai aset kamu berapa?"):
    return generator.ContentPack(
        image=generator.ImageBrief(photo_query="person counting money", headline=headline,
                                   highlight="Nilai aset", alt_text="Orang menghitung uang di meja"),
        article=generator.Article(**seo_sample.article()),
        x_thread=thread or ["Hook", "Isi 1", "Isi 2", "Follow untuk edukasi harian"],
        tiktok=generator.TikTokScript(
            hook="Kamu tahu nilai aset kamu?", caption="Catat yuk",
            scenes=[generator.Scene(narration="Catat semua investasi.", on_screen_text="Catat semuanya")],
            hashtags=["investasi"]),
        threads=["Pernah bingung total nilai aset kamu berapa?", "Kamu biasanya catat di mana?"],
        instagram=generator.VideoCopy(caption="Simpan biar nggak lupa", hashtags=["investasi"]),
        facebook=generator.VideoCopy(caption="Kamu sudah tahu nilai aset totalmu?", hashtags=["investasi"]),
        youtube=generator.YouTubeCopy(title="Cara tahu nilai aset total", description="Nilai aset total.",
                                      hashtags=["investasi"]),
    )


def _as(model, pack):
    """Paket lengkap -> skema kanal aktif (seperti keluaran AI)."""
    return model(**{f: getattr(pack, f) for f in model.model_fields})


# ---------------- bagian mana yang perlu diulang ----------------

def test_failing_fields_only_channels_with_issues():
    issues = {"article": [], "x_thread": ["post #1 terlalu panjang"], "tiktok": []}
    assert generator.failing_fields(issues) == ["x_thread"]


def test_image_issues_repair_image_not_article():
    assert generator.failing_fields({"article": ["gambar: nominal disingkat: '10 juta'"]}) == ["image"]


def test_article_and_image_issues_repair_both_in_pack_order():
    issues = {"youtube": ["judul YouTube kosong"], "article": ["gambar: x", "disclaimer tidak ada di artikel"]}
    assert generator.failing_fields(issues) == ["image", "article", "youtube"]


def test_repair_model_contains_only_requested_fields():
    model = generator.repair_model(["x_thread", "youtube"])
    assert set(model.model_fields) == {"x_thread", "youtube"}
    assert "Thread X" in model.model_fields["x_thread"].description


# ---------------- generate_daily ----------------

def test_retry_regenerates_only_failing_part(tmp_path, monkeypatch):
    db = DB(tmp_path / "t.db")
    db.save_token("x", {"access_token": "a"})  # thread X hanya dibuat bila X login
    monkeypatch.setattr(generator.news, "fetch_news", lambda: [])
    calls = []

    def fake_generate(system, prompt, output, **kw):
        calls.append((output, prompt))
        if "article" in output.model_fields:              # panggilan pertama: paket lengkap kanal aktif
            return _as(output, _pack(thread=["a", "b", "x" * 300]))   # post ketiga terlalu panjang untuk X
        return output(x_thread=["Hook", "Isi 1", "Isi 2", "Follow untuk edukasi harian"])

    monkeypatch.setattr(generator.llm, "generate", fake_generate)
    ids = generator.generate_daily(db, date(2026, 12, 1))

    assert ["article" in c[0].model_fields for c in calls] == [True, False]
    assert set(calls[1][0].model_fields) == {"x_thread"}
    assert "post #3 terlalu panjang" in calls[1][1]           # alasan penolakan ikut dikirim
    assert '"x" * 300' not in calls[1][1] and "xxxxxxxxxx" in calls[1][1]  # versi lama bagian itu ikut
    rows = {db.content(i)["channel"]: db.content(i) for i in ids}
    assert rows["x_thread"]["status"] != "blocked"
    assert rows["article"]["status"] != "blocked"


def test_no_retry_when_pack_clean(tmp_path, monkeypatch):
    db = DB(tmp_path / "t.db")
    monkeypatch.setattr(generator.news, "fetch_news", lambda: [])
    calls = []
    monkeypatch.setattr(generator.llm, "generate", lambda *a, **k: calls.append(1) or _pack())
    generator.generate_daily(db, date(2026, 12, 1))
    assert len(calls) == 1


def test_still_blocked_after_last_repair(tmp_path, monkeypatch):
    db = DB(tmp_path / "t.db")
    db.save_token("x", {"access_token": "a"})  # thread X hanya dibuat bila X login
    monkeypatch.setattr(generator.news, "fetch_news", lambda: [])
    bad = ["a", "b", "x" * 300]

    def fake_generate(system, prompt, output, **kw):
        return _as(output, _pack(thread=bad)) if "article" in output.model_fields else output(x_thread=bad)

    monkeypatch.setattr(generator.llm, "generate", fake_generate)
    ids = generator.generate_daily(db, date(2026, 12, 1))
    rows = {db.content(i)["channel"]: db.content(i) for i in ids}
    assert rows["x_thread"]["status"] == "blocked"
    assert rows["article"]["status"] != "blocked"


# ---------------- log pemakaian token ----------------

def test_anthropic_log_includes_cache_tokens(monkeypatch, caplog):
    usage = SimpleNamespace(input_tokens=120, output_tokens=900,
                            cache_read_input_tokens=1800, cache_creation_input_tokens=0)
    resp = SimpleNamespace(stop_reason="end_turn", parsed_output="ok", model="claude-opus-5-5",
                           usage=usage, _request_id="req_1")

    class Stream:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get_final_message(self):
            return resp

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=lambda **kw: Stream())))
    ai = {"llm_api_key": "k", "llm_base_url": ""}
    monkeypatch.setitem(llm._anthropic_clients, ("k", ""), client)
    with caplog.at_level(logging.INFO, logger="rmkt.llm"):
        assert llm._anthropic("sys", "p", object, "claude-opus-5-5", "low", 100, ai) == "ok"
    line = caplog.records[-1].getMessage()
    assert "cache_read=1800" in line and "cache_write=0" in line


# ---------------- log token jalur openai_compatible (DeepSeek, OpenAI, dll.) ----------------

class _Out(llm.BaseModel):
    answer: str


def _openai_call(monkeypatch, caplog, usage):
    import httpx

    monkeypatch.setenv("LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("LLM_BASE_URL", "http://llm.local/v1")
    get_settings.cache_clear()
    body = {"choices": [{"message": {"content": '{"answer": "ok"}'}, "finish_reason": "stop"}]}
    if usage is not None:
        body["usage"] = usage
    monkeypatch.setattr(llm.httpx, "post", lambda url, **kw: httpx.Response(
        200, json=body, request=httpx.Request("POST", url)))
    with caplog.at_level(logging.INFO, logger="rmkt.llm"):
        assert llm.generate("sys", "p", _Out, model="m").answer == "ok"
    return [r.getMessage() for r in caplog.records if "llm openai_compatible" in r.getMessage()][-1]


def test_openai_log_deepseek_cache_fields(monkeypatch, caplog):
    line = _openai_call(monkeypatch, caplog, {"prompt_tokens": 2000, "completion_tokens": 700,
                                              "prompt_cache_hit_tokens": 1500, "prompt_cache_miss_tokens": 500})
    assert "in=500" in line and "cache_read=1500" in line and "out=700" in line


def test_openai_log_openai_cached_tokens(monkeypatch, caplog):
    line = _openai_call(monkeypatch, caplog, {"prompt_tokens": 1200, "completion_tokens": 300,
                                              "prompt_tokens_details": {"cached_tokens": 1024}})
    assert "in=176" in line and "cache_read=1024" in line and "out=300" in line


def test_openai_log_without_usage_does_not_crash(monkeypatch, caplog):
    line = _openai_call(monkeypatch, caplog, None)
    assert "in=? cache_read=? out=?" in line
