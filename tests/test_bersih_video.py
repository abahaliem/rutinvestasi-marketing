"""Video lama dihapus otomatis supaya disk server tidak penuh."""
from datetime import date

from rmkt import pipeline
from rmkt.config import get_settings


def test_only_daily_videos_older_than_limit_are_deleted(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "output_dir", tmp_path)
    monkeypatch.setattr(pipeline, "today", lambda: date(2027, 1, 20))
    assert get_settings().video_keep_days == 14
    assert pipeline.clean_videos() == 0  # folder belum ada
    videos = tmp_path / "videos"
    old = ["2027-01-05.mp4", "2027-01-05-siang.mp4", "2026-12-01.mp4"]
    keep = ["2027-01-06.mp4", "2027-01-06-siang.mp4", "2027-01-20.mp4", "contoh.mp4", "2026-13-99.mp4", "2026-12-01.txt"]
    (tmp_path / "images").mkdir()
    videos.mkdir()
    (tmp_path / "images" / "2026-12-01.jpg").write_bytes(b"x")
    for n in old + keep:
        (videos / n).write_bytes(b"x")
    assert pipeline.clean_videos() == 3
    assert {p.name for p in videos.iterdir()} == set(keep)
    assert (tmp_path / "images" / "2026-12-01.jpg").exists()
