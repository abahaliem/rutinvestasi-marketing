# Rutinvestasi Marketing

Mesin pemasaran otomatis (Python) untuk Rutinvestasi: konten edukasi harian (artikel SEO, thread X,
video TikTok), publikasi lewat API resmi ke X, TikTok, Threads, Instagram, Facebook Page, YouTube,
dan website, serta lead hunter di X. Satu panggilan AI menghasilkan semua teks: thread Threads ditulis
terpisah dari thread X, dan Instagram/Facebook/YouTube memakai video TikTok yang sama dengan caption,
hashtag, dan judul khusus tiap platform. Login sosmed adalah pemicunya: AI hanya menulis, dan job hanya
menerbitkan atau memantau, sosmed yang sudah login; artikel website tetap dibuat setiap hari. Berjalan sebagai service systemd di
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
- SEO artikel dicek di `src/rmkt/content/seo.py`: satu `focus_keyword` unik (ada di judul, paragraf
  pertama, dan satu H2), 900-1100 kata (cek 850-1200), paragraf maks 60 kata, FAQ, link internal
  hanya ke halaman yang ada di `seo.INTERNAL_PAGES` atau artikel yang sudah terbit (wajib 1 artikel
  terkait bila ada), minimal 1 link `seo.OFFICIAL_SOURCES` (link luar lain ditolak, kecuali URL
  berita di payload `source_urls` artikel hari tren, yang wajib ditautkan minimal 1), anchor
  deskriptif, dan "nggak/gak" maks 5 kali (boleh, tapi dibatasi). Slug mengikuti validasi endpoint web.
- Kekurangan SEO kecil (`seo.is_minor`: 700-1300 kata, paragraf sampai 90 kata, letak kata kunci di
  paragraf pertama/H2) memicu satu tulis ulang tetapi tidak menahan artikel. Pelanggaran lain tetap
  diblokir; jangan memasukkan aturan keuangan atau link ke `is_minor`.
- Sebelum menulis ada rencana SEO (`src/rmkt/content/seo_plan.py`, satu panggilan AI kecil, netral penyedia):
  kata kunci spesifik 2-7 kata yang tidak mirip artikel lain (`seo.similar_keyword`), kerangka H2, contoh
  hitungan, tabel, dan FAQ. Rencana gagal tidak menghentikan artikel. Kedalaman isi (`seo.depth_issues`) hanya
  memicu tulis ulang; hitungan Rupiah yang salah (`seo.math_issues`) menahan artikel. Paragraf panjang dipecah
  oleh kode (`seo.split_long_paragraphs`), tanpa AI. Daftar, tabel, dan sapaan "Anda" juga dirapikan kode.
- Setelah ditulis, `src/rmkt/content/editor.py` (satu panggilan AI) mengoreksi kalimat keliru di artikel dan
  Threads/X dengan mengganti kutipan persis; penggantian yang melanggar guardrails dibuang.
- Panggilan AI `openai_compatible` (produksi: DeepSeek lewat Netra dan 9router) selalu mengirim
  `reasoning_effort` dan JSON Schema ketat. Jangan dihapus: tanpa tingkat berpikir, DeepSeek sering salah hitung.
  Opsi yang ditolak server (HTTP 400) dilepas otomatis. Dokumentasi: https://netra.sh/docs/reference.md
- Gaya natural seperti orang ngobrol, berangkat dari keresahan pembaca (curhat), tanpa klise AI.
  Curhat ditulis sebagai keresahan umum; akun resmi tidak boleh mengarang testimoni atau kisah
  pribadi "aku pakai Rutinvestasi". Tahap awal murni edukasi: konten harian tidak boleh mengklaim
  pembaca/pengguna yang cerita ke kami (`guardrails.check_content`); balasan komentar boleh.
- Link ke situs diberi UTM saat terbit (`src/rmkt/tracking.py`); payload tersimpan tetap tanpa UTM.
  Postingan Facebook ditambah link artikel hari itu saat terbit (`pipeline._with_article_link`), tanpa AI.
  Metrik postingan (`src/rmkt/metrics.py`) hanya lewat API resmi; ringkasannya boleh masuk prompt AI
  sebagai acuan, bukan untuk menyalin kalimat.
