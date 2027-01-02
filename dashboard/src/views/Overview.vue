<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { api, ask, CHANNEL_LABEL, errText, notify, PLATFORM_AUTH, PLATFORM_LABEL, type Channel, type Job, type Platform, type Summary } from '../api'
import BarChart from '../components/BarChart.vue'
import StatusBadge from '../components/StatusBadge.vue'
import ContentDialog from '../components/ContentDialog.vue'

const data = ref<Summary | null>(null)
const jobs = ref<Record<string, Job>>({})
const error = ref('')
const openId = ref<number | null>(null)
let timer: number | undefined

async function load() {
  try {
    ;[data.value, jobs.value] = await Promise.all([api.get<Summary>('/summary'), api.get<Record<string, Job>>('/jobs')])
    error.value = ''
  } catch (e) {
    error.value = errText(e)
  }
}

async function run(name: string, label: string) {
  try {
    await api.post(`/jobs/${name}`)
    notify(`${label} dimulai`)
    load()
  } catch (e) {
    notify(errText(e), true)
  }
}

const published30 = computed(() => (data.value ? Object.values(data.value.published_30d).reduce((a, b) => a + b, 0) : 0))
const running = (n: string) => jobs.value[n]?.state === 'running'

// ---- login akun platform: klik Login -> halaman login resmi -> kembali ke sini ----
const linking = ref<Platform | null>(null)
async function connect(p: Platform) {
  linking.value = p
  try {
    const { url } = await api.post<{ url: string }>(`/oauth/${p}/start`)
    window.location.assign(url)
  } catch (e) {
    notify(errText(e), true)
    linking.value = null
  }
}
async function disconnect(p: Platform) {
  const meta = PLATFORM_AUTH[p] === 'meta'
  const yes = await ask(meta
    ? { title: 'Putuskan Facebook dan Instagram?', body: 'Keduanya memakai satu login Meta.', ok: 'Putuskan', danger: true }
    : { title: `Putuskan ${PLATFORM_LABEL[p]}?`, body: 'Konten tidak akan terbit ke sana sampai login lagi.', ok: 'Putuskan', danger: true })
  if (!yes) return
  try {
    await api.del(`/oauth/${p}`)
    notify(meta ? 'Facebook dan Instagram diputuskan' : `${PLATFORM_LABEL[p]} diputuskan`)
    load()
  } catch (e) {
    notify(errText(e), true)
  }
}
// Bluesky: OAuth AT Protocol. Isi handle -> halaman login resmi Bluesky -> kembali ke sini.
const bsky = ref({ open: false, handle: '', busy: false })
async function bskyLogin() {
  bsky.value.busy = true
  try {
    const { url } = await api.post<{ url: string }>('/bluesky/login', { handle: bsky.value.handle })
    window.location.assign(url)
  } catch (e) {
    notify(errText(e), true)
    bsky.value.busy = false
  }
}

// Hasil redirect dari /oauth/<platform>/callback: ?oauth=meta&ok=1&msg=...
function readOauthResult() {
  const q = new URLSearchParams(window.location.search)
  if (!q.has('oauth')) return
  notify(q.get('msg') || 'Login selesai', q.get('ok') !== '1')
  history.replaceState(null, '', window.location.pathname)
}
// Hanya kanal yang pernah terbit, supaya baris tidak penuh angka nol.
const publishedByChannel = computed(() =>
  data.value ? (Object.entries(data.value.published_30d) as [Channel, number][]).filter(([, n]) => n > 0) : [])

onMounted(() => { readOauthResult(); load(); timer = window.setInterval(load, 15000) })
onUnmounted(() => clearInterval(timer))

const JOBS = [
  { name: 'generate', label: 'Buat konten hari ini' },
  { name: 'publish', label: 'Terbitkan yang disetujui' },
  { name: 'mentions', label: 'Cek mention X' },
  { name: 'comments', label: 'Cek & balas komentar' },
  { name: 'search', label: 'Cari lead (X, Threads, YouTube, Instagram, Bluesky)' },
  { name: 'metrics', label: 'Perbarui metrik performa' },
]
</script>

