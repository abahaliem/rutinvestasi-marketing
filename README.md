# rutinvestasi-marketing

Mesin pemasaran otomatis Rutinvestasi. Berjalan terus di server dan setiap hari:

1. **05:30 WIB:** memilih satu topik edukasi, membaca berita pasar (RSS), lalu AI membuat
   - artikel SEO untuk rutinvestasi.com,
   - thread X,
   - skrip video TikTok yang langsung dirender menjadi video vertikal bersuara.
2. **Pemeriksaan otomatis:** format Rupiah penuh, tanpa "net worth", tanpa ajakan beli/jual atau
   janji untung, panjang post X, dan disclaimer. Konten yang gagal tidak terbit dan dikirim ke Telegram.
3. **19:00 WIB:** konten yang lolos terbit otomatis ke X, TikTok, dan website.
4. **Setiap 15 menit:** membaca mention @akun X dan membalas otomatis dengan bahasa natural.
5. **Setiap 2 jam (opsional):** mencari orang yang mengeluh soal mencatat investasi, menilai dengan AI,
   dan mengirim draft balasan ke Telegram dengan tombol **Kirim / Lewati**.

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

Diatur di `.env`, tidak harus Claude:

- `LLM_PROVIDER=anthropic`: Claude API.
- `LLM_PROVIDER=openai_compatible` + `LLM_BASE_URL`: OpenAI, Gemini, DeepSeek, Groq, OpenRouter,
  atau model lokal (Ollama). Contoh URL ada di `.env.example`.

## Yang perlu disiapkan

1. **Server Linux** (VPS 1 vCPU / 1 GB RAM cukup) dengan Python 3.11+ dan `ffmpeg`.
2. **Bot Telegram:** buat lewat @BotFather, ambil token, lalu ambil chat id kamu.
3. **X Developer App** (developer.x.com): aktifkan OAuth 2.0, tipe *Web App / confidential*,
   izin *Read and write*, callback `X_REDIRECT_URI`. Posting butuh paket yang mengizinkan write;
   lead hunter pencarian butuh paket dengan endpoint search (berbayar).
4. **TikTok Developer App** (developers.tiktok.com): produk *Content Posting API* + *Login Kit*,
   scope `video.publish`. **Sebelum lolos audit TikTok, video hanya bisa terbit privat (SELF_ONLY).**
   Ajukan audit setelah app berjalan; setelah disetujui, ubah `TIKTOK_PRIVACY_LEVEL=PUBLIC_TO_EVERYONE`.
5. **API key AI** sesuai penyedia yang dipilih.
6. **Endpoint artikel di rutinvestasi.com** (repo web, belum ada): sampai dibuat, artikel disimpan
   sebagai Markdown di `output/articles/`. Kontraknya ada di `src/rmkt/publish/website.py`.

Catatan suara video: `edge-tts` memakai layanan suara Microsoft Edge yang tidak resmi dan gratis.
Bila suatu saat berhenti bekerja, ganti fungsi `_tts` di `src/rmkt/video/render.py` dengan TTS
berbayar (mis. Google Cloud Text-to-Speech).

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

Login sekali ke tiap platform (ikuti petunjuk di layar):

```bash
sudo -u rmkt .venv/bin/rmkt auth x
sudo -u rmkt .venv/bin/rmkt auth tiktok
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

## Perintah

| Perintah | Fungsi |
|---|---|
| `rmkt run` | Jalankan semua jadwal (dipakai systemd) |
| `rmkt auth x\|tiktok` | Login OAuth sekali |
| `rmkt generate [--day YYYY-MM-DD]` | Buat konten sekarang |
| `rmkt publish [--day ...]` | Terbitkan konten berstatus approved |
| `rmkt status [--day ...]` | Lihat status konten |
| `rmkt brand` | Unduh dan cek aset brand |
| `rmkt video [--day ...]` | Render ulang video |
| `rmkt scan mentions\|search` | Jalankan lead hunter sekali |

## Pengembangan

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
```

Topik edukasi ada di `src/rmkt/content/topics.py`, aturan pemeriksaan di `src/rmkt/guardrails.py`,
kata kunci pencarian lead di `src/rmkt/leads/hunter.py`.
