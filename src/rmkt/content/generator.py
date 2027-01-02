"""Satu topik per hari -> artikel SEO, thread X, thread Threads, skrip video, dan teks per platform.

Semua dibuat dalam SATU panggilan AI. Video dirender sekali dari skrip TikTok lalu dipakai
bersama Instagram Reels, Facebook Page, dan YouTube Shorts; yang berbeda per platform adalah
teksnya (caption, hashtag, judul). AI hanya menulis bagian untuk sosmed yang sudah login (lihat
`active_channels`); artikel website selalu dibuat."""
from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import date, timedelta

import json
import re

from pydantic import BaseModel, Field, create_model

from .. import guardrails, llm
from ..config import get_settings
from ..db import DB
from ..video import mood as video_mood
from ..video.mood import Mood
from ..video.photos import Theme
from . import editor, news, seo, seo_plan, topics, trends

log = logging.getLogger(__name__)


class Article(BaseModel):
    focus_keyword: str = Field(description="Satu kata kunci utama 3-6 kata yang dicari orang di Google, "
                                           "huruf kecil, belum pernah dipakai artikel lain")
    title: str = Field(description="Judul artikel, maks 65 karakter, memuat kata kunci utama persis")
    slug: str = Field(description="slug-huruf-kecil-pakai-strip, maks 120 karakter, memuat kata kunci utama")
    meta_description: str = Field(description="Meta description 140-160 karakter, memuat kata kunci utama")
    keywords: list[str] = Field(description="3-6 kata kunci SEO bahasa Indonesia, yang pertama kata kunci utama")
    markdown: str = Field(description="Isi artikel Markdown 900-1100 kata, pakai H2/H3, tanpa H1, "
                                      "dengan bagian FAQ dan 1-3 link internal")


class Scene(BaseModel):
    narration: str = Field(description="Kalimat yang diucapkan pengisi suara, 1-2 kalimat pendek")
    on_screen_text: str = Field(description="Teks besar di layar, maks 6 kata, melengkapi narasi (bukan salinan)")
    photo_theme: Theme = Field(default="uang", description="Tema foto latar yang paling cocok dengan narasi, "
                                                          "usahakan berbeda tiap adegan")


class TikTokScript(BaseModel):
    mood: Mood = Field(default=video_mood.DEFAULT, description=(
        "Suasana video, menentukan musik dan gaya suara. serius: risiko, kerugian, penipuan, utang. "
        "semangat: ajakan mulai, target, kebiasaan baru. tenang: penjelasan, menabung, dana darurat"))
    hook: str = Field(description="Satu kalimat pembuka maks 10 kata yang bikin berhenti scroll")
    scenes: list[Scene] = Field(description="4-6 adegan. Hook + semua narasi maks 85 kata supaya di bawah 55 detik; "
                                            "angka Rupiah panjang dibacakan, jadi pakai maks 3 nominal")
    caption: str = Field(description="Caption TikTok maks 150 karakter")
    hashtags: list[str] = Field(description="4-6 hashtag tanpa tanda #")


class VideoCopy(BaseModel):
    caption: str = Field(description="Caption pendamping gambar atau video hari ini, gaya khas platform ini")
    hashtags: list[str] = Field(description="Hashtag tanpa tanda #")


class YouTubeCopy(BaseModel):
    title: str = Field(description="Judul YouTube Shorts maks 90 karakter, memuat kata kunci yang dicari orang")
    description: str = Field(description="Deskripsi 2-4 kalimat, kata kunci di kalimat pertama")
    hashtags: list[str] = Field(description="3-5 hashtag tanpa tanda #")


class ImageBrief(BaseModel):
    photo_query: str = Field(description="Kata kunci foto stok dalam bahasa Inggris, 2-5 kata, menggambarkan "
                                         "suasana keresahan atau topiknya (mis. 'tired woman counting bills'). "
                                         "Tanpa logo, merek, atau teks")
    headline: str = Field(description="Teks besar di gambar, maks 9 kata, keresahan atau hook yang sama "
                                      "dengan pembuka thread")
    highlight: str = Field(description="Sorotan pendek maks 5 kata (mis. angka kunci atau label topik); "
                                       "kosongkan bila tidak perlu")
    alt_text: str = Field(description="Deskripsi gambar untuk pembaca layar, 1 kalimat bahasa Indonesia")


class ContentPack(BaseModel):
    image: ImageBrief
    article: Article
    x_thread: list[str] = Field(description="Thread X 5-8 post, tiap post maks 260 karakter")
    threads: list[str] = Field(description="Isi Threads: satu postingan atau thread 3-6 post sesuai format "
                                           "Threads hari ini, tiap post maks 450 karakter, "
                                           "lebih santai dan mengajak diskusi, bukan salinan thread X")
    tiktok: TikTokScript
    instagram: VideoCopy = Field(description="Instagram: caption 2-4 kalimat + ajakan simpan/bagikan, 8-12 hashtag")
    facebook: VideoCopy = Field(description="Page: caption 3-5 kalimat bercerita + pertanyaan ke pembaca, "
                                            "1-3 hashtag")
    youtube: YouTubeCopy


class FullPack(ContentPack):
    """Paket harian + gambar pagi dan video siang, ditulis di panggilan AI yang sama supaya hemat token."""
    instagram_pagi: VideoCopy = Field(description="Instagram untuk gambar harian (pagi), topik hari ini: 2-3 kalimat "
                                                  "dengan pembuka dan sudut yang berbeda dari caption `instagram`, "
                                                  "8-12 hashtag")
    facebook_pagi: VideoCopy = Field(description="Page untuk gambar harian (pagi), topik hari ini: 2-4 kalimat dengan "
                                                 "pembuka dan pertanyaan yang berbeda dari caption `facebook`, 1-3 hashtag")
    video_siang: TikTokScript
    instagram_siang: VideoCopy = Field(description="Instagram untuk video siang: caption 2-3 kalimat, 8-12 hashtag")
    facebook_siang: VideoCopy = Field(description="Page untuk video siang: caption 2-4 kalimat + pertanyaan, 1-3 hashtag")


PACK_FIELDS = FullPack.model_fields


