"""Penyunting: satu panggilan AI yang mencari kalimat keliru dan mengganti kalimat itu saja.

Penulis (model apa pun) kadang memberi saran terbalik atau mengarang fitur. Teks tidak ditulis ulang:
kode mengganti kutipan persis, dan membuang penggantian yang melanggar aturan. Gagal: teks tetap dipakai.
"""
from __future__ import annotations

import logging
from typing import Callable

from pydantic import BaseModel, Field

from .. import llm
from .seo import INTERNAL_PAGES

log = logging.getLogger(__name__)

MAX_FIXES = 8


class Fix(BaseModel):
    quote: str = Field(description="Kutipan persis dari teks, cukup satu atau dua kalimat, hanya muncul sekali")
    reason: str = Field(description="Kenapa keliru, satu kalimat")
    replacement: str = Field(description="Kalimat pengganti yang benar, panjang dan gaya setara")


class Review(BaseModel):
    fixes: list[Fix] = Field(description=f"Maks {MAX_FIXES} perbaikan terpenting; kosong bila tidak ada yang keliru")


SYSTEM = """Kamu editor fakta untuk konten edukasi keuangan Indonesia. Periksa teks kalimat demi kalimat dan laporkan
HANYA yang keliru:
- saran yang arahnya terbalik atau tidak masuk akal bila dijalankan;
- hitungan, rumus, atau kesimpulan yang tidak cocok dengan angkanya;
- dua bagian yang saling bertentangan;
- fakta aturan, pajak, penjaminan, atau cara kerja produk yang salah, atau angka yang disebut pasti padahal
  berbeda-beda (beri keterangan "contoh" atau "cek tarif resminya");
- klaim fitur Rutinvestasi atau kalkulatornya di luar daftar halaman yang diberikan;
- kalimat rusak, terpotong, atau tidak bisa dipahami.

Jangan mengubah gaya, pilihan kata, atau hal yang sudah benar. Jangan menambah fakta baru yang tidak kamu yakini;
bila ragu, buat kalimatnya lebih umum. Pertahankan link Markdown, sapaan "kamu", dan penulisan "Rp. 1.234.567".
Jangan menambah janji untung atau ajakan membeli."""


def review(texts: dict[str, str], facts: str, check: Callable[[str, str], list[str]]) -> dict[str, str]:
    """Teks per bagian setelah disunting. `check(bagian, teks)` mengembalikan pelanggaran aturan."""
    pages = "\n".join(f"- {p}: {d}" for p, d in INTERNAL_PAGES.items())
    body = "\n\n".join(f"=== {name} ===\n{text}" for name, text in texts.items())
    try:
        found = llm.generate(SYSTEM, f"Halaman Rutinvestasi:\n{pages}\n\nFakta berita:\n{facts or '(tidak ada)'}\n\n{body}",
                             Review, effort="high", max_tokens=16000, temperature=0.2).fixes[:MAX_FIXES]
    except Exception:
        log.exception("penyunting gagal; teks dipakai apa adanya")
        return texts
    out = dict(texts)
    for fix in found:
        name = next((n for n, t in out.items() if fix.quote.strip() and t.count(fix.quote) == 1), None)
        if name is None or not fix.replacement.strip() or len(fix.replacement) > 2 * len(fix.quote) + 120:
            log.info("suntingan dilewati: %s", fix.reason)
            continue
        new = out[name].replace(fix.quote, fix.replacement)
        if len(check(name, new)) > len(check(name, out[name])):
            log.info("suntingan melanggar aturan, dilewati: %s", fix.reason)
            continue
        out[name] = new
        log.info("disunting [%s]: %s", name, fix.reason)
    return out
