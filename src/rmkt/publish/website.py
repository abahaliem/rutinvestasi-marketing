"""Terbitkan artikel ke rutinvestasi.com.

rutinvestasi.com berjalan di repo web (Laravel). Endpoint penerima artikel belum
ada; sampai dibuat, artikel disimpan sebagai file Markdown di OUTPUT_DIR/articles
(beserta gambar sampulnya) untuk diunggah manual. Kontrak yang diharapkan dari endpoint:

    POST {WEBSITE_PUBLISH_URL}
    Authorization: Bearer {WEBSITE_PUBLISH_TOKEN}
    {"title","slug","meta_description","keywords":[...],"markdown","status":"published",
     "cover_image": "data:image/jpeg;base64,...", "cover_alt": "..."}   # cover opsional
    -> 201 {"id": ..., "url": "https://rutinvestasi.com/blog/<slug>"}
"""
from __future__ import annotations

import base64
import shutil
from pathlib import Path

import httpx

from ..config import get_settings


def publish_article(article: dict, day: str, image: dict | None = None) -> str:
    """`image` = {"path", "alt"} gambar sampul harian (opsional)."""
    s = get_settings()
    if not s.website_publish_url:
        out = s.output_dir / "articles"
        out.mkdir(parents=True, exist_ok=True)
        path = out / f"{day}-{article['slug']}.md"
        cover = ""
        if image:
            cover_file = out / f"{day}-{article['slug']}.jpg"
            shutil.copyfile(image["path"], cover_file)
            cover = f"image: {cover_file.name}\nimage_alt: \"{image.get('alt', '')}\"\n"
        front = (
            "---\n"
            f"title: \"{article['title']}\"\n"
            f"slug: {article['slug']}\n"
            f"description: \"{article['meta_description']}\"\n"
            f"keywords: [{', '.join(article['keywords'])}]\n"
            f"date: {day}\n"
            + cover
            + "---\n\n"
        )
        Path(path).write_text(front + article["markdown"], encoding="utf-8")
        return f"file:{path}"

    r = httpx.post(
        s.website_publish_url,
        json={**article, "status": "published", **_cover(image)},
        headers={"Authorization": f"Bearer {s.website_publish_token}", "Accept": "application/json"},
        timeout=60,
    )
    r.raise_for_status()
    data = r.json()
    return data.get("url") or str(data.get("id"))


def _cover(image: dict | None) -> dict:
    if not image:
        return {}
    data = base64.b64encode(Path(image["path"]).read_bytes()).decode()
    return {"cover_image": f"data:image/jpeg;base64,{data}", "cover_alt": image.get("alt", "")}