SYSTEM = f"""Kamu adalah penulis konten edukasi keuangan untuk Rutinvestasi, aplikasi pencatat
investasi (saham, reksa dana, obligasi, emas, deposito) yang membantu orang melihat nilai aset
totalnya di satu tempat. Situs: {{site}}.

Tujuan tahap ini: menumbuhkan pengikut organik lewat edukasi yang benar-benar berguna. Bukan iklan.

Gaya bahasa: tulis seperti orang sungguhan ngobrol, bukan seperti brosur atau AI.
- Mulai dari keresahan yang sering dirasakan pembaca, seperti curhat: gaji habis entah ke mana,
  bingung investasinya untung atau rugi, takut salah langkah, capek buka banyak aplikasi, merasa
  tertinggal dari teman. Tulis keresahan itu dengan jujur dan spesifik sampai pembaca merasa
  "ini gue banget", baru setelah itu masuk ke penjelasan dan jalan keluarnya.
- Bahasa Indonesia sehari-hari yang hangat, menyapa "kamu". Boleh kata santai yang wajar
  (nggak, banget, sih, kok, ya), tapi tetap enak dibaca semua umur dan tanpa singkatan alay.
- Kalimat pendek, ritme bervariasi, seperti orang bicara. Boleh kalimat tidak lengkap bila wajar.
- Hindari gaya kaku dan klise AI: "Di era digital ini", "Mari kita bahas", "Kesimpulannya",
  "Penting untuk diingat", "Tidak dapat dipungkiri", "Yuk simak", pembuka "Halo sobat",
  daftar berpoin di setiap jawaban, dan tanda seru berlebihan. Emoji seperlunya (0-2 per post).
- Jelaskan istilah teknis dengan contoh sehari-hari. Tidak menggurui, tidak menghakimi.
- Seperti teman yang paham keuangan dan pernah ada di posisi yang sama, bukan sales.
- Jujur soal siapa yang bicara: ini akun resmi Rutinvestasi. Curhat ditulis sebagai keresahan
  yang umum ("Pernah nggak sih kamu...", "Banyak orang merasa..."), BUKAN sebagai kisah
  pribadi palsu seorang pengguna. Jangan mengarang testimoni, nama orang, atau pengalaman
  "aku/saya pakai Rutinvestasi".
- Rutinvestasi baru mulai, jadi konten murni edukasi. Jangan menulis seolah ada pembaca atau
  pengguna yang bercerita, bertanya, atau curhat ke kami, dan jangan menyebut jumlah pengguna.

Aturan wajib (konten yang melanggar akan ditolak sistem):
- Rupiah selalu ditulis penuh dengan format "Rp. 1.234.567". Jangan pernah menulis rb, ribu, jt, juta,
  M, miliar, atau k untuk nominal. Contoh benar: "Rp. 10.000.000", bukan "10 juta".
- Pakai istilah "nilai aset", jangan "net worth".
- Ini edukasi, bukan nasihat investasi. Jangan menyebut kode saham atau produk tertentu sebagai
  sesuatu yang perlu dibeli/dijual. Jangan menjanjikan keuntungan. Jangan memakai kata "pasti untung",
  "dijamin", "auto cuan", "tanpa risiko", "bebas risiko", "anti rugi", "target harga", juga dalam kalimat
  yang menyangkalnya.
- Jangan membahas dugaan pelanggaran perusahaan, emiten, atau orang tertentu, dan jangan menyebut namanya
  dalam konteks itu. Jelaskan pelajarannya secara umum.
- Angka dan fakta pasar hanya dari berita yang diberikan, dan sebutkan sumbernya. Jika tidak yakin,
  jangan tulis angkanya.
- Sebut Rutinvestasi paling banyak satu kali per format, secara wajar (misalnya sebagai cara mencatat),
  di bagian akhir.

Format:
- Artikel: paragraf pembuka (tanpa subjudul di atasnya) menyebut keresahan pembaca dalam satu kalimat pertama,
  lalu langsung memberi jawaban intinya. Bila ada rencana SEO, ikuti kata kunci, urutan bagian, dan panjangnya.
- Isi artikel harus konkret: langkah yang bisa langsung dilakukan, rumus, nama menu atau dokumen, minimal satu
  tabel Markdown, dan satu contoh hitungan ("Contoh: Rp. 500.000 x 12 = Rp. 6.000.000"). Periksa lagi hasil
  hitungannya. Daftar ditulis satu butir per baris, bukan ditumpuk dalam satu paragraf. Buang kalimat umum yang bisa ditulis di artikel mana pun. Tiap bagian menambah hal baru.
  Diakhiri paragraf disclaimer persis seperti ini: "{guardrails.DISCLAIMER}"
- SEO artikel (dicek otomatis):
  - Pilih satu kata kunci utama (focus_keyword) yang benar-benar diketik orang di Google.
    Tulis persis (huruf besar/kecil bebas) di judul, paragraf pertama, dan minimal satu subjudul H2.
    Jangan diulang-ulang berlebihan; sisanya pakai variasi kata yang wajar.
  - Panjang 900-1100 kata. Jawab inti pertanyaan pembaca di 2-3 kalimat pertama, lalu jangan
    mengulang isi pembuka di bagian lain. Subjudul H2/H3 yang menjawab pertanyaan pembaca.
  - Paragraf maksimal 60 kata (enak dibaca di HP). Pecah paragraf yang lebih panjang.
  - Sebelum disclaimer, tambahkan H2 "Pertanyaan yang sering muncul" berisi 3-4 pertanyaan
    sebagai H3 (diakhiri tanda tanya), masing-masing dijawab 1-3 kalimat.
  - Sisipkan 1-3 link internal Markdown ke halaman rutinvestasi.com dari daftar yang diberikan,
    di kalimat yang relevan. Jangan membuat URL lain di rutinvestasi.com. Bila ada artikel yang
    sudah terbit, tautkan minimal 1 yang paling terkait.
  - Teks link (anchor) harus deskriptif, misalnya "kalkulator investasi rutin", bukan "di sini".
  - Topik uang dinilai ketat oleh Google (YMYL): tautkan minimal 1 sumber resmi dari daftar yang
    diberikan (OJK, LPS, BEI, KSEI, DJPPR, BI), pakai URL persis. Jangan menautkan situs lain,
    kecuali URL berita yang diberikan untuk artikel dari berita (wajib ditautkan minimal 1).
  - Fakta harus spesifik dan bisa dicek, jangan generalisasi kabur. Contoh: "SBN dijamin negara,
    deposito dijamin LPS sampai batas tertentu", bukan "semua instrumen selain yang dijamin
    pemerintah punya risiko".
  - Daftar keywords meniru kata yang diketik orang di Google (misalnya "investasi modal kecil
    untuk pemula", "cara mulai investasi dengan uang sedikit"). Jangan memasukkan nominal ke
    keywords; nominal di isi artikel tetap ditulis "Rp. 1.234.567".
  - Gaya santai tetap, tapi pakai "tidak" di sebagian besar kalimat. "nggak" boleh sesekali untuk
    kesan ngobrol, maksimal 5 kali per artikel, supaya tetap terasa kredibel untuk topik uang.
- Thread X: post pertama adalah keresahan yang bikin orang berhenti scroll. Post terakhir mengajak follow untuk edukasi harian
  dan boleh menyertakan {{site}}. Tanpa hashtag berlebihan (maks 1 per post).
- Threads: bukan salinan thread X. Lebih santai dan personal, boleh lebih panjang per post,
  akhiri dengan pertanyaan yang mengajak orang membalas. Ikuti "Format Threads hari ini" di
  permintaan. Tanpa hashtag (topik dipasang otomatis).
- TikTok: hook kuat, satu ide per adegan, kalimat narasi pendek, ditutup ajakan follow. Nominal selalu angka
  penuh; jangan menulis "ratusan juta" atau sejenisnya. Contoh hitungan harus menyebut hasil akhirnya.
- Gambar: satu gambar dipakai bersama artikel, thread X, Threads, Instagram, dan Facebook. Tulis judul gambar
  dari keresahan yang sama dengan pembuka thread, dan kata kunci foto yang menggambarkan suasananya.
- Instagram, Facebook Page, dan YouTube: tulis teks pendamping khusus sesuai kebiasaan penggunanya.
  Caption harus bisa dipahami sendiri; jangan menulis "di video ini":
  - Instagram: caption ringkas, ajak simpan/bagikan, hashtag lebih banyak (8-12).
  - Facebook: caption bercerita yang lebih panjang, tutup dengan pertanyaan, hashtag sedikit (1-3).
  - YouTube: judul yang dicari orang (SEO), deskripsi dengan kata kunci di awal, 3-5 hashtag.
"""


