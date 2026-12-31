"""Kalender topik edukasi. Tiap hari dipilih satu topik yang belum pernah dipakai,
bergilir antar pilar. Tambahkan topik baru di sini kapan saja."""
from __future__ import annotations

from datetime import date

PILLARS: dict[str, list[str]] = {
    "dasar": [
        "Beda saham, reksa dana, obligasi, dan emas dalam bahasa sehari-hari",
        "Apa itu reksa dana pasar uang dan untuk siapa cocoknya",
        "Apa itu SBN ritel (ORI, SR, SBR, ST) dan bedanya",
        "Apa itu dividen dan kapan dibagikan",
        "Apa itu inflasi dan kenapa uang di tabungan bisa 'menyusut'",
        "Bunga majemuk: kenapa mulai lebih awal itu penting",
        "Apa itu diversifikasi dan kenapa jangan taruh semua di satu tempat",
        "Profil risiko: konservatif, moderat, agresif",
        "Apa itu IHSG dan cara membacanya",
        "Biaya-biaya tersembunyi saat berinvestasi (fee beli, jual, pajak)",
    ],
    "kebiasaan": [
        "Kenapa investasi perlu dicatat, bukan cuma diingat",
        "Cara menghitung nilai aset total dari banyak aplikasi investasi",
        "Cara menghitung keuntungan investasi yang sebenarnya (bukan cuma harga naik)",
        "Rutin investasi bulanan (DCA): cara kerja dan contoh hitungannya",
        "Cara menyusun dana darurat sebelum berinvestasi",
        "Review portofolio bulanan dalam 10 menit",
        "Kesalahan mencatat investasi di Excel yang sering terjadi",
        "Cara menentukan tujuan investasi: dana pendidikan, rumah, pensiun",
        "Rebalancing portofolio: kapan dan bagaimana",
        "Mencatat emas fisik dan emas digital dengan rapi",
    ],
    "salah_kaprah": [
        "Salah kaprah: investasi harus pakai modal besar",
        "Salah kaprah: harga saham murah berarti saham bagus",
        "Salah kaprah: reksa dana pasti aman",
        "Salah kaprah: ikut-ikutan saham yang lagi ramai",
        "Salah kaprah: emas selalu naik",
        "Salah kaprah: rugi di kertas sama dengan rugi beneran",
        "Salah kaprah: investasi sama dengan trading",
        "Ciri-ciri investasi bodong dan cara cek legalitas di OJK",
    ],
}


def all_topics() -> list[tuple[str, str]]:
    return [(p, t) for p, ts in PILLARS.items() for t in ts]


def evergreen_topic(day: date, avoid: set[str]) -> str:
    """Topik untuk postingan pendek: berputar di seluruh kalender tanpa menandainya terpakai,
    supaya jatah topik artikel tidak habis."""
    ts = [t for _, t in all_topics()]
    order = [ts[((day.toordinal() + i) * 11) % len(ts)] for i in range(len(ts))]
    return next((t for t in order if t not in avoid), order[0])


def pick_topic(day: date, used: set[str]) -> tuple[str, str]:
    """Pilar bergilir per hari; ambil topik pertama yang belum dipakai."""
    pillars = list(PILLARS)
    for offset in range(len(pillars)):
        pillar = pillars[(day.toordinal() + offset) % len(pillars)]
        for t in PILLARS[pillar]:
            if t not in used:
                return pillar, t
    # Semua sudah dipakai: ulang dari awal dengan sudut pandang baru.
    pillar = pillars[day.toordinal() % len(pillars)]
    ts = PILLARS[pillar]
    return pillar, ts[day.toordinal() % len(ts)]
