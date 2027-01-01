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

# Sumber resmi untuk topik keuangan (YMYL). Hanya URL persis ini yang boleh ditautkan, supaya AI
# tidak mengarang alamat halaman dalam yang ternyata 404.
OFFICIAL_SOURCES = {
    "https://www.ojk.go.id": "OJK: cek izin dan legalitas produk keuangan",
    "https://www.lps.go.id": "LPS: penjaminan simpanan bank (termasuk deposito) sampai batas tertentu",
    "https://www.idx.co.id": "Bursa Efek Indonesia: saham, lot, dan data emiten",
    "https://www.ksei.co.id": "KSEI: penyimpanan efek dan AKSes",
    "https://www.djppr.kemenkeu.go.id": "DJPPR Kemenkeu: Surat Berharga Negara (SBN) yang dijamin negara",
    "https://www.bi.go.id": "Bank Indonesia: suku bunga acuan dan inflasi",
}

TITLE_MAX = 65
META_MIN, META_MAX = 120, 160
WORDS_MIN, WORDS_MAX = 850, 1200   # prompt meminta 900-1100; ada kelonggaran
PARAGRAPH_MAX = 60                  # kata per paragraf, supaya enak dibaca di HP
INFORMAL_MAX = 5                    # "nggak" boleh, tapi dibatasi supaya tetap kredibel
SLUG_MAX = 120
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
FAQ_MIN = 3

_LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)[^)]*\)")
_H2 = re.compile(r"^##\s+(.+)$", re.MULTILINE)
_FAQ_H2 = re.compile(r"faq|pertanyaan", re.IGNORECASE)
_INFORMAL = re.compile(r"\b(?:nggak|ngga|enggak|gak)\b", re.IGNORECASE)
_GENERIC_ANCHORS = {"di sini", "disini", "sini", "klik", "klik di sini", "klik disini", "link ini",
                    "tautan ini", "ini", "link", "tautan", "selengkapnya", "baca selengkapnya"}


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


def _paragraphs(markdown: str) -> list[str]:
    """Blok teks biasa: tanpa judul, daftar, tabel, dan kutipan."""
    out = []
    for block in re.split(r"\n\s*\n", markdown.strip()):
        b = block.strip()
        if b and not re.match(r"(#|[-*+] |\d+[.)] |\||>)", b):
            out.append(b)
    return out


def _official(url: str) -> bool:
    u = url.rstrip("/").lower().replace("://www.", "://")
    return any(u == s.replace("://www.", "://") for s in OFFICIAL_SOURCES)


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


# ---------------- kedalaman isi ----------------
# Awalan masalah kedalaman: memicu tulis ulang, tidak menahan artikel.
DEPTH_ISSUE = "isi: "
KEYWORD_PER_100_WORDS = 1.5


def depth_issues(md: str, keyword: str) -> list[str]:
    issues = []
    if not re.search(r"^\|.*\|\s*\n\|[\s:|-]+\|", md, re.MULTILINE) \
            and len(re.findall(r"^\s*(?:[-*+]|\d+[.)]) ", md, re.MULTILINE)) < 3:
        issues.append(DEPTH_ISSUE + "belum ada tabel atau daftar langkah")
    if not re.search(r"Rp\. \d", md):
        issues.append(DEPTH_ISSUE + "belum ada contoh angka dalam Rupiah")
    sections = sum(1 for h in _H2.findall(md) if not _FAQ_H2.search(h))
    if sections < 4:
        issues.append(DEPTH_ISSUE + f"hanya {sections} bagian H2 di luar FAQ (minimal 4)")
    hits = _norm(md).count(keyword) if keyword else 0
    if hits > max(8, word_count(md) * KEYWORD_PER_100_WORDS / 100):
        issues.append(DEPTH_ISSUE + f"kata kunci utama terlalu sering diulang ({hits} kali); pakai variasi")
    return issues


# Hitungan yang ditulis lengkap di satu baris, mis. "Rp. 500.000 x 12 = Rp. 6.000.000".
_TERM = r"(?:Rp\. )?\d[\d.]*(?:,\d+)?%?(?: (?:bulan|tahun|hari|minggu|kali|gram|unit|lembar|orang))?"
_OP = r" [x×*/:+−–-] "
_EQUATION = re.compile(rf"({_TERM}(?:{_OP}{_TERM})+) = ({_TERM})(?![\d.,]*\d)")


def _number(term: str) -> float:
    digits = re.sub(r"[^\d.,]", "", term.removeprefix("Rp.")).strip(".")
    if re.fullmatch(r"\d+\.\d{1,2}", digits):  # "5.5" (desimal gaya Inggris), bukan pemisah ribuan
        digits = digits.replace(".", ",")
    value = float(digits.replace(".", "").replace(",", "."))
    return value / 100 if "%" in term else value


