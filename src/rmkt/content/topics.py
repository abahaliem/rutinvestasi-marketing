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
        "Cara membaca fund fact sheet reksa dana untuk pemula",
        "Apa itu NAB reksa dana dan kenapa angkanya berubah tiap hari",
        "Beda reksa dana saham, campuran, dan pendapatan tetap",
        "Reksa dana indeks dan ETF: apa bedanya",
        "Apa itu RDN dan SID, dan kenapa investor membutuhkannya",
        "Apa itu kupon obligasi dan kenapa harga obligasi bisa naik turun",
        "Bagaimana suku bunga BI memengaruhi tabungan, cicilan, dan investasi",
        "Deposito: cara kerja, jatuh tempo, dan batas penjaminan LPS",
        "Apa itu likuiditas dan kenapa penting sebelum memilih investasi",
        "Investasi syariah: apa bedanya dengan yang konvensional",
        "Apa itu laporan keuangan perusahaan dan bagian mana yang dibaca pemula",
        "Beda emas batangan, emas perhiasan, dan emas digital sebagai simpanan",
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
        "Cara membagi gaji bulanan: kebutuhan, tabungan, dan investasi",
        "Lunasi utang dulu atau mulai investasi dulu: cara menimbangnya",
        "Cara mengatur THR dan bonus supaya tidak habis begitu saja",
        "Cara mengatur keuangan untuk pekerja lepas dengan penghasilan tidak tetap",
        "Membicarakan uang dengan pasangan sebelum dan sesudah menikah",
        "Cara menghitung kebutuhan dana pensiun secara sederhana",
        "Cara menyimpan catatan aset supaya keluarga tahu saat darurat",
        "Melaporkan investasi di SPT tahunan: data apa saja yang perlu disiapkan",
        "Cara mengecek langganan dan pengeluaran kecil yang bocor tiap bulan",
        "Kapan sebaiknya mengevaluasi investasi yang nilainya turun",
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
        "Salah kaprah: menabung saja sudah cukup untuk masa depan",
        "Salah kaprah: harus paham semuanya dulu baru mulai investasi",
        "Salah kaprah: investasi cuma untuk orang bergaji besar",
        "Salah kaprah: imbal hasil masa lalu akan terulang",
        "Salah kaprah: makin banyak produk berarti makin terdiversifikasi",
        "Salah kaprah: harus menunggu harga paling bawah untuk mulai",
        "Salah kaprah: dividen besar berarti perusahaannya sehat",
        "Salah kaprah: deposito tidak punya kekurangan",
        "Salah kaprah: dana darurat boleh ditaruh di saham",
        "Salah kaprah: sering cek harga bikin hasil investasi lebih baik",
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
