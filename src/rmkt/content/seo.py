"""Aturan SEO artikel blog rutinvestasi.com.

Dicek otomatis bersama guardrails; artikel yang melanggar diulang AI atau diblokir. Batas slug
sama dengan validasi endpoint web (repo rutinvestasi-apps), supaya artikel tidak ditolak 422.
Link internal hanya ke halaman yang benar-benar ada (sitemap) atau artikel yang sudah terbit.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from urllib.parse import urlsplit

# Halaman situs yang boleh ditautkan dari artikel (sesuai sitemap.xml).
INTERNAL_PAGES = {
    "/": "Beranda Rutinvestasi: catat semua investasi di satu tempat",
    "/kalkulator": "Kumpulan kalkulator investasi",
    "/kalkulator/average-down": "Kalkulator average down saham",
    "/kalkulator/fire": "Kalkulator FIRE (pensiun dini)",
    "/blog": "Daftar artikel edukasi",
    "/register": "Daftar akun Rutinvestasi",
}

TITLE_MAX = 65
META_MIN, META_MAX = 120, 160
WORDS_MIN, WORDS_MAX = 800, 1500   # prompt meminta 900-1300; ada kelonggaran
SLUG_MAX = 120
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
FAQ_MIN = 3

_LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)[^)]*\)")
_H2 = re.compile(r"^##\s+(.+)$", re.MULTILINE)
_FAQ_H2 = re.compile(r"faq|pertanyaan", re.IGNORECASE)


def word_count(markdown: str) -> int:
    text = _LINK.sub(r"\1", markdown)
    return sum(1 for tok in text.split() if re.search(r"\w", tok))


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def _first_paragraph(markdown: str) -> str:
    for block in re.split(r"\n\s*\n", markdown.strip()):
        if block.strip() and not block.lstrip().startswith("#"):
            return block
    return ""


def _faq_questions(markdown: str) -> int:
    """Jumlah pertanyaan H3 (diakhiri '?') di bawah H2 FAQ, sampai H2 berikutnya."""
    in_faq, count = False, 0
    for line in markdown.splitlines():
        s = line.strip()
        if s.startswith("## "):
            in_faq = bool(_FAQ_H2.search(s))
        elif in_faq and s.startswith("### ") and s.endswith("?"):
            count += 1
    return count


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")


def _internal_paths(markdown: str, site_url: str) -> list[str]:
    site = _host(site_url)
    paths = []
    for _, target in _LINK.findall(markdown):
        if target.startswith("/"):
            path = urlsplit(target).path
        elif _host(target) == site:
            path = urlsplit(target).path
        else:
            continue
        paths.append(path.rstrip("/") or "/")
    return paths


def check_article(article: dict, site_url: str, *, used_keywords: Iterable[str] = (),
                  blog_slugs: Iterable[str] = ()) -> list[str]:
    """Masalah SEO artikel. Artikel lama tanpa `focus_keyword` dilewati."""
    if "focus_keyword" not in article:
        return []
    issues: list[str] = []
    title, md, meta = article["title"], article["markdown"], article["meta_description"]
    slug = article["slug"]

    if len(slug) > SLUG_MAX or not SLUG_RE.match(slug):
        issues.append(f"slug tidak valid: '{slug[:40]}' (huruf kecil, angka, strip; maks {SLUG_MAX})")
    if len(title) > TITLE_MAX:
        issues.append(f"judul terlalu panjang ({len(title)} > {TITLE_MAX} karakter)")
    if not META_MIN <= len(meta) <= META_MAX:
        issues.append(f"meta description {len(meta)} karakter (harus {META_MIN}-{META_MAX})")
    words = word_count(md)
    if not WORDS_MIN <= words <= WORDS_MAX:
        issues.append(f"artikel {words} kata (harus {WORDS_MIN}-{WORDS_MAX})")

    kw = _norm(article["focus_keyword"])
    if not kw:
        issues.append("kata kunci utama (focus_keyword) kosong")
    else:
        if kw in {_norm(k) for k in used_keywords}:
            issues.append(f"kata kunci utama '{kw}' sudah dipakai artikel lain; pilih yang berbeda")
        if kw not in _norm(title):
            issues.append(f"kata kunci utama '{kw}' tidak ada di judul")
        if kw not in _norm(_first_paragraph(md)):
            issues.append(f"kata kunci utama '{kw}' tidak ada di paragraf pertama")
        if not any(kw in _norm(h) for h in _H2.findall(md)):
            issues.append(f"kata kunci utama '{kw}' tidak ada di subjudul H2 mana pun")

    if _faq_questions(md) < FAQ_MIN:
        issues.append(f"bagian FAQ (H2 'Pertanyaan yang sering muncul' + minimal {FAQ_MIN} pertanyaan H3) tidak ada")

    allowed = set(INTERNAL_PAGES) | {f"/blog/{s}" for s in blog_slugs}
    paths = _internal_paths(md, site_url)
    if not paths:
        issues.append("tidak ada link internal ke halaman rutinvestasi.com")
    for p in paths:
        if p not in allowed:
            issues.append(f"link internal ke halaman yang tidak ada: {p}")
    return issues


def prompt_context(site_url: str, *, used_keywords: Iterable[str] = (), blog_slugs: Iterable[str] = ()) -> str:
    """Daftar link internal yang boleh dipakai dan kata kunci yang sudah terpakai, untuk prompt AI."""
    base = site_url.rstrip("/")
    lines = ["Halaman rutinvestasi.com yang boleh ditautkan dari artikel (pakai URL persis):"]
    lines += [f"- {base}{p}: {desc}" for p, desc in INTERNAL_PAGES.items()]
    slugs = sorted(blog_slugs)
    if slugs:
        lines.append("Artikel yang sudah terbit (boleh ditautkan bila relevan):")
        lines += [f"- {base}/blog/{s}" for s in slugs]
    used = sorted({_norm(k) for k in used_keywords if k.strip()})
    if used:
        lines.append("Kata kunci utama yang sudah dipakai artikel lain (jangan dipakai lagi): " + ", ".join(used))
    return "\n".join(lines)