def _system() -> str:
    return SYSTEM.replace("{site}", get_settings().site_url)


PART_LABEL = {"image": "gambar", "article": "artikel", "x_thread": "thread X", "threads": "thread Threads",
              "tiktok": "skrip video", "instagram": "caption Instagram", "facebook": "caption Facebook",
              "youtube": "judul dan deskripsi YouTube", "instagram_pagi": "caption Instagram pagi",
              "facebook_pagi": "caption Facebook pagi", "video_siang": "skrip video siang",
              "instagram_siang": "caption Instagram siang", "facebook_siang": "caption Facebook siang"}


def build_prompt(pillar: str, topic: str, headlines: str, insight: str = "", seo_context: str = "",
                 parts: list[str] | None = None, threads: str = "", noon: str = "") -> str:
    return (
        f"Pilar konten: {pillar}\nTopik hari ini: {topic}\n\n"
        f"Berita pasar terbaru (opsional, kaitkan hanya bila relevan dengan topik):\n{headlines}\n\n"
        + (f"{insight}\n\n" if insight else "")
        + (f"{seo_context}\n\n" if seo_context else "")
        + (f"{threads}\n\n" if threads else "")
        + (f"Topik video siang: {noon}\nBagian {', '.join(VIDEO_NOON)} (yang diminta) HANYA membahas topik video "
           "siang itu: hook, contoh, dan angkanya sendiri, tidak mengulang atau menyebut topik hari ini, artikel, "
           "maupun berita di atas. Semua bagian lain tetap membahas topik hari ini.\n\n" if noon else "")
        + "Buat satu paket konten untuk topik ini, HANYA berisi: "
        + ", ".join(PART_LABEL[p] for p in (parts or list(ContentPack.model_fields))) + "."
    )


BASE_CHANNELS = ("article", "x_thread", "tiktok")
VIDEO_CHANNELS = ("instagram", "facebook", "youtube")
VIDEO_ONLY_CHANNELS = ("tiktok", "youtube")
EXTRA_CHANNELS = ("threads", *VIDEO_CHANNELS)
CHANNELS = BASE_CHANNELS + EXTRA_CHANNELS
# Postingan pendek tambahan di Threads. Bukan bagian paket harian: topiknya sendiri, dibuat satu panggilan AI kecil.
THREADS_EXTRA = ("threads_pagi", "threads_siang")
THREADS_CHANNELS = ("threads", *THREADS_EXTRA)
# Video siang di Instagram dan Facebook. Skripnya hanya dirender, tidak diterbitkan sendiri.
NOON_SCRIPT = "video_siang"
NOON_CHANNELS = ("instagram_siang", "facebook_siang")
VIDEO_NOON = (NOON_SCRIPT, *NOON_CHANNELS)
# Gambar harian di Instagram dan Facebook pagi hari, karena postingan malamnya video.
MORNING_CHANNELS = ("instagram_pagi", "facebook_pagi")
ALL_CHANNELS = CHANNELS + THREADS_EXTRA + MORNING_CHANNELS + VIDEO_NOON
# Kanal yang menyertakan gambar harian saat terbit.
IMAGE_CHANNELS = ("article", "x_thread", "threads", "instagram", "facebook", *MORNING_CHANNELS)
THREADS_LIMIT = 500
# Kanal -> akun yang harus login. Artikel ke website tidak butuh login sosmed.
CHANNEL_PLATFORM = {"x_thread": "x", "tiktok": "tiktok", "threads": "threads",
                    "instagram": "instagram", "facebook": "facebook", "youtube": "youtube",
                    "instagram_siang": "instagram", "facebook_siang": "facebook",
                    "instagram_pagi": "instagram", "facebook_pagi": "facebook",
                    **{ch: "threads" for ch in THREADS_EXTRA}}


