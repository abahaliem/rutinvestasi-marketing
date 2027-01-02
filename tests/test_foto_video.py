"""Foto latar disimpan di server: Pixabay membatasi unduhan beruntun (HTTP 429)."""
import io

import httpx
import pytest
from PIL import Image

from rmkt.config import get_settings
from rmkt.video import photos


@pytest.fixture(autouse=True)
def _setup(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)
    monkeypatch.setattr(get_settings(), "pixabay_api_key", "kunci")
    monkeypatch.setattr(photos, "PHOTOS", {"uang": (1, 2)})
    monkeypatch.setattr(photos.time, "sleep", lambda s: None)


def _server(monkeypatch, limited=()):
    asked = []
    buf = io.BytesIO()
    Image.new("RGB", (60, 40), "gray").save(buf, "JPEG")

    def get(url, params=None, **kw):
        req = httpx.Request("GET", url)
        if params:
            return httpx.Response(200, json={"hits": [{"largeImageURL": f"https://cdn/{params['id']}"}]}, request=req)
        asked.append(int(url.rsplit("/", 1)[1]))
        return httpx.Response(429 if asked[-1] in limited else 200, content=buf.getvalue(), request=req)

    monkeypatch.setattr(photos.httpx, "get", get)
    return asked


def test_photo_is_downloaded_once(monkeypatch):
    asked = _server(monkeypatch)
    assert photos.sync() == [] and sorted(asked) == [1, 2]
    assert photos.sync() == [] and photos.fetch("uang", set()).size == (60, 40)
    assert len(asked) == 2


def test_saved_photo_replaces_one_that_cannot_be_downloaded(monkeypatch):
    _server(monkeypatch, limited={2})
    assert photos.sync() == [2]
    used = set()
    assert photos.fetch("uang", used) is not None and used == {1}
    assert photos.fetch("uang", used) is None  # foto yang sama tidak dipakai dua kali


def test_unknown_theme_uses_brand_gradient():
    assert photos.fetch("lain", set()) is None