def math_issues(md: str) -> list[str]:
    """Hitungan Rupiah yang hasilnya salah. Rumus yang tidak bisa dibaca pasti dilewati, bukan ditebak."""
    issues = []
    text = re.sub(r"(?<=\d) persen\b", "%", md.replace("**", ""))  # "20 persen" sama dengan "20%"
    for line in text.splitlines():
        for m in _EQUATION.finditer(line):
            # Potongan dari rumus yang lebih panjang (ada operator di kiri/kanan) tidak dinilai.
            if re.search(rf"\S{_OP}$", line[:m.start()]) or re.match(_OP, line[m.end():]):
                continue
            parts = re.split(f"({_OP})", m[1])
            terms, ops = parts[::2], [o.strip() for o in parts[1::2]]
            if any(o in "+-−–" and "%" in t for o, t in zip(ops, terms[1:])):
                continue  # "Rp. X + 5%" punya lebih dari satu arti
            total, current, sign = 0.0, _number(terms[0]), 1
            try:
                for op, term in zip(ops, terms[1:]):
                    n = _number(term)
                    if op in "x×*":
                        current *= n
                    elif op in "/:":
                        current /= n
                    else:
                        total, current, sign = total + sign * current, n, 1 if op == "+" else -1
            except ZeroDivisionError:
                continue
            total += sign * current
            stated = _number(m[2])
            close = lambda a, b: abs(a - b) <= max(1 if b > 100 else 0.01, abs(b) * 0.01)  # noqa: E731
            if not close(total, stated) and not ("%" in m[2] and close(total, stated * 100)):
                issues.append(f"hitungan salah: '{m[0]}'")
    return issues


# Kata umum yang tidak membedakan maksud pencarian.
_COMMON = frozenset("apa itu cara untuk yang dan di ke dari saat bagi pemula adalah agar supaya dengan pada".split())


def similar_keyword(a: str, b: str) -> bool:
    """Dua kata kunci yang maksudnya sama akan saling berebut peringkat."""
    x, y = (set(_norm(k).split()) - _COMMON for k in (a, b))
    return bool(x and y) and len(x & y) / len(x | y) >= 0.8


_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[\"“(*\[]?[A-Z])")


_INLINE_NUMBER = re.compile(r"(?:^|\s+)\(?(\d)\) ")


def split_inline_lists(md: str) -> str:
    """Ubah "1) ... 2) ... 3) ..." yang ditumpuk dalam satu paragraf menjadi daftar bernomor."""
    out = []
    for block in re.split(r"\n\s*\n", md.strip()):
        parts = _INLINE_NUMBER.split(block)
        numbers = [int(n) for n in parts[1::2]]
        if not _paragraphs(block) or len(numbers) < 2 or "(" in block and len(numbers) < 3 \
                or numbers != list(range(numbers[0], numbers[0] + len(numbers))):
            out.append(block)
            continue
        if parts[0].strip():
            out.append(parts[0].strip())
        out.append("\n".join(f"{n}. {t.strip().rstrip(',')}" for n, t in zip(numbers, parts[2::2])))
    return "\n\n".join(out)


_LIST_LINE = re.compile(r"\s*(?:[-*+]|\d+[.)]) ")


def tidy_markdown(md: str) -> str:
    """Rapikan Markdown yang salah tampil di web: daftar menempel di paragraf dan tabel tanpa baris pemisah."""
    if "```" in md:
        return md
    out: list[str] = []
    lines = md.split("\n")
    for i, line in enumerate(lines):
        prev = out[-1] if out else ""
        if _LIST_LINE.match(line) and prev.strip() and not _LIST_LINE.match(prev) and not prev.startswith((" ", "\t")):
            out.append("")
        out.append(line)
        after = lines[i + 1] if i + 1 < len(lines) else ""
        if line.startswith("|") and not prev.startswith("|") and after.startswith("|") \
                and not re.fullmatch(r"\|[\s:|-]+\|?\s*", after):
            out.append("|" + " --- |" * (line.strip().strip("|").count("|") + 1))
    return "\n".join(out)


