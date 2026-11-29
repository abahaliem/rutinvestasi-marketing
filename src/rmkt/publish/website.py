"""Terbitkan artikel ke rutinvestasi.com.

rutinvestasi.com berjalan di repo web (Laravel). Endpoint penerima artikel belum
ada; sampai dibuat, artikel disimpan sebagai file Markdown di OUTPUT_DIR/articles
untuk diunggah manual. Kontrak yang diharapkan dari endpoint:

    POST {WEBSITE_PUBLISH_URL}
    Authorization: Bearer {WEBSITE_PUBLISH_TOKEN}
    {"title","slug","meta_description","keywords":[...],"markdown","status":"published"}
    -> 201 {"id": ..., "url": "https://rutinvestasi.com/blog/<slug>"}
"""
from __future__ import annotations

from pathlib import Path

import httpx

from ..config import get_settings


def publish_article(article: dict, day: str) -> str:
    s = get_settings()
    if not s.website_publish_url:
        out = s.output_dir / "articles"
        out.mkdir(parents=True, exist_ok=True)
        path = out / f"{day}-{article['slug']}.md"
        front = (
            "---\n"
            f"title: \"{article['title']}\"\n"
            f"slug: {article['slug']}\n"
            f"description: \"{article['meta_description']}\"\n"
            f"keywords: [{', '.join(article['keywords'])}]\n"
            f"date: {day}\n"
            "---\n\n"
        )
        Path(path).write_text(front + article["markdown"], encoding="utf-8")
        return f"file:{path}"

    r = httpx.post(
        s.website_publish_url,
        json={**article, "status": "published"},
        headers={"Authorization": f"Bearer {s.website_publish_token}", "Accept": "application/json"},
        timeout=60,
    )
    r.raise_for_status()
    data = r.json()
    return data.get("url") or str(data.get("id"))
