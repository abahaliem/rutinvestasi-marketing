"""Pemeriksaan otomatis sebelum konten atau balasan boleh terbit.

Konten yang gagal di sini tidak pernah terbit otomatis; ia diblokir dan dikirim
ke Telegram untuk diperiksa manual.
"""
from __future__ import annotations

import re

DISCLAIMER = (
    "Konten ini untuk edukasi, bukan ajakan membeli atau menjual efek tertentu. "
    "Keputusan investasi sepenuhnya tanggung jawab masing-masing."
)

# Nominal singkatan: "Rp 10 jt", "5rb", "1,2 M", "10 juta", "2 miliar", "50k"
_ABBREV = re.compile(
    r"(?:\bRp\.?\s*)?\b\d+(?:[.,]\d+)?\s*(?:rb|ribu|jt|juta|m|mio|miliar|milyar|t|triliun|k)\b",
    re.IGNORECASE,
)
# "Rp" yang tidak diikuti format baku "Rp. " + angka
_RP_FORMAT = re.compile(r"\bRp(?!\. \d)\.?\s*\d", re.IGNORECASE)

_BANNED_TERMS = ["net worth", "networth"]

_ADVICE = [
    r"pasti (?:untung|cuan|naik|profit)",
    r"dijamin (?:untung|cuan|naik|profit)",
    r"auto ?cuan",
    r"cuan pasti",
    r"tanpa risiko",
    r"bebas risiko",
    r"anti rugi",
    r"return pasti",
    r"wajib (?:beli|jual|serok)",
    r"(?:beli|jual|serok|buy|sell)\s+(?:sekarang|sebelum terlambat)",
    r"target harga",
    r"rekomendasi (?:saham|beli|jual)",
    r"\b(?i:beli|jual|serok|buy|sell|hold)\s+\$?[A-Z]{4}\b",
]
_ADVICE_RE = [re.compile(p, re.IGNORECASE if "[A-Z]" not in p else 0) for p in _ADVICE]

# Rutinvestasi baru mulai: jangan mengarang pembaca/pengguna yang bercerita ke akun resmi.
_AUDIENCE_CLAIMS = re.compile(
    r"(?:cerita|curhat|bilang|mengeluh|bertanya|nanya)\s+(?:ke|kepada|pada|sama)\s+kami"
    r"|\bpengguna\s+(?:kami|rutinvestasi)\b"
    r"|\bkami\s+(?:sering\s+)?(?:dapat|menerima|terima)\s+(?:banyak\s+)?(?:pertanyaan|cerita|curhat|pesan)",
    re.IGNORECASE,
)

X_LIMIT = 280
X_URL_LEN = 23
_URL = re.compile(r"https?://[^\s)]+")
# Alamat situs, dengan atau tanpa https://: "ojk.go.id", "www.contoh.org", "rutinvestasi.com/ig"
_SITE = re.compile(r"https?://\S+|\bwww\.\S+|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|net|org|id|io|app|ly|info|xyz|site|link)\b",
                   re.IGNORECASE)


def format_rupiah(amount: int | float) -> str:
    """1234567 -> 'Rp. 1.234.567' (aturan produk: selalu penuh)."""
    n = int(round(amount))
    sign = "-" if n < 0 else ""
    return f"{sign}Rp. {abs(n):,}".replace(",", ".")


def x_length(text: str) -> int:
    """Perkiraan panjang menurut X: setiap URL dihitung 23 karakter."""
    return len(_URL.sub("x" * X_URL_LEN, text))


def use_kamu(text: str) -> str:
    """Sapaan pembaca selalu "kamu": huruf besar hanya di awal kalimat."""
    text = re.sub(r"(^|[.!?:]\s+|\n\s*(?:[-*#|>]+ |\d+\. )?)Anda\b", r"\1Kamu", text)
    return re.sub(r"\bAnda\b", "kamu", text)


def check_text(text: str) -> list[str]:
    issues: list[str] = []
    text = _URL.sub(" ", text)  # alamat berita bisa memuat "rp18400"; itu bukan tulisan kita
    for m in _ABBREV.finditer(text):
        issues.append(f"nominal disingkat: '{m.group(0).strip()}' (tulis penuh, mis. {format_rupiah(1_000_000)})")
    for m in _RP_FORMAT.finditer(text):
        issues.append(f"format Rupiah salah: '{m.group(0)}' (pakai 'Rp. 1.234.567')")
    low = text.lower()
    for t in _BANNED_TERMS:
        if t in low:
            issues.append(f"istilah dilarang: '{t}' (pakai 'nilai aset')")
    for rx in _ADVICE_RE:
        m = rx.search(text)
        if m:
            issues.append(f"terdengar seperti ajakan/janji investasi: '{m.group(0)}'")
    return issues


def check_no_links(text: str) -> list[str]:
    """Balasan YouTube tidak memuat alamat situs: balasan seperti itu pernah hilang setelah terkirim."""
    m = _SITE.search(text)
    return [f"alamat situs: '{m.group(0)}' (sebut namanya saja, mis. 'kontak OJK 157')"] if m else []


def check_content(text: str) -> list[str]:
    """Pemeriksaan konten harian akun resmi: aturan umum + tanpa klaim pembaca/pengguna karangan.

    Balasan ke orang sungguhan memakai `check_text` saja, karena boleh mengajak "cerita ke kami".
    """
    issues = check_text(text)
    m = _AUDIENCE_CLAIMS.search(text)
    if m:
        issues.append(f"klaim pembaca/pengguna yang belum tentu ada: '{m.group(0)}' "
                      "(tulis sebagai keresahan umum, mis. 'banyak orang merasa')")
    return issues


def check_x_posts(posts: list[str]) -> list[str]:
    issues: list[str] = []
    for i, p in enumerate(posts, 1):
        n = x_length(p)
        if n > X_LIMIT:
            issues.append(f"post #{i} terlalu panjang ({n} > {X_LIMIT})")
        if not p.strip():
            issues.append(f"post #{i} kosong")
    return issues