def split_long_paragraphs(md: str) -> str:
    """Pecah paragraf panjang di batas kalimat, tanpa mengubah kata dan tanpa panggilan AI."""
    out = []
    for block in re.split(r"\n\s*\n", md.strip()):
        if not _paragraphs(block) or word_count(block) <= PARAGRAPH_MAX or "\n- " in block or "\n|" in block:
            out.append(block)
            continue
        current = ""
        for sentence in _SENTENCE_END.split(block.strip()):
            joined = f"{current} {sentence}".strip()
            if current and word_count(joined) > PARAGRAPH_MAX - 10:
                out.append(current)
                joined = sentence
            current = joined
        out.append(current)
    return "\n\n".join(out)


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

    issues += depth_issues(md, kw) + math_issues(md)

    if _faq_questions(md) < FAQ_MIN:
        issues.append(f"bagian FAQ (H2 'Pertanyaan yang sering muncul' + minimal {FAQ_MIN} pertanyaan H3) tidak ada")

    long_paras = [n for n in (word_count(p) for p in _paragraphs(md)) if n > PARAGRAPH_MAX]
    if long_paras:
        issues.append(f"{len(long_paras)} paragraf lebih dari {PARAGRAPH_MAX} kata "
                      f"(terpanjang {max(long_paras)}); pecah jadi paragraf pendek")
    informal = len(_INFORMAL.findall(md))
    if informal > INFORMAL_MAX:
        issues.append(f"kata 'nggak/gak/enggak' muncul {informal} kali (maks {INFORMAL_MAX}); "
                      "pakai 'tidak' di sebagian besar kalimat")

    blog_slugs = set(blog_slugs)
    allowed = set(INTERNAL_PAGES) | {f"/blog/{s}" for s in blog_slugs}
    paths = _internal_paths(md, site_url)
    if not paths:
        issues.append("tidak ada link internal ke halaman rutinvestasi.com")
    for p in paths:
        if p not in allowed:
            issues.append(f"link internal ke halaman yang tidak ada: {p}")
    if blog_slugs and not any(p.startswith("/blog/") for p in paths):
        issues.append("belum ada link ke artikel terkait di /blog")

    # Artikel dari berita: URL berita yang diberikan ke AI (disimpan di payload) boleh dan wajib ditautkan.
    sources = {u.rstrip("/") for u in article.get("source_urls") or () if u}
    site = _host(site_url)
    externals = [t for _, t in _LINK.findall(md) if t.startswith("http") and _host(t) != site]
    for t in externals:
        if not _official(t) and t.rstrip("/") not in sources:
            issues.append(f"link luar hanya boleh ke sumber resmi yang terdaftar: {t[:80]}")
    if sources and not any(t.rstrip("/") in sources for t in externals):
        issues.append("artikel dari berita belum menautkan sumber beritanya (pakai URL persis dari daftar berita)")
    if not any(_official(t) for t in externals):
        issues.append("belum ada link ke sumber resmi (OJK, LPS, BEI, KSEI, DJPPR, atau BI)")
    for text, _ in _LINK.findall(md):
        if _norm(text) in _GENERIC_ANCHORS:
            issues.append(f"anchor link '{text}' tidak deskriptif; tulis nama halamannya")
    return issues


# Kekurangan kecil: tetap memicu satu kali tulis ulang, tetapi tidak menahan artikel. Aturan keuangan,
# link, judul, dan kata kunci ganda tidak pernah masuk sini.
_MINOR_WORDS = (700, 1300)
_MINOR_PARAGRAPH = 90
_WORDS_ISSUE = re.compile(r"artikel (\d+) kata ")
_PARA_ISSUE = re.compile(r"\d+ paragraf lebih dari \d+ kata \(terpanjang (\d+)\)")
_KEYWORD_PLACE_ISSUE = re.compile(r"kata kunci utama '.*' tidak ada di (?:paragraf pertama|subjudul H2 mana pun)$")


def is_minor(issue: str) -> bool:
    if m := _WORDS_ISSUE.match(issue):
        return _MINOR_WORDS[0] <= int(m[1]) <= _MINOR_WORDS[1]
    if m := _PARA_ISSUE.match(issue):
        return int(m[1]) <= _MINOR_PARAGRAPH
    return bool(_KEYWORD_PLACE_ISSUE.match(issue)) or issue.startswith(DEPTH_ISSUE)


def words_hint(issue: str) -> str:
    """Arahan jumlah kata yang konkret; model sulit menebak kekurangannya dari angka batas saja."""
    m = _WORDS_ISSUE.match(issue)
    if not m:
        return ""
    diff = 1000 - int(m[1])
    return (f"Tambah sekitar {diff} kata: perdalam contoh hitungan dan penjelasan di bagian yang sudah ada."
            if diff > 0 else f"Kurangi sekitar {-diff} kata: buang pengulangan.")


def prompt_context(site_url: str, *, used_keywords: Iterable[str] = (), blog_slugs: Iterable[str] = ()) -> str:
    """Daftar link internal yang boleh dipakai dan kata kunci yang sudah terpakai, untuk prompt AI."""
    base = site_url.rstrip("/")
    lines = ["Halaman rutinvestasi.com yang boleh ditautkan dari artikel (pakai URL persis):"]
    lines += [f"- {base}{p}: {desc}" for p, desc in INTERNAL_PAGES.items()]
    lines.append("Sumber resmi yang boleh ditautkan (pakai URL persis, minimal 1):")
    lines += [f"- {u}: {desc}" for u, desc in OFFICIAL_SOURCES.items()]
    slugs = sorted(blog_slugs)
    if slugs:
        lines.append("Artikel yang sudah terbit (wajib tautkan minimal 1 yang paling terkait):")
        lines += [f"- {base}/blog/{s}" for s in slugs]
    used = sorted({_norm(k) for k in used_keywords if k.strip()})
    if used:
        lines.append("Kata kunci utama yang sudah dipakai artikel lain (jangan dipakai lagi): " + ", ".join(used))
    return "\n".join(lines)
