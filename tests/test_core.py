import json
from datetime import date

import httpx
import pytest
import seo_sample

from rmkt import guardrails, llm
from rmkt.config import get_settings
from rmkt.content import generator, topics
from rmkt.db import DB


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


# ---------------- guardrails ----------------

def test_format_rupiah():
    assert guardrails.format_rupiah(1234567) == "Rp. 1.234.567"
    assert guardrails.format_rupiah(0) == "Rp. 0"
    assert guardrails.format_rupiah(-5000) == "-Rp. 5.000"


@pytest.mark.parametrize("text", [
    "modal cuma 10 juta", "Rp 5rb per hari", "Rp1.000.000", "naik 2 jt", "aset 1,5 M",
    "cek net worth kamu", "saham ini pasti untung", "Beli BBCA sekarang", "auto cuan bro",
])
def test_check_text_flags(text):
    assert guardrails.check_text(text), text


@pytest.mark.parametrize("text", [
    "Mulai dari Rp. 100.000 per bulan sudah cukup.",
    "Hitung nilai aset kamu setiap bulan.",
    "IHSG ditutup menguat 0,5% hari ini menurut CNBC Indonesia.",
    "Diversifikasi membantu mengurangi risiko, bukan menghilangkannya.",
])
def test_check_text_clean(text):
    assert guardrails.check_text(text) == []


def test_x_length_counts_urls_as_23():
    assert guardrails.x_length("a https://rutinvestasi.com/blog/very/long/path") == 2 + 23
    assert guardrails.check_x_posts(["x" * 281])


# ---------------- topics & db ----------------

def test_pick_topic_skips_used():
    d = date(2026, 12, 1)
    p1, t1 = topics.pick_topic(d, set())
    p2, t2 = topics.pick_topic(d, {t1})
    assert t1 != t2


def test_db_content_and_leads(tmp_path):
    db = DB(tmp_path / "t.db")
    cid = db.upsert_content("2026-12-01", "x_thread", "topik", {"posts": ["a"]}, "approved", [])
    assert db.content_for_day("2026-12-01", "approved")[0]["id"] == cid
    db.update_content(cid, status="published", external_id="123")
    assert db.content(cid)["status"] == "published"

    lid = db.add_lead("x", "999", "mention", "u", "budi", "halo")
    assert lid and db.add_lead("x", "999", "mention", "u", "budi", "halo") is None
    db.update_lead(lid, status="replied")
    assert "budi" in db.replied_authors_since("x", "2000-01-01")
    assert db.incr_daily("x_reply", "d") == 1 and db.daily_count("x_reply", "d") == 1


# ---------------- generator checks ----------------

def _pack(markdown_extra="", thread=None, headline="Pernah bingung total nilai aset kamu berapa?"):
    return generator.ContentPack(
        image=generator.ImageBrief(photo_query="person counting money", headline=headline,
                                   highlight="Nilai aset", alt_text="Orang menghitung uang di meja"),
        article=generator.Article(**seo_sample.article(markdown=seo_sample.markdown(
            opening=f"Soal {seo_sample.KEYWORD}, mulai dari Rp. 100.000 juga bisa." + markdown_extra))),
        x_thread=thread or ["Hook", "Isi 1", "Isi 2", "Follow untuk edukasi harian"],
        tiktok=generator.TikTokScript(
            hook="Kamu tahu nilai aset kamu?", caption="Yuk catat",
            scenes=[generator.Scene(narration="Catat semua investasi.", on_screen_text="Catat semuanya")],
            hashtags=["investasi"],
        ),
        threads=["Pernah bingung total nilai aset kamu berapa?", "Coba catat semua di satu tempat. Kamu biasanya catat di mana?"],
        instagram=generator.VideoCopy(caption="Simpan biar nggak lupa", hashtags=["investasi", "keuangan"]),
        facebook=generator.VideoCopy(caption="Kamu sudah tahu nilai aset totalmu?", hashtags=["investasi"]),
        youtube=generator.YouTubeCopy(title="Cara tahu nilai aset total", description="Nilai aset total.",
                                      hashtags=["investasi"]),
    )


def test_check_pack_clean():
    assert not any(generator.check_pack(_pack()).values())


