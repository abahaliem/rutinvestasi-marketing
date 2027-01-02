"""Instagram memakai gambar tegak 4:5: gambar melebar terpotong judulnya di grid profil (3:4)."""
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from rmkt import pipeline
from rmkt.config import get_settings
from rmkt.content import image
from rmkt.db import DB

DAY = "2027-01-02"
BRIEF = {"headline": "Menunda mulai bikin hasil akhir beda jauh", "highlight": "Mulai lebih awal",
         "photo_query": "", "alt_text": "Jam dan tumpukan koin"}


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("DASHBOARD_PUBLIC_URL", "https://mkt.contoh.com")
    monkeypatch.setenv("PIXABAY_API_KEY", "")
    get_settings.cache_clear()
    monkeypatch.setattr(image, "get_brand", lambda: type("B", (), {
        "primary": "#6D3BD6", "accent": "#F4B63F", "primary_deep": "#2A1270", "logo_png": None,
        "font": lambda self, w: "tidak-ada.ttf"})())
    d = DB(get_settings().db_path)
    image.save_brief(d, DAY, BRIEF)
    yield d
    get_settings.cache_clear()


def _publish_instagram(db, monkeypatch) -> str:
    sent = []
    monkeypatch.setattr(pipeline, "InstagramClient", lambda db: type("C", (), {
        "publish_photo": lambda self, url, caption, alt="": sent.append(url) or "m1"})())
    cid = db.upsert_content(DAY, "instagram", "topik", {"caption": "Halo", "hashtags": [], "format": "image"},
                            "approved", [])
    pipeline.publish_one(db, db.content(cid))
    return sent[0]


def test_instagram_gets_portrait_image_others_stay_landscape(db, monkeypatch):
    url = _publish_instagram(db, monkeypatch)
    assert url == image.public_url(db, DAY, portrait=True) != image.public_url(db, DAY)
    assert Image.open(image.image_path(DAY, portrait=True)).size == (1080, 1350)
    assert Image.open(image.image_path(DAY)).size == (1200, 675)


def test_portrait_url_is_public_and_serves_portrait_file(db, monkeypatch):
    from rmkt.web.api import create_app
    url = _publish_instagram(db, monkeypatch)
    client = TestClient(create_app(db))
    path = url.removeprefix("https://mkt.contoh.com")
    assert client.get(path).content == image.image_path(DAY, portrait=True).read_bytes()
    assert client.get("/media/ig-tebakan.jpg").status_code == 404


def test_failed_portrait_falls_back_to_landscape(db, monkeypatch):
    image.ensure_image(db, DAY)
    monkeypatch.setattr(image, "render_image", lambda *a, **k: (_ for _ in ()).throw(OSError("disk")))
    assert _publish_instagram(db, monkeypatch) == image.public_url(db, DAY)


@pytest.mark.parametrize("headline", ["Dana darurat", "Mempertanggungjawabkan pengeluaran", "Kenapa gaji naik tiap tahun tapi tabungan tetap segitu saja "
                                      "padahal rasanya sudah hemat banget setiap bulannya"])
def test_headline_stays_inside_profile_grid_crop(db, tmp_path, headline):
    """Grid profil memotong sisi kiri/kanan gambar 4:5 menjadi 3:4; teks harus tetap di dalamnya."""
    drawn = []
    real = image.ImageDraw.ImageDraw.text

    def spy(self, xy, text, font=None, **kw):
        drawn.append((xy[0], xy[0] + self.textlength(text, font=font), xy[1]))
        return real(self, xy, text, font=font, **kw)

    image.ImageDraw.ImageDraw.text, old = spy, real
    try:
        image.render_image({**BRIEF, "headline": headline}, tmp_path / "a.jpg", portrait=True)
    finally:
        image.ImageDraw.ImageDraw.text = old
    margin = (1080 - 1350 * 3 / 4) / 2
    assert drawn and all(x0 >= margin and x1 <= 1080 - margin and y < 1350 for x0, x1, y in drawn)


@pytest.mark.parametrize("portrait", [False, True])
def test_photo_credit_is_recorded_but_not_printed(monkeypatch, tmp_path, portrait):
    photo = Image.new("RGB", (1300, 900), "gray")
    out = []
    for credit in ("Foto: A / Pixabay", "Foto: nama yang jauh lebih panjang / Pixabay"):
        monkeypatch.setattr(image, "fetch_photo", lambda q, c=credit: (photo, c))
        path = tmp_path / "g.jpg"
        meta = image.render_image({"photo_query": "x", "headline": "Judul", "highlight": ""}, path, portrait=portrait)
        assert meta["credit"] == credit  # tetap terlihat di dashboard
        out.append(path.read_bytes())
    assert out[0] == out[1]
