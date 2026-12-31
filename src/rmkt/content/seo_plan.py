"""Rencana SEO sebelum artikel ditulis: satu panggilan AI kecil, berlaku untuk model apa pun.

Model murah menulis artikel dangkal bila kata kunci, kerangka, dan isinya harus dipikirkan sekaligus.
Di sini kata kunci dan kerangka diputuskan dulu, diperiksa, lalu penulis tinggal mengikutinya.
Gagal membuat rencana tidak menghentikan artikel (hasil None).
"""
from __future__ import annotations

import logging
from typing import Iterable

from pydantic import BaseModel, Field

from .. import llm
from .seo import _norm, similar_keyword

log = logging.getLogger(__name__)

KEYWORD_WORDS = (2, 7)


class Section(BaseModel):
    heading: str = Field(description="Subjudul H2, sebaiknya berupa pertanyaan atau hasil yang dicari pembaca")
    points: str = Field(description="Isi konkret bagian ini: langkah, rumus, angka contoh, atau perbandingan")
    words: int = Field(description="Target jumlah kata, 120-220")


class ArticlePlan(BaseModel):
    search_intent: str = Field(description="Apa yang sebenarnya ingin diketahui atau dilakukan orang yang mencari ini")
    focus_keyword: str = Field(description="Kata kunci utama 3-6 kata, huruf kecil, persis seperti diketik di Google")
    secondary_keywords: list[str] = Field(description="3-5 variasi atau pertanyaan terkait yang juga diketik orang")
    direct_answer: str = Field(description="Jawaban langsung untuk pencarian itu, 1-2 kalimat, maks 45 kata")
    sections: list[Section] = Field(description="5-6 bagian H2 di luar FAQ, total 850-1000 kata")
    example: str = Field(description="Satu contoh hitungan sederhana dengan angka Rupiah lengkap dan hasil yang benar")
    table: str = Field(description="Satu tabel yang membantu pembaca: nama kolom dan baris yang diisi")
    faq: list[str] = Field(description="3-4 pertanyaan lanjutan yang belum dijawab di bagian lain")


SYSTEM = """Kamu perencana SEO untuk blog edukasi keuangan berbahasa Indonesia yang domainnya masih baru.
Halaman satu Google untuk kata kunci umum (mis. "reksa dana pasar uang", "apa itu inflasi") sudah dikuasai
bank dan media besar. Peluang kita ada di pencarian yang lebih spesifik dan belum dijawab tuntas.

Pilih kata kunci utama:
- Spesifik: situasi, orang, alat, atau masalah tertentu. Contoh pola: "dana darurat untuk pekerja lepas",
  "cara mencatat dividen di excel", "beda biaya reksa dana dan saham".
- Bahasa yang benar-benar diketik orang, bukan judul berita atau istilah karangan. Tanpa nominal dan tahun.
- Satu gagasan saja: jangan menyambung dua hal seperti "... dan pengaruhnya ke ...".
- Sesuai topik yang diberikan, dan berbeda maksud dari kata kunci yang sudah dipakai.

Susun kerangka yang lebih berguna daripada penjelasan umum: langkah yang bisa langsung dipraktikkan, rumus,
nama dokumen atau menu yang perlu dibuka, kesalahan yang sering terjadi beserta cara memperbaikinya.
Tepat satu subjudul H2 memuat kata kunci utama persis. Setiap bagian menambah informasi baru, tidak mengulang bagian lain.

Batas: edukasi, bukan ajakan membeli produk tertentu. Rupiah ditulis penuh ("Rp. 1.234.567"). Jangan
mengarang data pasar, tarif, atau aturan; bila angka hanya ilustrasi, sebut sebagai contoh."""


def _problem(keyword: str, used: Iterable[str]) -> str:
    n = len(keyword.split())
    if not KEYWORD_WORDS[0] <= n <= KEYWORD_WORDS[1]:
        return f"kata kunci '{keyword}' {n} kata; harus {KEYWORD_WORDS[0]}-{KEYWORD_WORDS[1]} kata dan spesifik"
    twin = next((u for u in used if similar_keyword(keyword, u)), None)
    return f"kata kunci '{keyword}' terlalu mirip dengan artikel yang sudah ada: '{twin}'" if twin else ""


def make_plan(topic: str, facts: str, used_keywords: Iterable[str]) -> ArticlePlan | None:
    used = sorted(used_keywords)
    prompt = (f"Topik: {topic}\n\nBerita terbaru (pakai hanya bila relevan):\n{facts}\n\n"
              f"Kata kunci yang sudah dipakai: {', '.join(used) or '(belum ada)'}")
    try:
        ask = prompt
        for _ in range(2):
            plan = llm.generate(SYSTEM, ask, ArticlePlan, effort="high", max_tokens=12000, temperature=0.4)
            plan.focus_keyword = " ".join(plan.focus_keyword.lower().split())
            problem = _problem(plan.focus_keyword, used)
            if not problem:
                log.info("rencana SEO: %s", plan.focus_keyword)
                return plan
            ask = f"{prompt}\n\nRencana sebelumnya ditolak: {problem}. Pilih kata kunci lain yang berbeda maksud."
        log.warning("rencana SEO ditolak: %s", problem)
    except Exception:
        log.exception("rencana SEO gagal; artikel ditulis tanpa rencana")
    return None


def brief(plan: ArticlePlan) -> str:
    """Rencana sebagai instruksi untuk penulis."""
    number = next((i for i, s in enumerate(plan.sections, 1) if plan.focus_keyword in _norm(s.heading)), 1)
    lines = ["Rencana SEO artikel (wajib diikuti):",
             f"- Kata kunci utama (focus_keyword, pakai persis): {plan.focus_keyword}",
             f"- Variasi yang dipakai secara wajar: {', '.join(plan.secondary_keywords)}",
             f"- Maksud pencarian: {plan.search_intent}",
             f"- Jawaban langsung untuk paragraf pertama: {plan.direct_answer}",
             "- Bagian H2 dan target panjangnya:"]
    lines += [f"  {i}. {s.heading} (sekitar {s.words} kata): {s.points}" for i, s in enumerate(plan.sections, 1)]
    lines.append(f"- H2 nomor {number} wajib memuat persis: {plan.focus_keyword}")
    lines += [f"- Contoh hitungan: {plan.example}", f"- Tabel Markdown: {plan.table}",
              f"- Pertanyaan FAQ: {' | '.join(plan.faq)}"]
    return "\n".join(lines)
