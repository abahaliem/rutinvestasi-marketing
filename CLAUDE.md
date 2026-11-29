# Rutinvestasi Marketing

Mesin pemasaran otomatis (Python) untuk Rutinvestasi: konten edukasi harian (artikel SEO, thread X,
video TikTok), publikasi lewat API resmi, dan lead hunter di X. Berjalan sebagai service systemd di
server; lihat README.md.

## Batas repo

- Repo ini hanya berisi alat pemasaran. Aplikasi mobile ada di `abahaliem/rutinvestasi-mobile`,
  web/backend di `abahaliem/rutinvestasi-apps`. Jangan menyalin kode antar repo.
- Endpoint penerima artikel di rutinvestasi.com dikerjakan di repo web, bukan di sini.

## Aturan konten (dicek otomatis di `src/rmkt/guardrails.py`)

- Rupiah selalu penuh: "Rp. 1.234.567". Tidak pernah rb, jt, juta, M, miliar, k.
- Pakai "nilai aset", bukan "net worth". Bahasa Indonesia santai, menyapa "kamu".
- Edukasi, bukan nasihat investasi: tanpa ajakan beli/jual efek tertentu, tanpa janji untung.
- Artikel wajib memuat disclaimer `guardrails.DISCLAIMER`.

## Aturan otomasi platform (jangan dilonggarkan)

- Posting hanya lewat API resmi dengan OAuth. Jangan menambahkan login otomatis lewat browser,
  penyimpanan password akun, atau teknik menghindari deteksi bot.
- Balasan otomatis hanya untuk orang yang me-mention/membalas akun kita. Balasan ke orang asing hasil
  pencarian harus lewat persetujuan manual (tombol Telegram).
- Akun resmi tidak boleh berpura-pura sebagai pengguna biasa.
- Video TikTok ditandai `is_aigc`.

## Keamanan

- `.env`, `data/` (berisi token OAuth), dan `output/` tidak pernah di-commit.
- Token dan API key tidak boleh masuk log.

## Tes

`.venv/bin/pytest`
