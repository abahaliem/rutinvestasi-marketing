"""Contoh artikel yang lolos semua aturan SEO, dipakai beberapa file tes."""
from rmkt import guardrails

KEYWORD = "mencatat investasi"
FILLER = ("Banyak orang punya rekening di beberapa tempat dan akhirnya lupa total uangnya berapa. "
          "Catatan sederhana membantu kamu melihat gambaran utuh tanpa harus membuka banyak aplikasi. ")


def paragraphs(n: int) -> str:
    return "\n\n".join((FILLER * 2).strip() for _ in range(n))


def markdown(*, opening: str | None = None, h2: str | None = None, faq: bool = True,
             link: str = "https://rutinvestasi.com/kalkulator", anchor: str = "kalkulator investasi rutin",
             source: str = "[OJK](https://www.ojk.go.id)", body_paragraphs: int = 20) -> str:
    opening = opening if opening is not None else (
        f"Pernah nggak sih kamu bingung total aset kamu berapa? Di sinilah {KEYWORD} mulai terasa penting.")
    h2 = h2 if h2 is not None else f"Kenapa {KEYWORD} bikin tenang"
    parts = [opening, f"## {h2}", paragraphs(body_paragraphs // 2),
             "## Langkah pertama yang bisa kamu coba",
             f"Coba hitung dulu pakai [{anchor}]({link}) supaya ada angka awal.",
             f"Sebelum memilih produk, cek izinnya di situs {source}.",
             paragraphs(body_paragraphs - body_paragraphs // 2)]
    parts += ["## Contoh catatan sederhana",
              "Contoh: Rp. 500.000 x 12 = Rp. 6.000.000 dalam setahun.",
              "| Aset | Nilai |\n| --- | --- |\n| Emas | Rp. 1.000.000 |\n| Deposito | Rp. 5.000.000 |",
              "## Kapan catatan perlu diperbarui", "Cukup sebulan sekali."]
    if faq:
        parts += ["## Pertanyaan yang sering muncul",
                  "### Apakah harus mencatat setiap hari?", "Cukup seminggu sekali.",
                  "### Pakai aplikasi atau buku?", "Yang penting konsisten.",
                  "### Bagaimana kalau lupa mencatat?", "Mulai lagi dari saldo terakhir."]
    parts.append(guardrails.DISCLAIMER)
    return "\n\n".join(parts)


def article(**overrides) -> dict:
    a = {
        "title": "Mencatat investasi biar nggak bingung total aset",
        "slug": "mencatat-investasi-biar-nggak-bingung",
        "focus_keyword": KEYWORD,
        "meta_description": ("Bingung total aset kamu berapa? Begini cara mencatat investasi dengan sederhana "
                             "supaya semua rekening dan aset terlihat jelas di satu tempat."),
        "keywords": [KEYWORD, "catat aset", "nilai aset"],
        "markdown": markdown(),
    }
    a.update(overrides)
    return a
