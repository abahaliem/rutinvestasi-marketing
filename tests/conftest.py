import pytest


@pytest.fixture(autouse=True)
def _no_live_trends(monkeypatch):
    """Tes tidak boleh mengambil Google Trends sungguhan; tes tren menimpa ini sendiri."""
    try:
        from rmkt.content import editor, seo_plan, trends
    except ImportError:
        return
    monkeypatch.setattr(trends, "fetch_trends", lambda: [])
    # Rencana SEO memakai satu panggilan AI sendiri; tes yang memeriksanya memasang ulang fungsi aslinya.
    monkeypatch.setattr(seo_plan, "make_plan", lambda *a, **k: None)
    monkeypatch.setattr(editor, "review", lambda texts, *a, **k: texts)