- Topik harian selang-seling (`generator.is_trend_day`): satu hari dari kalender `topics.py`, hari
  berikutnya dari yang ramai dicari (`src/rmkt/content/trends.py`: RSS resmi Google Trends Indonesia +
  berita pasar), dipilih model filter hanya bila ada sudut edukasi keuangan yang jujur.
  Dugaan pelanggaran emiten/perusahaan/orang tertentu tidak diangkat (`trends.is_company_case`).
  Fakta peristiwa hanya dari berita kandidat itu. Tidak cocok atau gagal: kalender `topics.py`.
- Threads (`generator.threads_brief`): dua hari postingan tunggal, dua hari thread, pembuka bergilir.
  Gaya (`check_threads_style`) hanya memicu tulis ulang, tidak memblokir. Topik (`threads_topic`)
  dipasang di post pertama saat terbit, tanpa AI. Metrik komentar Threads tidak menghitung balasan sendiri.
- Threads terbit 3 kali sehari: `threads_pagi` dan `threads_siang` (satu postingan pendek tanpa gambar,
  `generator.generate_threads_extra`) serta `threads` malam dari paket harian. Topik tambahan tidak
  ditandai di `used_topics`, supaya jatah topik artikel tidak habis. Keduanya memakai berita hangat bila
  ada yang cocok; berita yang sudah dipakai hari itu tidak ditawarkan lagi. Cadangannya kalender topik.
- Laporan pengikut harian ke Telegram: `src/rmkt/followers.py` (`FOLLOWER_*`), hanya dari API resmi.
- Video (`VIDEO_ENABLED`): dua per hari di Instagram dan Facebook, ditulis di panggilan AI yang sama dengan paket
  harian (`generator.FullPack`). Siang (`VIDEO_NOON_AT`): `video_siang` + caption `instagram_siang`/`facebook_siang`,
  topik lain dari kalender, versi musik. Malam: skrip `tiktok`, topik utama, suara orang. Skrip yang ditahan
  pemeriksa tidak pernah jadi video; malam diganti gambar harian bila gambar itu belum terbit pagi, siang
  dilewati. Pagi (`IMAGE_MORNING_AT`): gambar harian dengan caption sendiri, `instagram_pagi`/`facebook_pagi`.
  Video lebih tua dari `VIDEO_KEEP_DAYS` (14) dihapus tiap 03:10 (`pipeline.clean_videos`). Mati: gambar harian saja,
  TikTok dan YouTube dilewati (`generator.active_channels`).
  Naskah video (`generator.check_channel`): narasi di atas 55 detik hanya memicu tulis ulang, nominal samar
  ("ratusan juta") menahan video. Teks mengikuti waktu kata dari edge-tts; foto latar hanya
  dari daftar yang sudah diperiksa (`video/photos.py`, disimpan `rmkt foto` karena Pixabay membatasi unduhan), AI cukup memilih temanya.
  Lagu (`video/music.py`) dan pengisi suara berganti tiap hari.
  Suasana (`video/mood.py`) dipilih AI di naskah, menentukan lagu dan gaya suara. Lagu dari katalog
  FreePD (`rmkt musik`, CC0). Video dan gambar tidak menampilkan kredit foto atau lagu atas permintaan pemilik, jadi
  jangan memasukkan lagu yang mewajibkan kredit (mis. CC BY) atau tanpa lisensi bisnis. Suara putus: coba ulang, lalu pakai versi musik.
- Satu gambar per hari (`src/rmkt/content/image.py`): foto Pixabay + kartu brand 1200x675, dipakai
  artikel, X, Threads, dan Facebook; Instagram memakai versi tegak 1080x1350 dari brief yang sama, karena
  grid profil (3:4) memotong judul di gambar melebar. Teks di gambar ikut diperiksa guardrails.

## Brand visual

- Semua materi visual memakai brand resmi dari `src/rmkt/brand.py`: ungu `#6D3BD6`, emas `#F4B63F`,
  gradien ungu `#2A1270` -> `#6D3BD6` (dari ikon resmi), navy `#1F2E45`, font **Poppins**.
