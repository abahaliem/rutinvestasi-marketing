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

## Brand visual

- Semua materi visual memakai brand resmi dari `src/rmkt/brand.py`: ungu `#6D3BD6`, emas `#F4B63F`,
  gradien ungu `#2A1270` -> `#6D3BD6` (dari ikon resmi), navy `#1F2E45`, font **Poppins**.
- Warna dan logo diambil dari `GET https://rutinvestasi.com/api/v1/config` -> `brand` (sumber yang
  sama dengan web dan mobile). Jangan menulis kode warna atau path font langsung di modul lain.
- Emas tidak dipakai untuk teks kecil di atas putih (kontras rendah).

## Aturan otomasi platform (jangan dilonggarkan)

- Posting hanya lewat API resmi dengan OAuth. Jangan menambahkan login otomatis lewat browser,
  penyimpanan password akun, atau teknik menghindari deteksi bot.
- Balasan otomatis hanya untuk orang yang me-mention/membalas akun kita. Balasan ke orang asing hasil
  pencarian harus lewat persetujuan manual (tombol Telegram).
- Akun resmi tidak boleh berpura-pura sebagai pengguna biasa.
- Video TikTok ditandai `is_aigc`.

## Dashboard

- Frontend Vue 3 + Vite + TypeScript di `dashboard/`, API FastAPI di `src/rmkt/web/api.py`.
- Warna di `dashboard/src/style.css` harus sama dengan brand resmi (lihat bagian Brand visual).
- Status selalu ikon + label, bukan warna saja. Rupiah tetap ditulis penuh.
- Semua endpoint `/api` (kecuali brand) wajib token; jangan mengirim nilai rahasia `.env` ke frontend.

## Keamanan

- `.env`, `data/` (berisi token OAuth), dan `output/` tidak pernah di-commit.
- Token dan API key tidak boleh masuk log.

## Tes

`.venv/bin/pytest` dan `cd dashboard && npm run build` (termasuk cek tipe).
