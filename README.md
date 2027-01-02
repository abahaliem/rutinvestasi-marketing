# rutinvestasi-marketing

Mesin pemasaran otomatis Rutinvestasi. Berjalan terus di server dan setiap hari:

1. **05:30 WIB:** memilih satu topik edukasi, membaca berita pasar (RSS), lalu AI membuat
   - artikel SEO untuk rutinvestasi.com,
   - thread X dan thread Threads (ditulis terpisah, Threads lebih santai dan mengajak diskusi),
   - bila `VIDEO_ENABLED=true` (default mati): skrip video TikTok yang langsung dirender menjadi video vertikal bersuara. Video yang sama
     juga terbit sebagai Instagram Reels, video Facebook Page, dan YouTube Shorts, masing-masing
     dengan caption, hashtag, dan judul yang ditulis khusus untuk platform itu. Instagram dan Facebook juga
     mendapat video kedua jam `VIDEO_NOON_AT` (12:00, topik lain, versi musik) dan gambar harian
     jam `IMAGE_MORNING_AT` (07:30).

   - satu gambar 1200x675 (foto stok Pixabay yang relevan + judul dan logo Rutinvestasi) untuk
     artikel, thread X, Threads, Instagram, dan Facebook. Selama video mati, TikTok dan YouTube dilewati.

   Gaya bahasanya natural seperti orang ngobrol dan berangkat dari keresahan pembaca.
   Threads, Instagram, Facebook, dan YouTube hanya ikut dibuat bila akunnya sudah login.
2. **Pemeriksaan otomatis:** format Rupiah penuh, tanpa "net worth", tanpa ajakan beli/jual atau
   janji untung, panjang post X, dan disclaimer. Konten yang gagal tidak terbit dan dikirim ke Telegram.
3. **07:00 WIB:** artikel yang lolos terbit ke website (pembaca blog paling aktif pagi hari kerja).
   **19:00 WIB:** konten sosmed yang lolos terbit ke X, TikTok, Threads, Instagram, Facebook, dan YouTube.
   **07:30 dan 12:00 WIB:** dua postingan pendek tambahan di Threads (`THREADS_EXTRA_POSTS`). Pagi topik
   dasar, siang berita hangat bila ada yang cocok.
4. **Setiap 15 menit:** membaca mention @akun X dan komentar di postingan kita di Threads, Instagram,
   Facebook, dan YouTube, lalu membalas otomatis dengan bahasa natural seperti admin manusia.
   Spam dilewati; keluhan akun/pembayaran atau hal sensitif diteruskan ke Telegram dan menu Lead
   untuk dicek manusia. Komentar TikTok belum bisa karena TikTok tidak menyediakan API-nya.
5. **Setiap 2 jam (opsional):** mencari orang yang curhat soal mencatat investasi di X, Threads,
   YouTube (komentar di video keuangan), Instagram (hashtag), dan Bluesky (gratis, tanpa review), menilai dengan AI, lalu mengirim
   draft balasan ke Telegram dan menu Lead dengan tombol **Kirim / Lewati**. Balasan ke orang asing
   tidak pernah otomatis. Instagram tidak mengizinkan balasan lewat API, jadi draft disalin dan
   ditempel manual. Facebook dan TikTok tidak menyediakan API pencarian, jadi tidak didukung.
6. **Pantau influencer (setiap 2 jam):** isi daftar akun/channel investasi di menu Lead (YouTube,
   Threads, X, Bluesky). Sistem membaca postingan baru mereka, menyiapkan satu komentar dari akun kita yang
   menambah nilai, dan draft balasan untuk komentar orang yang relevan. Semua menunggu persetujuan;
   di menu Lead bisa dipilih banyak lalu **Kirim yang dipilih** sekaligus. Khusus YouTube, balasan di video
   orang lain dikirim satu per satu dengan jeda 5 menit (tab **Antrean**, bisa dibatalkan).
7. **Setiap 6 jam:** mengambil metrik postingan 30 hari terakhir lewat API resmi (tayangan, suka,
   komentar, bagikan, simpan) dari X, Threads, Instagram, Facebook, YouTube, dan TikTok. Topik yang
   paling dan paling sedikit direspons ikut dikirim ke AI sebagai acuan konten berikutnya (mulai
   setelah ada 4 hari terukur). Tiap kanal dibandingkan dengan dirinya sendiri, jadi kanal dengan
   angka besar tidak mendominasi.

Link ke rutinvestasi.com di X, Threads, Facebook, YouTube, dan balasan otomatis diberi parameter UTM
(`utm_source=<platform>`, `utm_medium=social|reply`, `utm_campaign=harian-<tanggal>`), supaya kunjungan
dan pendaftaran bisa ditelusuri di analitik web. Link di caption TikTok dan Instagram tidak bisa
diklik, jadi tidak ditandai. Isi konten yang tersimpan tetap bersih; UTM ditambahkan saat terbit.