- Warna dan logo diambil dari `GET https://rutinvestasi.com/api/v1/config` -> `brand` (sumber yang
  sama dengan web dan mobile). Jangan menulis kode warna atau path font langsung di modul lain.
- Emas tidak dipakai untuk teks kecil di atas putih (kontras rendah).

## Aturan otomasi platform (jangan dilonggarkan)

- Posting hanya lewat API resmi dengan OAuth. Jangan menambahkan login otomatis lewat browser,
  penyimpanan password akun, atau teknik menghindari deteksi bot.
- Pantauan influencer (`src/rmkt/leads/watch.py`): komentar di postingan orang lain dan balasan ke
  komentatornya selalu draft; dikirim hanya lewat persetujuan (per item atau "Kirim yang dipilih").
  Jangan tambahkan mode kirim otomatis.
- Pencarian lead (`src/rmkt/leads/search.py`, X di `hunter.py`) hanya lewat API resmi: X search,
  Threads keyword search, YouTube search + komentar, Instagram hashtag. Tanpa scraping. Yang dicari: curhat soal
  mencatat investasi dan pertanyaan dasar pemula (`search.is_candidate` lalu `hunter.score_post`). YouTube membaca
  video yang komentarnya ramai. Draft yang melanggar guardrails tidak bisa dikirim (dashboard maupun Telegram) sebelum diedit.
  Balasan YouTube tidak boleh memuat alamat situs (`guardrails.check_no_links`): dua balasan berisi `ojk.go.id`
  hilang setelah terkirim. Balasan di video orang lain berjeda 5 menit lewat status `queued` (`hunter.approve`,
  `hunter.send_queued`); jangan memanggil `send_reply` langsung dari tombol.
  Telegram paling banyak 3 lead per platform per putaran, sisanya diringkas. Facebook dan
  TikTok tidak didukung karena tidak ada API resmi.
- Balasan otomatis hanya untuk orang yang me-mention/membalas akun kita atau berkomentar di postingan
  kita (`src/rmkt/leads/comments.py`): maks 3 balasan per orang per 24 jam, kuota harian per platform,
  keluhan/hal sensitif diteruskan ke manusia. Balasan ke orang asing hasil
  pencarian harus lewat persetujuan manual (tombol Telegram).
- Akun resmi tidak boleh berpura-pura sebagai pengguna biasa.
- Bluesky (`src/rmkt/publish/bluesky.py`) memakai OAuth AT Protocol (PAR + PKCE + DPoP); callback
  memeriksa state, `iss`, dan `sub`. Kunci klien di `data/bluesky_client_key.pem`.
- Tombol Login di dashboard hanya membuka halaman OAuth resmi; pengguna sendiri yang login di sana.
  Callback `/oauth/<provider>/callback` divalidasi lewat `state` acak sekali pakai (15 menit).
- Video TikTok ditandai `is_aigc`; video YouTube ditandai `containsSyntheticMedia`.

## Dashboard

- Frontend Vue 3 + Vite + TypeScript di `dashboard/`, API FastAPI di `src/rmkt/web/api.py`.
- Warna di `dashboard/src/style.css` harus sama dengan brand resmi (lihat bagian Brand visual).
- Status selalu ikon + label, bukan warna saja. Rupiah tetap ditulis penuh.
- Semua endpoint `/api` (kecuali brand) wajib token; jangan mengirim nilai rahasia `.env` ke frontend.

## Keamanan

- `.env`, `data/` (berisi token OAuth), dan `output/` tidak pernah di-commit.
- Token dan API key tidak boleh masuk log.
- `src/rmkt/backup.py` mencadangkan database dan kunci Bluesky tiap 03:00 ke `data/backups/` (7 hari).
  Isinya memuat token OAuth: jangan disalin ke luar server tanpa enkripsi.
- Pengaturan AI dari dashboard (`config.ai_settings`) disimpan di `data/rmkt.db` dan menimpa `.env`.
  API key bersifat tulis-saja: API hanya mengembalikan status dan 4 karakter terakhir, dan pesan
  error tes koneksi disensor.

## Tes

`.venv/bin/pytest` dan `cd dashboard && npm run build` (termasuk cek tipe).
