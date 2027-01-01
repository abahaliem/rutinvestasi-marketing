<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api, errText } from '../api'
import AISettings from '../components/AISettings.vue'

const settings = ref<Record<string, string | number | boolean> | null>(null)
const brand = ref<Record<string, string | boolean> | null>(null)
const error = ref('')

const LABELS: Record<string, string> = {
  site_url: 'Situs',
  utm_enabled: 'Link pelacak UTM',
  metrics_days: 'Ambil metrik postingan (hari terakhir)',
  metrics_feedback: 'AI belajar dari performa konten',
  timezone: 'Zona waktu',
  content_generate_at: 'Jam buat konten',
  content_publish_at: 'Jam terbit sosmed',
  article_publish_at: 'Jam terbit artikel',
  threads_extra_posts: 'Postingan Threads tambahan',
  threads_morning_at: 'Jam Threads pagi',
  threads_noon_at: 'Jam Threads siang',
  content_auto_publish: 'Terbit otomatis',
  x_mention_autoreply: 'Balas mention otomatis',
  x_lead_search_enabled: 'Cari lead di X',
  threads_lead_search_enabled: 'Cari lead di Threads',
  youtube_lead_search_enabled: 'Cari lead di YouTube',
  instagram_lead_search_enabled: 'Cari lead di Instagram',
  bluesky_lead_search_enabled: 'Cari lead di Bluesky',
  x_max_replies_per_day: 'Maks balasan X per hari',
  comment_autoreply: 'Balas komentar otomatis',
  comment_max_replies_per_day: 'Maks balasan komentar per platform per hari',
  video_enabled: 'Buat video',
  tiktok_privacy_level: 'Privasi video TikTok',
  youtube_privacy_status: 'Privasi video YouTube',
  threads_configured: 'App Threads',
  meta_configured: 'App Meta (Facebook & Instagram)',
  youtube_configured: 'OAuth client YouTube',
  website_endpoint_configured: 'Endpoint artikel website',
  telegram_configured: 'Bot Telegram',
}
const show = (v: unknown) => (v === true ? 'Aktif' : v === false ? 'Tidak aktif' : String(v))

onMounted(async () => {
  try {
    ;[settings.value, brand.value] = await Promise.all([api.get<any>('/settings'), api.get<any>('/brand')])
  } catch (e) {
    error.value = errText(e)
  }
})
</script>

<template>
  <div class="stack">
    <h1>Pengaturan</h1>
    <p class="muted">Pengaturan AI bisa diubah langsung di bawah. Pengaturan lain dibaca dari file <code>.env</code> di server; ubah di sana lalu restart service.</p>
    <p v-if="error" class="card err" role="alert">{{ error }}</p>
    <AISettings />

    <section v-if="settings" class="card">
      <dl class="kv">
        <template v-for="(label, k) in LABELS" :key="k">
          <dt>{{ label }}</dt><dd>{{ show(settings[k]) }}</dd>
        </template>
      </dl>
      <p class="note">
        Video TikTok dan YouTube diatur publik. Selama aplikasi TikTok dan project Google belum lolos audit,
        platform tetap menerbitkannya privat; setelah lolos, video otomatis publik.
      </p>
    </section>

    <section v-if="brand" class="card stack">
      <h2>Brand</h2>
      <div class="swatches">
        <div v-for="k in ['primary', 'accent', 'primary_deep', 'navy']" :key="k" class="sw">
          <span class="chip" :style="{ background: String(brand[k]) }" />
          <span><strong>{{ k }}</strong><br /><code>{{ brand[k] }}</code></span>
        </div>
      </div>
      <p class="muted">Diambil dari rutinvestasi.com/api/v1/config. Font: Poppins.</p>
    </section>
  </div>
</template>

<style scoped>
.kv { display: grid; grid-template-columns: minmax(140px, 240px) 1fr; gap: 10px 16px; margin: 0; }
dt { color: var(--muted); }
dd { margin: 0; font-weight: 500; overflow-wrap: anywhere; }
.note { margin: 16px 0 0; background: var(--warn-soft); color: var(--warn-ink); padding: 10px 14px; border-radius: 10px; }
.swatches { display: flex; gap: 20px; flex-wrap: wrap; }
.sw { display: flex; gap: 10px; align-items: center; }
.chip { width: 40px; height: 40px; border-radius: 10px; border: 1px solid var(--line); }
.err { color: var(--bad-ink); }
</style>