Semua laporan, peringatan, dan tombol persetujuan masuk ke satu bot Telegram.

## Kenapa ada bagian yang tetap lewat satu ketukan

| Bagian | Otomatis penuh? | Alasan |
|---|---|---|
| Konten harian (artikel, thread, video) | Ya | Posting konten sendiri lewat API resmi diizinkan |
| Balas mention / reply ke akun kita | Ya | Mereka yang memulai percakapan |
| Balas orang asing hasil pencarian | Tidak, perlu tap "Kirim" di Telegram | Aturan otomasi X melarang balasan otomatis ke orang yang tidak berinteraksi dengan akun kita; risikonya akun dibatasi atau di-suspend |
| Login | Sekali saja, lewat OAuth resmi | Setelah itu token diperbarui otomatis. Password tidak disimpan, dan login lewat browser otomatis memicu deteksi bot |

## Brand

Video memakai identitas resmi Rutinvestasi: logo, ungu `#6D3BD6`, emas `#F4B63F`, gradien ungu dari
ikon resmi, dan font Poppins. Warna dan logo diambil otomatis dari `rutinvestasi.com/api/v1/config`
(sumber yang sama dengan web dan aplikasi), font dari Google Fonts, lalu disimpan di `data/brand/`.
Cek dengan `rmkt brand`.

## Pilih penyedia AI

Paling mudah lewat dashboard: menu **Pengaturan → AI** (penyedia, endpoint, API key, model, dan
tombol **Tes koneksi**). Nilai dari dashboard disimpan di database lokal, menimpa `.env`, dan langsung
berlaku tanpa restart. Bisa juga diatur di `.env`, tidak harus Claude:

- `LLM_PROVIDER=anthropic`: Claude API.
- `LLM_PROVIDER=openai_compatible` + `LLM_BASE_URL`: OpenAI, Gemini, DeepSeek, Groq, OpenRouter,
  atau model lokal (Ollama). Contoh URL ada di `.env.example`.

## Yang perlu disiapkan

1. **Server Linux** (VPS 1 vCPU / 1 GB RAM cukup) dengan Python 3.11+ dan `ffmpeg`.
2. **Bot Telegram:** buat lewat @BotFather, ambil token, lalu ambil chat id kamu.
3. **X Developer App** (developer.x.com): aktifkan OAuth 2.0, tipe *Web App / confidential*,
   izin *Read and write*, callback `<DASHBOARD_PUBLIC_URL>/oauth/x/callback`. Posting butuh paket yang mengizinkan write;
   lead hunter pencarian butuh paket dengan endpoint search (berbayar).
4. **TikTok Developer App** (developers.tiktok.com): produk *Content Posting API* + *Login Kit*,
   scope `video.publish`. **Sebelum lolos audit TikTok, video hanya bisa terbit privat (SELF_ONLY).**
   Default `TIKTOK_PRIVACY_LEVEL=PUBLIC_TO_EVERYONE`: selama belum lolos audit, video otomatis terbit
   privat; setelah audit disetujui langsung publik tanpa ubah pengaturan.
5. **Threads** (opsional, developers.facebook.com): app dengan use case *Access the Threads API*,
   izin `threads_basic`, `threads_content_publish`, `threads_manage_replies`, redirect
   `<DASHBOARD_PUBLIC_URL>/oauth/threads/callback` (wajib https).
6. **Facebook Page + Instagram** (opsional, developers.facebook.com): app tipe *Business* dengan
   Facebook Login for Business, izin `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`,
   `instagram_basic`, `instagram_content_publish`, `business_management`, redirect `<DASHBOARD_PUBLIC_URL>/oauth/meta/callback`.
   Instagram harus akun profesional (Bisnis/Kreator) yang ditautkan ke Page. Selama app dalam mode
   Development, hanya akun yang punya peran di app yang bisa login; untuk produksi ajukan App Review.
7. **YouTube** (opsional, console.cloud.google.com): aktifkan *YouTube Data API v3*, buat OAuth client
   tipe *Web application* dengan redirect `<DASHBOARD_PUBLIC_URL>/oauth/youtube/callback`. Sejak 2 November 2026
   video dari project yang belum diaudit tidak lagi dikunci privat; default `YOUTUBE_PRIVACY_STATUS=public`
   sehingga setelah lolos langsung publik.
8. **API key AI** sesuai penyedia yang dipilih.
   **Opsional:** `PIXABAY_API_KEY` gratis dari https://pixabay.com/api/docs/ untuk foto di gambar konten.
