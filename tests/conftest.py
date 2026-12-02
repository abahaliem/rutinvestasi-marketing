import pytest


@pytest.fixture(autouse=True)
def _no_live_trends(monkeypatch):
    """Tes tidak boleh mengambil Google Trends sungguhan; tes tren menimpa ini sendiri."""
    try:
        from rmkt.content import trends
    except ImportError:
        return
    monkeypatch.setattr(trends, "fetch_trends", lambda: [])