def active_channels(db: DB) -> list[str]:
    """Kanal yang disimpan hari ini: artikel + sosmed yang sudah login.

    Video aktif (VIDEO_ENABLED): skrip TikTok juga disimpan bila Instagram/Facebook/YouTube login, karena
    videonya dirender dari skrip itu. Video mati: kanal yang hanya menerima video dilewati.
    """
    logged = {ch for ch, platform in CHANNEL_PLATFORM.items() if db.load_token(platform)}
    if not get_settings().video_enabled:
        logged -= set(VIDEO_ONLY_CHANNELS)
    elif logged & set(VIDEO_CHANNELS):
        logged.add("tiktok")
    return [ch for ch in CHANNELS if ch == "article" or ch in logged]


def noon_channels(db: DB) -> list[str]:
    """Kanal video siang: hanya bila video aktif dan Instagram/Facebook login."""
    if not get_settings().video_enabled:
        return []
    logged = [ch for ch in NOON_CHANNELS if db.load_token(CHANNEL_PLATFORM[ch])]
    return [NOON_SCRIPT, *logged] if logged else []


def morning_channels(db: DB) -> list[str]:
    """Kanal gambar pagi. Tanpa video, gambar harian sudah menjadi postingan malam."""
    if not get_settings().video_enabled:
        return []
    return [ch for ch in MORNING_CHANNELS if db.load_token(CHANNEL_PLATFORM[ch])]


def noon_topic(day: date, main_topic: str) -> str:
    """Topik video siang dari kalender, digeser empat minggu supaya beda dari postingan pendek Threads."""
    return topics.evergreen_topic(day + timedelta(days=28), {main_topic, topics.evergreen_topic(day, {main_topic})})


YOUTUBE_TITLE_LIMIT = 100
INSTAGRAM_CAPTION_LIMIT = 2200


def video_caption(payload: dict) -> str:
    """Caption + hashtag untuk kanal video (TikTok, Instagram, Facebook, YouTube)."""
    tags = " ".join("#" + h.lstrip("#") for h in payload.get("hashtags", []))
    return (payload["caption"] + " " + tags).strip()


def shorts_title(title: str) -> str:
    """Judul YouTube + penanda #Shorts, tetap dalam batas 100 karakter."""
    title = title.strip()
    if "#shorts" in title.lower():
        return title[:YOUTUBE_TITLE_LIMIT]
    return title[:YOUTUBE_TITLE_LIMIT - 8].rstrip() + " #Shorts"


def derive_payloads(base: dict[str, dict], channels: tuple[str, ...] | list[str]) -> dict[str, dict]:
    """Cadangan: turunkan payload kanal tambahan dari thread X dan TikTok (mis. paket lama)."""
    out: dict[str, dict] = {}
    tt = base["tiktok"]
    for ch in channels:
        if ch == "threads":
            out[ch] = {"posts": list(base["x_thread"]["posts"])}
        elif ch in VIDEO_CHANNELS:
            p = {"caption": tt["caption"], "hashtags": list(tt["hashtags"])}
            if ch == "youtube":
                p["title"] = shorts_title(tt["hook"])
            out[ch] = p
    return out


def seo_history(db: DB, day: str) -> tuple[set[str], set[str]]:
    """(kata kunci utama artikel hari lain, slug artikel yang sudah terbit) untuk cek SEO."""
    used, slugs = set(), set()
    for status, payload in db.article_payloads(exclude_day=day):
        if status == "rejected":
            continue
        if payload.get("focus_keyword", "").strip():
            used.add(payload["focus_keyword"].strip().lower())
        if status == "published" and payload.get("slug"):
            slugs.add(payload["slug"])
    return used, slugs


# Kecepatan bicara suara video pada tempo normal, diukur dari video contoh (kata yang terdengar per detik).
WORDS_PER_SECOND = 1.95
VIDEO_MAX_SECONDS = 55
VIDEO_TOO_LONG = "narasi video terlalu panjang"
_NUMBER = re.compile(r"\d[\d.]*")
_VAGUE_MONEY = re.compile(r"\b(?:belasan|puluhan|ratusan|ribuan|beberapa|se)\s*(?:juta|miliar|milyar|triliun)\b", re.IGNORECASE)


def spoken_words(text: str) -> int:
    """Jumlah kata yang terdengar: "Rp. 72.000.000" dibaca "tujuh puluh dua juta rupiah" (5 kata)."""
    def number(m: re.Match) -> str:
        digits = m.group(0).replace(".", "")
        groups = [digits[max(0, i - 3):i] for i in range(len(digits), 0, -3)]
        words = 0
        for scale, g in enumerate(groups):
            g = g.zfill(3)
            n = 2 * (g[0] != "0") + 2 * (g[1] != "0") + (g[2] != "0" and g[1] != "1")
            words += n + (1 if n and scale else 0)
        return " ".join(["angka"] * max(words, 1)) + " "
    return len(re.findall(r"\w+", _NUMBER.sub(number, text)))


def video_seconds(script: dict) -> float:
    narration = [script["hook"], *(sc["narration"] for sc in script["scenes"])]
    speed = WORDS_PER_SECOND * (1 + video_mood.STYLE[video_mood.of(script)][0] / 100)
    return sum(spoken_words(n) for n in narration) / speed + 0.4 * len(narration)