def test_pack_payloads_per_platform_text():
    p = generator.pack_payloads(_pack())
    assert set(p) == set(generator.CHANNELS)
    assert p["threads"]["posts"] != p["x_thread"]["posts"]
    assert p["instagram"]["caption"] != p["facebook"]["caption"]
    assert p["youtube"] == {"title": "Cara tahu nilai aset total #Shorts", "caption": "Nilai aset total.",
                            "hashtags": ["investasi"]}


def test_check_pack_only_selected_channels():
    pack = _pack()
    pack.youtube.title = "Modal 10 juta"
    assert "youtube" in generator.check_pack(pack)
    assert "youtube" not in generator.check_pack(pack, generator.BASE_CHANNELS)


def test_check_pack_flags_article_and_thread():
    issues = generator.check_pack(_pack(" Modal 10 juta.", thread=["a", "b", "x" * 300]))
    assert issues["article"] and issues["x_thread"]


# ---------------- llm openai-compatible ----------------

class Out(generator.BaseModel):
    answer: str


def test_openai_compatible_retries_until_valid(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("LLM_BASE_URL", "http://llm.local/v1")
    get_settings.cache_clear()
    replies = iter(["bukan json", '```json\n{"answer": "ok"}\n```'])
    calls = []

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append(json)
        body = {"choices": [{"message": {"content": next(replies)}, "finish_reason": "stop"}]}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    out = llm.generate("sys", "prompt", Out, model="any-model")
    assert out.answer == "ok"
    assert len(calls) == 2 and calls[1]["messages"][-1]["role"] == "user"


def test_openai_compatible_accepts_trailing_sse_done(monkeypatch):
    """Proxy LLM produksi mengirim JSON utuh lalu 'data: [DONE]' (text/event-stream)."""
    monkeypatch.setenv("LLM_PROVIDER", "openai_compatible")
    monkeypatch.setenv("LLM_BASE_URL", "http://llm.local/v1")
    get_settings.cache_clear()
    body = '{"choices":[{"message":{"content":"{\\"answer\\": \\"ok\\"}"},"finish_reason":"stop"}]}data: [DONE]\n\n'

    monkeypatch.setattr(llm.httpx, "post", lambda url, **kw: httpx.Response(
        200, text=body, headers={"content-type": "text/event-stream"}, request=httpx.Request("POST", url)))
    assert llm.generate("sys", "prompt", Out, model="any-model").answer == "ok"


# ---------------- brand ----------------

def test_brand_falls_back_to_official_defaults_offline(monkeypatch):
    from rmkt import brand

    def boom(*a, **k):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(brand.httpx, "get", boom)
    brand.get_brand.cache_clear()
    b = brand.get_brand()
    assert (b.primary, b.accent) == ("#6D3BD6", "#F4B63F")
    assert b.logo_png is None and b.font("bold") == brand.FALLBACK_FONT
    assert brand.hex_rgb("#6D3BD6") == (0x6D, 0x3B, 0xD6)
    brand.get_brand.cache_clear()


def test_image_text_checked_and_attached_to_article():
    issues = generator.check_pack(_pack(headline="Modal 10 juta pasti untung"))
    assert any(i.startswith("gambar: ") for i in issues["article"])


def test_render_image_without_photo_key(tmp_path, monkeypatch):
    from PIL import Image

    from rmkt.config import get_settings
    from rmkt.content import image
    from rmkt.db import DB

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("PIXABAY_API_KEY", "")
    get_settings.cache_clear()
    monkeypatch.setattr(image, "get_brand", lambda: type("B", (), {
        "primary": "#6D3BD6", "accent": "#F4B63F", "primary_deep": "#2A1270", "logo_png": None,
        "font": lambda self, w: "tidak-ada.ttf"})())
    db = DB(get_settings().db_path)
    brief = _pack().image.model_dump()
    image.save_brief(db, "2026-11-29", brief)
    path = image.ensure_image(db, "2026-11-29")
    get_settings.cache_clear()
    assert Image.open(path).size == (1200, 675)
    meta = image.load_brief(db, "2026-11-29")
    assert meta["credit"] == "" and meta["public_name"].startswith("2026-11-29-")


def test_fetch_photo_pixabay(tmp_path, monkeypatch):
    import io

    from PIL import Image

    from rmkt.config import get_settings
    from rmkt.content import image

    monkeypatch.setenv("PIXABAY_API_KEY", "kunci")
    get_settings.cache_clear()
    buf = io.BytesIO()
    Image.new("RGB", (1280, 720), "white").save(buf, "JPEG")
    calls = []

    class Resp:
        def __init__(self, data=None, content=b""):
            self._data, self.content = data, content

        def raise_for_status(self):
            pass

        def json(self):
            return self._data

    def fake_get(url, params=None, **kw):
        calls.append((url, params))
        if url == image.PIXABAY_SEARCH:
            return Resp({"hits": [{"largeImageURL": "https://cdn.example/foto_1280.jpg", "user": "budi"}]})
        return Resp(content=buf.getvalue())

    monkeypatch.setattr(image.httpx, "get", fake_get)
    img, credit = image.fetch_photo("  " + "a" * 150)
    get_settings.cache_clear()
    assert img.size == (1280, 720) and credit == "Foto: budi / Pixabay"
    params = calls[0][1]
    assert params["key"] == "kunci" and len(params["q"]) == 100 and params["orientation"] == "horizontal"
    assert params["safesearch"] == "true"
    assert calls[1][0] == "https://cdn.example/foto_1280.jpg"  # diunduh, bukan di-hotlink


def test_telegram_failure_does_not_crash_or_leak_token(monkeypatch, caplog):
    import httpx

    from rmkt.config import get_settings
    from rmkt.notify import telegram

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:RAHASIA")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "salah")
    get_settings.cache_clear()
    req = httpx.Request("POST", "https://api.telegram.org/bot123:RAHASIA/sendMessage")
    monkeypatch.setattr(telegram.httpx, "post", lambda *a, **k: httpx.Response(
        400, json={"ok": False, "description": "Bad Request: chat not found"}, request=req))
    with caplog.at_level("WARNING"):
        telegram.send("halo")  # tidak melempar error
    get_settings.cache_clear()
    assert "chat not found" in caplog.text and "RAHASIA" not in caplog.text

    def boom(*a, **k):
        raise httpx.ConnectError("gagal ke https://api.telegram.org/bot123:RAHASIA/x")

    monkeypatch.setattr(telegram.httpx, "post", boom)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:RAHASIA")
    get_settings.cache_clear()
    try:
        telegram._api("getUpdates")
    except telegram.TelegramError as e:
        assert "RAHASIA" not in str(e) and e.__cause__ is None
    get_settings.cache_clear()


# ---------------- tahap awal: tanpa klaim pengguna/curhat ke kami ----------------

@pytest.mark.parametrize("text", [
    "Banyak yang cerita ke kami soal satu hal.",
    "Beberapa pembaca curhat ke kami minggu lalu.",
    "Banyak pengguna kami bilang begitu.",
    "Ribuan pengguna Rutinvestasi sudah mencoba.",
    "Kami sering dapat pertanyaan dari pembaca soal ini.",
])
def test_fabricated_audience_claims_flagged(text):
    assert any("klaim" in i for i in guardrails.check_content(text)), text


@pytest.mark.parametrize("text", [
    "Banyak orang merasa uangnya belum cukup untuk mulai.",
    "Pernah nggak sih kamu ragu mulai investasi?",
    "Ceritakan ke teman yang lagi bingung mulai investasi.",
])
def test_general_worries_not_flagged(text):
    assert guardrails.check_content(text) == []


def test_replies_may_invite_people_to_talk_to_us():
    """Balasan ke orang sungguhan boleh mengajak cerita/bertanya; cek klaim hanya untuk konten harian."""
    assert guardrails.check_text("Boleh cerita ke kami ya, nanti kami bantu jelaskan.") == []


def test_content_checks_use_claim_rule():
    issues = generator.check_channel("threads", {"posts": ["Banyak yang cerita ke kami soal ini.", "b", "c"]})
    assert any("klaim" in i for i in issues)


def test_system_prompt_has_no_story_example_and_forbids_claims():
    s = generator.SYSTEM
    assert '("Pernah nggak sih kamu...", "Banyak yang cerita ke kami...")' not in s
    assert "Rutinvestasi baru mulai" in s


def test_calendar_lasts_months_and_is_clean():
    all_t = [t for _, t in topics.all_topics()]
    assert len(all_t) >= 60  # dipakai dua hari sekali: sekitar empat bulan dari kalender penuh
    assert len({t.lower() for t in all_t}) == len(all_t)
    assert {t: i for t in all_t if (i := guardrails.check_content(t))} == {}
    assert min(len(ts) for ts in topics.PILLARS.values()) >= 15  # pilar tetap bisa bergilir