9. **Bluesky** (opsional, gratis, tanpa daftar app): di dashboard kartu Akun terhubung klik Login di
   baris Bluesky, isi handle, lalu login di halaman resmi Bluesky (OAuth AT Protocol). Di server,
   `DASHBOARD_PUBLIC_URL` harus https karena Bluesky mengambil `/oauth/bluesky/client-metadata.json`;
   di komputer lokal (`http://localhost:<port>`) dipakai mode loopback untuk percobaan.
10. **Endpoint artikel di rutinvestasi.com** (repo web, belum ada): sampai dibuat, artikel disimpan
   sebagai Markdown di `output/articles/`. Kontraknya ada di `src/rmkt/publish/website.py`.

Catatan suara video: `edge-tts` memakai layanan suara Microsoft Edge yang tidak resmi dan gratis.
Bila suatu saat berhenti bekerja, ganti fungsi `_tts` di `src/rmkt/video/render.py` dengan TTS
berbayar (mis. Google Cloud Text-to-Speech).

## Menjalankan di komputer lokal (Windows)

Untuk mencoba dulu sebelum pasang di server. Butuh Python 3.11+, Node.js 20+, Git, dan ffmpeg:

```powershell
winget install Python.Python.3.12 OpenJS.NodeJS.LTS Git.Git Gyan.FFmpeg
```

Tutup lalu buka lagi PowerShell, kemudian:

```powershell
git clone https://github.com/abahaliem/rutinvestasi-marketing.git
cd rutinvestasi-marketing
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
copy .env.example .env
```

Isi `.env` (minimal `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL`, dan `DASHBOARD_TOKEN`). Untuk uji coba,
set `CONTENT_AUTO_PUBLISH=false` supaya tidak ada yang terbit tanpa persetujuan. Lalu:

```powershell
cd dashboard; npm ci; npm run build; cd ..
rmkt brand
rmkt generate
rmkt status
rmkt dashboard
```

Buka http://127.0.0.1:8081 dan masuk dengan `DASHBOARD_TOKEN`. Video hasil uji ada di `output\videos\`,
artikel di `output\articles\`. Untuk menjalankan semua jadwal: `rmkt run` (biarkan jendela terbuka).

## Pemasangan di server

```bash
sudo apt-get install -y python3-venv ffmpeg fonts-dejavu-core
sudo useradd -r -m -d /opt/rutinvestasi-marketing rmkt
sudo -u rmkt git clone git@github.com:abahaliem/rutinvestasi-marketing.git /opt/rutinvestasi-marketing
cd /opt/rutinvestasi-marketing
sudo -u rmkt python3 -m venv .venv
sudo -u rmkt .venv/bin/pip install -e .
sudo -u rmkt cp .env.example .env && sudo chmod 600 .env   # lalu isi nilainya
sudo -u rmkt mkdir -p data output
```

Login sekali ke tiap platform. Cara termudah: buka dashboard, kartu **Akun terhubung**, klik
**Login** di platform yang diinginkan, login di halaman resmi platform, lalu kamu otomatis kembali
ke dashboard dengan status **Terhubung**. Isi `DASHBOARD_PUBLIC_URL` dan daftarkan
`<DASHBOARD_PUBLIC_URL>/oauth/<x|tiktok|threads|meta|youtube>/callback` di app tiap platform.

Tanpa dashboard, login lewat terminal (tempel URL hasil redirect):

```bash
sudo -u rmkt .venv/bin/rmkt auth x
sudo -u rmkt .venv/bin/rmkt auth tiktok
# opsional:
sudo -u rmkt .venv/bin/rmkt auth threads
sudo -u rmkt .venv/bin/rmkt auth meta      # Facebook Page + Instagram sekaligus
sudo -u rmkt .venv/bin/rmkt auth youtube
```

Coba satu putaran secara manual dulu:

```bash
sudo -u rmkt .venv/bin/rmkt generate
sudo -u rmkt .venv/bin/rmkt status
```

Jalankan permanen:

```bash
sudo cp deploy/rmkt.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now rmkt
journalctl -u rmkt -f
```

## Dashboard (Vue 3)

Dashboard web untuk memantau dan mengendalikan mesin ini:

- **Ringkasan:** jumlah konten terbit, konten yang perlu dicek, lead menunggu, balasan hari ini,
  grafik konten terbit 14 hari, status login X, TikTok, Threads, Instagram, Facebook, dan YouTube,
  serta tombol untuk menjalankan job sekarang.
- **Konten:** daftar semua konten dengan filter. Klik satu baris untuk melihat dan mengedit artikel,
  thread X, atau skrip TikTok (dengan pratinjau video). Setiap simpan diperiksa ulang oleh pemeriksa
  otomatis. Ada tombol Setujui, Terbitkan sekarang, dan Buang.
- **Performa:** metrik per kanal dan per postingan, peringkat topik paling direspons, status
  umpan balik ke AI, dan tombol **Perbarui metrik**.
- **Lead:** draft balasan bisa diedit lalu dikirim atau dilewati.
- **Pengaturan:** nilai `.env` yang tidak rahasia dan warna brand.

Pemasangan di server (butuh Node.js 20+ untuk build):

```bash
cd /opt/rutinvestasi-marketing/dashboard
sudo -u rmkt npm ci
sudo -u rmkt npm run build
```

Isi `DASHBOARD_TOKEN` di `.env` (buat dengan `openssl rand -hex 32`), lalu:

```bash
sudo cp deploy/rmkt-dashboard.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now rmkt-dashboard
```

Dashboard mendengar di `127.0.0.1:8081`. Buka ke internet hanya lewat reverse proxy HTTPS. Login
memakai `DASHBOARD_TOKEN`.

Produksi berjalan di `https://mkt.rutinvestasi.com`, satu server dengan web utama tapi folder,
user (`rmkt`, tanpa shell login), dan site Nginx terpisah. Service dibatasi memori dan diperketat
systemd supaya tidak mengganggu web utama. Nginx (rate limit, header keamanan, CSP, `.env`
tidak pernah disajikan) dengan HTTPS dari certbot:

```bash
sudo cp deploy/nginx-rmkt-proxy.conf /etc/nginx/rmkt-proxy.conf
sudo cp deploy/nginx-mkt.conf /etc/nginx/sites-available/mkt
sudo ln -s /etc/nginx/sites-available/mkt /etc/nginx/sites-enabled/mkt
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d mkt.rutinvestasi.com --redirect
```

Lalu tambahkan `add_header Strict-Transport-Security "max-age=31536000" always;` di blok 443.
fail2ban memblokir IP yang berulang kali salah token (401/403) atau kena batas laju (429):

```bash
sudo cp deploy/fail2ban-rmkt-dashboard.conf /etc/fail2ban/filter.d/rmkt-dashboard.conf
printf '[rmkt-dashboard]\nenabled = true\nport = http,https\nfilter = rmkt-dashboard\nlogpath = /var/log/nginx/mkt.access.log\nmaxretry = 10\nfindtime = 10m\nbantime = 1h\n' \
  | sudo tee /etc/fail2ban/jail.d/rmkt-dashboard.conf
sudo fail2ban-client reload
```

Untuk alternatif Caddy lihat `deploy/Caddyfile.example`.

Pengembangan lokal: jalankan `rmkt dashboard`, lalu `npm run dev` di folder `dashboard/`
(Vite mem-proxy `/api` ke port 8081).

## Coba ulang dan cadangan

- Bila pembuatan konten gagal (mis. AI sedang mati), dicoba lagi 20, 45, dan 75 menit kemudian selama
  masih sebelum jam terbit artikel. Telegram hanya dikabari bila percobaan terakhir juga gagal.
- Tiap 03:00 WIB database dan kunci Bluesky dicadangkan ke `data/backups/YYYY-MM-DD/` (7 cadangan terakhir).
  Cadangan ada di server yang sama, jadi tidak melindungi dari kerusakan disk.

Memulihkan database (ganti tanggalnya):

```bash
sudo systemctl stop rmkt rmkt-dashboard
sudo -u rmkt cp /opt/rutinvestasi-marketing/data/backups/2026-12-31/rmkt.db /opt/rutinvestasi-marketing/data/rmkt.db
sudo systemctl start rmkt rmkt-dashboard
```

## Perintah

| Perintah | Fungsi |
|---|---|
| `rmkt run` | Jalankan semua jadwal (dipakai systemd) |
| `rmkt auth x\|tiktok\|threads\|meta\|youtube` | Login OAuth sekali (`meta` = Facebook Page + Instagram) |
| `rmkt generate [--day YYYY-MM-DD]` | Buat konten sekarang |
| `rmkt publish [--day ...]` | Terbitkan konten berstatus approved |
| `rmkt status [--day ...]` | Lihat status konten |
| `rmkt dashboard [--host --port]` | Jalankan dashboard web + API |
| `rmkt brand` | Unduh dan cek aset brand |
| `rmkt musik` | Unduh lagu latar video (FreePD, CC0 tanpa kredit) ke `data/music/` |
| `rmkt foto` | Unduh foto latar video yang sudah diperiksa (Pixabay) ke `data/photos/` |
| `rmkt video [--day ...]` | Render ulang video |
| `rmkt scan mentions\|search` | Jalankan lead hunter sekali |

## Pengembangan

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
```

Topik edukasi ada di `src/rmkt/content/topics.py`, aturan pemeriksaan di `src/rmkt/guardrails.py`,
kata kunci pencarian lead di `src/rmkt/leads/hunter.py`.