def check_channel(channel: str, payload: dict, *, used_keywords: Iterable[str] = (),
                  blog_slugs: Iterable[str] = ()) -> list[str]:
    """Periksa satu kanal (dipakai juga saat konten diedit dari dashboard)."""
    if channel in MORNING_CHANNELS + VIDEO_NOON:  # aturan sama dengan kanal malamnya
        channel = "tiktok" if channel == NOON_SCRIPT else channel.removesuffix("_siang").removesuffix("_pagi")
    if channel == "article":
        issues = guardrails.check_content(
            f"{payload['title']}\n{payload['meta_description']}\n{payload['markdown']}")
        if guardrails.DISCLAIMER not in payload["markdown"]:
            issues.append("disclaimer tidak ada di artikel")
        return issues + seo.check_article(payload, get_settings().site_url,
                                          used_keywords=used_keywords, blog_slugs=blog_slugs)
    if channel == "x_thread":
        posts = payload["posts"]
        issues = guardrails.check_content("\n".join(posts)) + guardrails.check_x_posts(posts)
        if not 3 <= len(posts) <= 12:
            issues.append(f"jumlah post thread tidak wajar: {len(posts)}")
        return issues
    if channel == "tiktok":
        scenes = payload["scenes"]
        text = "\n".join([payload["hook"], payload["caption"],
                          *[sc["narration"] + "\n" + sc["on_screen_text"] for sc in scenes]])
        issues = guardrails.check_content(text)
        if not scenes:
            issues.append("skrip tanpa adegan")
        issues += [f"nominal tidak jelas: '{m.group(0)}' (tulis angka penuh atau hilangkan)"
                   for m in _VAGUE_MONEY.finditer(text)]
        if (seconds := video_seconds(payload)) > VIDEO_MAX_SECONDS:
            issues.append(f"{VIDEO_TOO_LONG}: sekitar {seconds:.0f} detik (maks {VIDEO_MAX_SECONDS}); ringkas narasinya")
        return issues
    if channel in THREADS_CHANNELS:
        posts = payload["posts"]
        issues = guardrails.check_content("\n".join(posts))
        for i, p in enumerate(posts, 1):
            if not p.strip():
                issues.append(f"post #{i} kosong")
            elif len(p) > THREADS_LIMIT:
                issues.append(f"post #{i} terlalu panjang ({len(p)} > {THREADS_LIMIT})")
        if not 1 <= len(posts) <= 12:
            issues.append(f"jumlah post thread tidak wajar: {len(posts)}")
        return issues
    if channel in VIDEO_CHANNELS:
        caption = video_caption(payload)
        issues = guardrails.check_content(caption + "\n" + payload.get("title", ""))
        if not payload["caption"].strip():
            issues.append("caption kosong")
        if channel == "instagram" and len(caption) > INSTAGRAM_CAPTION_LIMIT:
            issues.append(f"caption terlalu panjang ({len(caption)} > {INSTAGRAM_CAPTION_LIMIT})")
        if channel == "youtube":
            title = payload.get("title", "")
            if not title.strip():
                issues.append("judul YouTube kosong")
            elif len(title) > YOUTUBE_TITLE_LIMIT:
                issues.append(f"judul YouTube terlalu panjang ({len(title)} > {YOUTUBE_TITLE_LIMIT})")
        return issues
    raise ValueError(channel)


def pack_payloads(pack: BaseModel) -> dict[str, dict]:
    """Payload per kanal. Kunci YouTube memakai `caption` untuk deskripsi (sama dengan kanal video lain)."""
    has = type(pack).model_fields
    out: dict[str, dict] = {}
    if "article" in has:
        out["article"] = pack.article.model_dump()
    if "x_thread" in has:
        out["x_thread"] = {"posts": pack.x_thread}
    if "tiktok" in has:
        out["tiktok"] = pack.tiktok.model_dump()
    if "threads" in has:
        out["threads"] = {"posts": pack.threads}
    if "instagram" in has:
        out["instagram"] = {**pack.instagram.model_dump(),
                            "format": "video" if get_settings().video_enabled else "image"}
    if "facebook" in has:
        out["facebook"] = {**pack.facebook.model_dump(),
                           "format": "video" if get_settings().video_enabled else "image"}
    if "youtube" in has:
        yt = pack.youtube
        out["youtube"] = {"title": shorts_title(yt.title), "caption": yt.description, "hashtags": yt.hashtags}
    for ch in MORNING_CHANNELS:
        if ch in has:
            out[ch] = getattr(pack, ch).model_dump() | {"format": "image"}
    for ch in VIDEO_NOON:
        if ch in has:
            out[ch] = getattr(pack, ch).model_dump() | ({"format": "video"} if ch != NOON_SCRIPT else {})
    return out


def pack_model(channels: list[str] | tuple[str, ...]) -> type[BaseModel]:
    """Skema keluaran AI: gambar + artikel + kanal sosmed yang aktif saja (hemat token)."""
    fields = [f for f in PACK_FIELDS if f in ("image", "article") or f in channels]
    if fields == list(ContentPack.model_fields):
        return ContentPack
    return create_model("ContentPackPart", **{f: (PACK_FIELDS[f].annotation, PACK_FIELDS[f]) for f in fields})


def payloads_with_sources(pack: BaseModel, source_urls: Iterable[str] = ()) -> dict[str, dict]:
    """Payload per kanal; artikel dari berita menyimpan URL beritanya (dicek SEO, juga saat diedit)."""
    out = pack_payloads(pack)
    urls = list(source_urls)
    if urls and "article" in out:
        out["article"]["source_urls"] = urls
    return out


def check_pack(pack: BaseModel, channels: tuple[str, ...] | list[str] = CHANNELS, *,
               used_keywords: Iterable[str] = (), blog_slugs: Iterable[str] = (),
               source_urls: Iterable[str] = ()) -> dict[str, list[str]]:
    """Periksa hanya kanal yang akan disimpan, supaya kanal yang belum login tidak memicu ulang AI."""
    issues = {ch: check_channel(ch, p, used_keywords=used_keywords, blog_slugs=blog_slugs)
              for ch, p in payloads_with_sources(pack, source_urls).items() if ch in channels}
    # Teks di gambar ikut diperiksa; masalahnya ditempel ke artikel (gambar dipakai bersama).
    img = pack.image
    img_issues = guardrails.check_content(f"{img.headline}\n{img.highlight}\n{img.alt_text}")
    if not img.headline.strip():
        img_issues.append("judul gambar kosong")
    issues["article"] = issues.get("article", []) + [IMAGE_ISSUE + i for i in img_issues]
    return issues


