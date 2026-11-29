<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { api, CHANNEL_LABEL, errText, notify, type Job, type Summary } from '../api'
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

onMounted(() => { load(); timer = window.setInterval(load, 15000) })
onUnmounted(() => clearInterval(timer))

const JOBS = [
  { name: 'generate', label: 'Buat konten hari ini' },
  { name: 'publish', label: 'Terbitkan yang disetujui' },
  { name: 'mentions', label: 'Cek mention X' },
  { name: 'search', label: 'Cari lead X' },
]
</script>

<template>
  <div class="stack">
    <div class="row">
      <h1>Ringkasan</h1>
      <span v-if="data" class="muted">Jadwal: buat {{ data.schedule.generate_at }}, terbit {{ data.schedule.publish_at }} WIB ·
        {{ data.schedule.auto_publish ? 'terbit otomatis' : 'perlu persetujuan' }}</span>
    </div>
    <p v-if="error" class="card err" role="alert">{{ error }}</p>

    <template v-if="data">
      <section class="tiles" aria-label="Angka utama">
        <div class="card tile">
          <span class="label">Konten terbit, 30 hari</span>
          <span class="value">{{ published30.toLocaleString('id-ID') }}</span>
          <span class="muted sub">
            <template v-for="(n, ch, i) in data.published_30d" :key="ch">{{ i ? ' · ' : '' }}{{ CHANNEL_LABEL[ch] }} {{ n }}</template>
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
              <strong>{{ p === 'x' ? 'X' : 'TikTok' }}</strong>
              <StatusBadge :status="l.connected ? 'connected' : 'disconnected'" />
              <span class="muted">{{ l.connected ? (l.username ? '@' + l.username : 'terhubung') : `jalankan: rmkt auth ${p}` }}</span>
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
.jobs { display: grid; gap: 10px; }
.job { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.err, .err-text { color: var(--bad-ink); }
</style>