<template>
  <div class="stack">
    <div class="row">
      <h1>Ringkasan</h1>
      <span v-if="data" class="muted">Jadwal: buat {{ data.schedule.generate_at }}, artikel terbit {{ data.schedule.article_publish_at }}, sosmed {{ data.schedule.publish_at }}<template v-if="data.schedule.threads_extra_at.length">, Threads juga {{ data.schedule.threads_extra_at.join(' dan ') }}</template><template v-if="data.schedule.image_morning_at">, gambar pagi {{ data.schedule.image_morning_at }}</template><template v-if="data.schedule.video_noon_at">, video siang {{ data.schedule.video_noon_at }}</template> WIB ·
        {{ data.schedule.auto_publish ? 'terbit otomatis' : 'perlu persetujuan' }}</span>
    </div>
    <p v-if="error" class="card err" role="alert">{{ error }}</p>

    <template v-if="data">
      <section class="tiles" aria-label="Angka utama">
        <div class="card tile">
          <span class="label">Konten terbit, 30 hari</span>
          <span class="value">{{ published30.toLocaleString('id-ID') }}</span>
          <span class="muted sub">
            <template v-if="publishedByChannel.length">
              <template v-for="([ch, n], i) in publishedByChannel" :key="ch">{{ i ? ' · ' : '' }}{{ CHANNEL_LABEL[ch] }} {{ n }}</template>
            </template>
            <template v-else>belum ada yang terbit</template>
          </span>
        </div>
        <RouterLink to="/konten" class="card tile link">
          <span class="label">Konten perlu dicek</span>
          <span class="value" :class="{ warn: data.needs_attention > 0 }">{{ data.needs_attention }}</span>
          <span class="muted sub">menunggu, diblokir, atau gagal</span>
        </RouterLink>
        <RouterLink to="/lead" class="card tile link">
          <span class="label">Lead menunggu balasan</span>
          <span class="value">{{ data.leads.pending ?? 0 }}</span>
          <span class="muted sub">{{ data.leads.replied ?? 0 }} sudah dibalas total</span>
        </RouterLink>
        <div class="card tile">
          <span class="label">Balasan X hari ini</span>
          <span class="value">{{ data.replies_today }}<small> / {{ data.reply_quota }}</small></span>
          <span class="muted sub">batas harian anti-spam</span>
        </div>
      </section>

      <div class="grid2">
        <section class="card stack">
          <h2>Konten terbit per hari</h2>
          <BarChart :data="data.published_per_day" />
        </section>

        <section class="card stack">
          <h2>Konten hari ini</h2>
          <p v-if="!data.today_content.length" class="muted">Belum ada. Konten dibuat otomatis pukul {{ data.schedule.generate_at }} WIB.</p>
          <ul v-else class="today">
            <li v-for="c in data.today_content" :key="c.id">
              <button class="today-item" @click="openId = c.id">
                <span><strong>{{ CHANNEL_LABEL[c.channel] }}</strong><br /><span class="muted">{{ c.topic }}</span></span>
                <StatusBadge :status="c.status" />
              </button>
            </li>
          </ul>
        </section>
      </div>

      <div class="grid2">
        <section class="card stack">
          <h2>Jalankan sekarang</h2>
          <div class="jobs">
            <div v-for="j in JOBS" :key="j.name" class="job">
              <button class="btn" :disabled="running(j.name)" @click="run(j.name, j.label)">
                {{ running(j.name) ? 'Berjalan…' : j.label }}
              </button>
              <span v-if="jobs[j.name]?.state === 'failed'" class="err-text">Gagal: {{ jobs[j.name].error }}</span>
              <span v-else-if="jobs[j.name]?.state === 'done'" class="muted">Selesai</span>
            </div>
          </div>
        </section>

        <section class="card stack">
          <h2>Akun terhubung</h2>
          <ul class="logins">
            <li v-for="(l, p) in data.logins" :key="p">
              <strong class="pname">{{ PLATFORM_LABEL[p] }}</strong>
              <StatusBadge :status="l.connected ? 'connected' : 'disconnected'" />
              <span class="muted who">
                <template v-if="l.connected">{{ l.username ? (p === 'facebook' ? l.username : '@' + l.username) : 'terhubung' }}</template>
                <template v-else-if="!l.configured">isi kredensial app di <code>.env</code></template>
              </span>
              <template v-if="p === 'bluesky'">
                <button v-if="!bsky.open" class="btn small" :class="{ primary: !l.connected }"
                  @click="bsky.open = true">{{ l.connected ? 'Login ulang' : 'Login' }}</button>
                <button v-if="l.connected" class="btn small danger" aria-label="Putuskan Bluesky" @click="disconnect(p)">Putuskan</button>
                <form v-if="bsky.open" class="bsky" @submit.prevent="bskyLogin">
                  <input v-model="bsky.handle" class="input" placeholder="handle, mis. rutinvestasi.bsky.social"
                    aria-label="Handle Bluesky" autocomplete="username" required />
                  <span class="muted small">Kamu akan diarahkan ke halaman login resmi Bluesky. Password tidak pernah diisi di sini.</span>
                  <div class="row">
                    <button class="btn small primary" :disabled="bsky.busy">{{ bsky.busy ? 'Membuka…' : 'Lanjut ke Bluesky' }}</button>
                    <button type="button" class="btn small" @click="bsky.open = false">Batal</button>
                  </div>
                </form>
              </template>
              <button v-else-if="!l.connected" class="btn small" :class="{ primary: l.configured }"
                :disabled="!l.configured || linking !== null" @click="connect(p)">
                {{ linking === p ? 'Membuka…' : 'Login' }}</button>
              <template v-else>
                <button class="btn small" :disabled="!l.configured || linking !== null" @click="connect(p)">Login ulang</button>
                <button class="btn small danger" :aria-label="`Putuskan ${PLATFORM_LABEL[p]}`" @click="disconnect(p)">Putuskan</button>
              </template>
            </li>
          </ul>
        </section>
      </div>
    </template>
    <p v-else-if="!error" class="muted">Memuat…</p>

    <ContentDialog v-if="openId !== null" :id="openId" @close="openId = null" @changed="load" />
  </div>
</template>

<style scoped>
.tiles { display: grid; gap: 16px; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); }
.tile { display: grid; gap: 4px; text-decoration: none; color: inherit; }
.tile.link:hover { border-color: var(--brand); }
.label { font-size: 13px; color: var(--muted); }
.value { font-size: 30px; font-weight: 600; line-height: 1.2; font-variant-numeric: tabular-nums; }
.value small { font-size: 16px; color: var(--muted); font-weight: 500; }
.value.warn { color: var(--warn-ink); }
.sub { font-size: 12px; }
.grid2 { display: grid; gap: 16px; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); }
.today, .logins { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; }
.today-item {
  width: 100%; display: flex; justify-content: space-between; align-items: center; gap: 12px; text-align: left;
  padding: 10px 12px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface); cursor: pointer;
}
.today-item:hover { background: var(--surface-2); }
.logins li { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.bsky { flex-basis: 100%; display: grid; gap: 8px; padding: 12px; border: 1px solid var(--line); border-radius: 10px; }
.bsky .small { font-size: 12px; }
.pname { min-width: 112px; }
.who { flex: 1; min-width: 120px; }
.jobs { display: grid; gap: 10px; }
.job { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.err, .err-text { color: var(--bad-ink); }
</style>