def blocking_issues(issues: list[str]) -> list[str]:
    """Masalah yang menahan penerbitan. Kekurangan SEO kecil dan video kepanjangan hanya dicatat."""
    return [i for i in issues if not seo.is_minor(i) and not i.startswith(VIDEO_TOO_LONG)]


# Kanal -> field ContentPack. Masalah teks gambar ditempel ke kanal artikel dengan awalan "gambar: ".
IMAGE_ISSUE = "gambar: "


def failing_fields(issues: dict[str, list[str]]) -> list[str]:
    """Field ContentPack yang perlu dibuat ulang, urut sesuai paket."""
    need = set()
    for ch, items in issues.items():
        for i in items:
            need.add("image" if ch == "article" and i.startswith(IMAGE_ISSUE) else ch)
    return [f for f in PACK_FIELDS if f in need]


def repair_model(fields: list[str]) -> type[BaseModel]:
    """Skema keluaran yang hanya berisi `fields` (deskripsi field tetap sama dengan ContentPack)."""
    return create_model("PackRepair", **{f: (PACK_FIELDS[f].annotation, PACK_FIELDS[f]) for f in fields})


def repair_hints(issues: Iterable[str]) -> str:
    hints = {h for i in issues if (h := seo.words_hint(i))}
    if any("ajakan/janji investasi" in i for i in issues):
        hints.add("Frasa yang ditandai tidak boleh muncul sama sekali, juga dalam kalimat yang menyangkal "
                  "(mis. tulis \"tetap ada risikonya\").")
    return "\n".join(f"- {h}" for h in sorted(hints))


def _merge_better(old: BaseModel, old_issues: dict[str, list[str]], fix: BaseModel, fields: list[str],
                  check) -> tuple[BaseModel, dict[str, list[str]]]:
    """Ambil tiap bagian hasil tulis ulang, kecuali yang justru lebih bermasalah dari versi lama."""
    def score(issues: dict[str, list[str]], field: str) -> tuple[int, int]:
        ch = "article" if field == "image" else field
        items = [i for i in issues.get(ch, [])
                 if ch != "article" or i.startswith(IMAGE_ISSUE) == (field == "image")]
        return len(blocking_issues(items)), len(items)

    new = old.model_copy(update={f: getattr(fix, f) for f in fields})
    new_issues = check(new)
    worse = [f for f in fields if score(new_issues, f) > score(old_issues, f)]
    if worse:
        log.warning("hasil tulis ulang %s lebih buruk; pakai versi sebelumnya", worse)
        new = new.model_copy(update={f: getattr(old, f) for f in worse})
        new_issues = check(new)
    return new, new_issues


def repair_prompt(prompt: str, pack: BaseModel, fields: list[str], issues: dict[str, list[str]]) -> str:
    old = json.dumps(pack.model_dump(include=set(fields)), ensure_ascii=False, indent=1)
    reasons = "\n".join(f"- [{k}] {i}" for k, v in issues.items() for i in v)
    hints = repair_hints([i for v in issues.values() for i in v])
    if hints:
        reasons += f"\n\nCara memperbaiki:\n{hints}"
    return (f"{prompt}\n\nBagian berikut dari versi sebelumnya ditolak pemeriksa otomatis:\n{old}\n\n"
            f"Alasan:\n{reasons}\n\nTulis ulang HANYA bagian {', '.join(fields)} dengan topik dan gaya yang sama, "
            "dan perbaiki semua poin itu.")


# ---------------- Threads: topik, format, dan pembuka ----------------
# Topik (topic_tag) membuat postingan muncul di halaman topik itu. Dipilih dari topik harian tanpa AI.
# Urutan penting: yang spesifik dulu. Threads melarang titik dan "&" di topic_tag.
_THREADS_TOPICS = [
    (r"reksa ?dana", "Reksa Dana"),
    (r"sbn|obligasi|sukuk|surat utang", "Obligasi"),
    (r"emas", "Emas"),
    (r"saham|dividen|ihsg|ipo", "Saham"),
    (r"investasi|investor|portofolio|dca|nilai aset|diversifikasi|profil risiko|trading", "Investasi"),
]


def threads_topic(topic: str) -> str:
    for pattern, tag in _THREADS_TOPICS:
        if re.search(rf"\b(?:{pattern})\b", topic, re.IGNORECASE):
            return tag
    return "Keuangan Pribadi"


THREADS_SHORT_LIMIT = 300
_THREADS_OPENINGS = [
    "pernyataan singkat yang membalik anggapan umum",
    "situasi sehari-hari yang sangat spesifik, langsung dari tengah kejadian",
    "contoh hitungan kecil yang hasilnya mengejutkan (sebut sebagai contoh)",
    "satu kesalahan yang sering terjadi, disebut langsung di kalimat pertama",
    "dua pilihan yang sama-sama masuk akal, lalu tanya pembaca pilih mana",
]
_WORN_OPENING = re.compile(
    r"^\W*(?:ada yang|pernah)\b|\btenang\b[^.?!]*\b(?:banyak yang|bukan kamu|(?:tidak|nggak) sendirian)",
    re.IGNORECASE)


def is_short_threads_day(day: date) -> bool:
    """Dua hari postingan tunggal, dua hari thread; masing-masing kena hari tren dan hari kalender."""
    return day.toordinal() % 4 < 2


def threads_brief(day: date) -> str:
    shape = (f"SATU postingan saja, maksimal {THREADS_SHORT_LIMIT} karakter: satu gagasan, lalu satu pertanyaan "
             "ringan yang bisa dijawab dalam beberapa kata" if is_short_threads_day(day)
             else "thread 3-6 post; post pertama harus menarik walau dibaca sendirian")
    opening = _THREADS_OPENINGS[day.toordinal() % len(_THREADS_OPENINGS)]
    return (f"Format Threads hari ini: {shape}. Pembuka: {opening}. Jangan membuka dengan \"Ada yang pernah\" "
            "atau \"Pernah nggak\", dan jangan memakai \"Tenang, banyak yang begitu\" atau sejenisnya.")


def check_threads_style(posts: list[str], *, short: bool) -> list[str]:
    """Gaya dan format harian. Hanya memicu tulis ulang; tidak memblokir penerbitan."""
    issues = []
    if posts and _WORN_OPENING.search(posts[0]):
        issues.append("pembuka terlalu sering dipakai, ganti sesuai format Threads hari ini")
    if short:
        if len(posts) != 1:
            issues.append(f"hari ini harus satu postingan saja, bukan {len(posts)}")
        elif len(posts[0]) > THREADS_SHORT_LIMIT:
            issues.append(f"postingan tunggal terlalu panjang ({len(posts[0])} > {THREADS_SHORT_LIMIT})")
        if posts and "?" not in posts[-1]:
            issues.append("belum ada pertanyaan untuk pembaca")
    elif len(posts) < 3:
        issues.append(f"hari ini harus thread 3-6 post, bukan {len(posts)}")
    return issues


def is_trend_day(day: date) -> bool:
    """Selang-seling: hari ordinal genap ambil dari tren Google, hari ganjil dari kalender edukasi."""
    return day.toordinal() % 2 == 0


def pick_daily_topic(db: DB, day: date, market: list[news.NewsItem]) -> tuple[str, str, str, list[str]]:
    """(pilar, topik, konteks berita, URL berita sumber). Hari tren: yang ramai dicari bila ada yang cocok;
    hari lain: kalender (tanpa URL sumber)."""
    used = db.used_topics()
    chosen = trends.choose_topic(trends.fetch_trends(), market, used) if is_trend_day(day) else None
    if chosen:
        topic, facts, urls = chosen
        return "tren", topic, f"{facts}\n\nBerita pasar lain:\n{news.as_prompt(market)}", urls
    pillar, topic = topics.pick_topic(day, used)
    return pillar, topic, news.as_prompt(market), []


def _tidy(pack: BaseModel) -> BaseModel:
    """Perbaikan yang tidak butuh AI: sapaan "kamu", daftar, tabel, dan paragraf panjang."""
    def kamu(value):
        if isinstance(value, str):
            return guardrails.use_kamu(value)
        if isinstance(value, list):
            return [kamu(v) for v in value]
        return {k: kamu(v) for k, v in value.items()} if isinstance(value, dict) else value

    data = kamu(pack.model_dump())
    if data.get("article"):
        md = seo.split_inline_lists(data["article"]["markdown"])
        data["article"]["markdown"] = seo.split_long_paragraphs(seo.tidy_markdown(md))
    return type(pack).model_validate(data)


_POST_BREAK = "\n\n<<<>>>\n\n"


def _edit(pack: BaseModel, channels: list[str], facts: str, check) -> BaseModel:
    """Koreksi fakta artikel dan thread dalam satu panggilan AI. Kanal lain meringkas artikel yang sama."""
    texts = {}
    if "article" in channels:
        texts["article"] = pack.article.markdown
    for f in ("threads", "x_thread"):
        if f in channels:
            texts[f] = _POST_BREAK.join(getattr(pack, f))

    def apply(name: str, text: str) -> BaseModel:
        value = pack.article.model_copy(update={"markdown": text}) if name == "article" else text.split(_POST_BREAK)
        return pack.model_copy(update={name: value})

    edited = editor.review(texts, facts, lambda name, text: check(apply(name, text)).get(name, []))
    for name, text in edited.items():
        if text != texts[name]:
            pack = apply(name, text)
    return _tidy(pack)


def generate_daily(db: DB, day: date, *, max_attempts: int = 3, morning: bool = True,
                   noon: bool = True) -> list[int]:
    """Buat paket konten hari `day` dan simpan per kanal. Mengembalikan id baris content.

    `morning=False` / `noon=False`: tanpa gambar pagi / video siang, mis. jam terbitnya sudah lewat."""
    pillar, topic, headlines, source_urls = pick_daily_topic(db, day, news.fetch_news())
    from ..metrics import prompt_insight  # impor di sini: metrics mengimpor klien semua platform
    insight = prompt_insight(db)
    used_keywords, blog_slugs = seo_history(db, day.isoformat())
    seo_context = seo.prompt_context(get_settings().site_url, used_keywords=used_keywords, blog_slugs=blog_slugs)
    plan = seo_plan.make_plan(topic, headlines, used_keywords)
    if plan:
        seo_context += "\n\n" + seo_plan.brief(plan)
    channels = active_channels(db)
    extra = noon_channels(db) if noon else []
    other_topic = noon_topic(day, topic) if extra else ""
    channels += (morning_channels(db) if morning else []) + extra
    model = pack_model(channels)
    prompt = build_prompt(pillar, topic, headlines, insight, seo_context, parts=list(model.model_fields),
                          threads=threads_brief(day) if "threads" in channels else "", noon=other_topic)

    def style_issues() -> list[str]:
        return check_threads_style(pack.threads, short=is_short_threads_day(day)) if "threads" in channels else []

    pack = _tidy(llm.generate(_system(), prompt, model, effort="high", max_tokens=32000))

    def check(p: BaseModel) -> dict[str, list[str]]:
        return check_pack(p, channels, used_keywords=used_keywords, blog_slugs=blog_slugs, source_urls=source_urls)

    issues = check(pack)
    for attempt in range(2, max_attempts + 1):
        todo = {**issues, "threads": issues.get("threads", []) + style_issues()}
        if attempt > 2:  # hemat token: kesempatan berikutnya hanya untuk yang masih tertahan
            todo = {ch: b for ch, items in issues.items() if (b := blocking_issues(items))}
        if not any(todo.values()):
            break
        # Hemat token: hanya bagian yang gagal yang dibuat ulang, bukan seluruh paket.
        fields = failing_fields(todo)
        log.warning("percobaan %s: ulang %s karena %s", attempt, fields, todo)
        try:
            fix = _tidy(llm.generate(_system(), repair_prompt(prompt, pack, fields, todo), repair_model(fields),
                                     effort="high", max_tokens=32000))
        except Exception:
            log.exception("tulis ulang gagal; pakai versi sebelumnya")
            continue
        pack, issues = _merge_better(pack, issues, fix, fields, check)

    pack = _edit(pack, channels, headlines, check)
    issues = check(pack)
    if style_issues():
        log.warning("gaya Threads belum ideal, tetap dipakai: %s", style_issues())
    s = get_settings()
    ids = []
    payloads = {ch: p for ch, p in payloads_with_sources(pack, source_urls).items() if ch in channels}
    for channel, payload in payloads.items():
        ch_issues = issues.get(channel, [])
        if blocking_issues(ch_issues):
            status = "blocked"
        else:
            status = "approved" if s.content_auto_publish else "draft"
        ids.append(db.upsert_content(day.isoformat(), channel, other_topic if channel in VIDEO_NOON else topic,
                                     payload, status, ch_issues))
    from .image import save_brief  # impor di sini: modul gambar butuh Pillow & brand
    save_brief(db, day.isoformat(), pack.image.model_dump())
    db.mark_topic(topic)
    return ids


# ---------------- postingan pendek tambahan (pagi dan siang) ----------------

_EXTRA_FIELDS = {
    "threads_pagi": "Postingan Threads pagi",
    "threads_siang": "Postingan Threads siang",
}


def _extra_model(channels: Iterable[str]) -> type[BaseModel]:
    return create_model("ThreadsExtra", **{
        ch: (str, Field(description=f"{_EXTRA_FIELDS[ch]}: satu postingan, maks {THREADS_SHORT_LIMIT} karakter"))
        for ch in channels})


def _extra_topics(db: DB, day: date, channels: Iterable[str]) -> dict[str, tuple[str, str]]:
    """Kanal -> (topik, fakta berita). Berita hangat bila ada yang cocok, selain itu kalender topik.
    Berita yang sudah dipakai hari itu tidak ditawarkan lagi, supaya satu peristiwa tidak dibahas dua kali."""
    rows = [r for r in db.content_for_day(day.isoformat()) if r["channel"] not in THREADS_EXTRA]
    avoid = {r["topic"] for r in rows}
    taken = {u for r in rows for u in json.loads(r["payload"]).get("source_urls", [])}
    hot, market = trends.fetch_trends(), news.fetch_news()
    out: dict[str, tuple[str, str]] = {}
    for ch in channels:
        past = {t for c in THREADS_EXTRA for t in db.channel_topics(c)}
        chosen = trends.choose_topic([t for t in hot if not taken & {n.link for n in t.news}],
                                     [n for n in market if n.link not in taken], db.used_topics() | past | avoid)
        if chosen:
            taken |= set(chosen[2])
            topic, facts = chosen[0], "\n".join(x for x in chosen[1].splitlines() if not x.startswith("Tautkan"))
        else:  # siang digeser dua minggu supaya tidak sama dengan topik pagi hari-hari berikutnya
            shift = 14 * THREADS_EXTRA.index(ch)
            topic, facts = topics.evergreen_topic(day + timedelta(days=shift), avoid), ""
        out[ch] = (topic, facts)
        avoid.add(topic)
    return out


def _extra_prompt(day: date, picked: dict[str, tuple[str, str]]) -> str:
    parts = []
    for ch, (topic, facts) in picked.items():
        opening = _THREADS_OPENINGS[(day.toordinal() + 1 + THREADS_EXTRA.index(ch)) % len(_THREADS_OPENINGS)]
        parts.append(f"[{ch}] {_EXTRA_FIELDS[ch]}\nTopik: {topic}\nPembuka: {opening}."
                     + (f"\n{facts}" if facts else ""))
    return (
        "Tulis postingan pendek untuk Threads, satu per topik di bawah. Ini bukan artikel dan bukan thread.\n\n"
        + "\n\n".join(parts)
        + f"\n\nAturan tiap postingan: satu gagasan saja, maksimal {THREADS_SHORT_LIMIT} karakter, bisa dipahami "
          "tanpa konteks lain, ditutup satu pertanyaan ringan yang bisa dijawab dalam beberapa kata. Tanpa URL, "
          "tanpa hashtag, tanpa menyebut Rutinvestasi. Bila memakai fakta berita, sebut nama medianya. Jangan "
          "membuka dengan \"Ada yang pernah\" atau \"Pernah nggak\", dan jangan memakai \"Tenang, banyak yang "
          "begitu\" atau sejenisnya. Baca ulang: setiap kalimat harus utuh dan masuk akal.")


def generate_threads_extra(db: DB, day: date, channels: Iterable[str] = THREADS_EXTRA) -> list[int]:
    """Buat postingan pendek tambahan dan simpan per kanal. Mengembalikan id baris content."""
    channels = list(channels)
    if not channels:
        return []
    picked = _extra_topics(db, day, channels)
    prompt = _extra_prompt(day, picked)
    ask = lambda text, chs: _tidy(llm.generate(_system(), text, _extra_model(chs), effort="high",  # noqa: E731
                                               max_tokens=8000)).model_dump()
    posts = ask(prompt, channels)

    def problems(ch: str, text: str) -> list[str]:
        return check_channel(ch, {"posts": [text]}) + check_threads_style([text], short=True)

    for _ in range(2):  # dua kesempatan tulis ulang; versi yang lebih buruk tidak dipakai
        bad = {ch: p for ch in channels if (p := problems(ch, posts[ch]))}
        if not bad:
            break
        log.warning("tulis ulang %s karena %s", list(bad), bad)
        reasons = "\n".join(f"- [{ch}] {i}\n  versi lama: {posts[ch]}" for ch, p in bad.items() for i in p)
        try:
            new = ask(f"{prompt}\n\nVersi sebelumnya ditolak:\n{reasons}\n\nTulis ulang HANYA {', '.join(bad)}.",
                      list(bad))
        except Exception:
            log.exception("tulis ulang postingan Threads gagal; pakai versi sebelumnya")
            continue
        posts.update({ch: new[ch] for ch in bad if len(problems(ch, new[ch])) <= len(bad[ch])})
    facts = "\n".join(f for _, f in picked.values() if f)
    posts = editor.review(posts, facts, problems)

    ids = []
    for ch in channels:
        payload = {"posts": [posts[ch].strip()]}
        issues = check_channel(ch, payload)
        status = "blocked" if issues else ("approved" if get_settings().content_auto_publish else "draft")
        ids.append(db.upsert_content(day.isoformat(), ch, picked[ch][0], payload, status, issues))
    return ids
