<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { api, CHANNEL_LABEL, errText, fmtDay, fmtTime, notify, type Channel, type Job, type Performance } from '../api'
import Pagination from '../components/Pagination.vue'
import { usePaged } from '../paged'

const data = ref<Performance | null>(null)
const days = ref(30)
const error = ref('')
const job = ref<Job | null>(null)
let timer: number | undefined

const num = (n: number | null | undefined) => (n === null || n === undefined ? '–' : n.toLocaleString('id-ID'))
const interactions = (c: { likes: number | null; comments: number | null; shares: number | null; saves: number | null }) =>
  (c.likes ?? 0) + (c.comments ?? 0) + (c.shares ?? 0) + (c.saves ?? 0)

const channels = computed(() =>
  Object.entries(data.value?.channels ?? {}).map(([ch, c]) => ({ ch: ch as Channel, ...c! })))
const measuredDays = computed(() => new Set(data.value?.topics.map((t) => t.day)).size)

const posts = usePaged(() => data.value?.posts ?? [], 20)
const { page: postPage, shown: shownPosts } = posts
const postList = ref<HTMLElement | null>(null)
async function goTo(n: number) {
  posts.go(n)
  await nextTick()
  postList.value?.scrollIntoView({ block: 'start' })
}

async function load() {
  try {
    data.value = await api.get<Performance>(`/performance?days=${days.value}`)
    error.value = ''
  } catch (e) {
    error.value = errText(e)
  }
}

async function refresh() {
  try {
    job.value = await api.post<Job>('/jobs/metrics')
    poll()
  } catch (e) {
    notify(errText(e), true)
  }
}

function poll() {
  clearInterval(timer)
  timer = window.setInterval(async () => {
    const all = await api.get<Record<string, Job>>('/jobs').catch(() => ({} as Record<string, Job>))
    job.value = all.metrics ?? null
    if (job.value?.state !== 'running') {
      clearInterval(timer)
      if (job.value?.state === 'failed') notify(`Gagal memperbarui metrik: ${job.value.error}`, true)
      else notify('Metrik diperbarui')
      load()
    }
  }, 2000)
}

watch(days, () => { posts.go(1); load() })
onMounted(load)
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <div class="stack">
    <div class="row">
      <h1>Performa</h1>
      <span class="spacer" />
      <select v-model.number="days" class="input w-auto" aria-label="Rentang waktu">
        <option :value="7">7 hari</option>
        <option :value="30">30 hari</option>
        <option :value="90">90 hari</option>
      </select>
      <button class="btn primary" :disabled="job?.state === 'running'" @click="refresh">
        {{ job?.state === 'running' ? 'Memperbarui…' : 'Perbarui metrik' }}
      </button>
    </div>
    <p class="muted intro">
      Angka diambil dari API resmi tiap platform setiap 6 jam. Kunjungan dan pendaftaran dari link
      (parameter UTM <code>utm_source</code>, <code>utm_campaign=harian-TANGGAL</code>) dibaca di analitik web.
    </p>
    <p v-if="error" class="card err" role="alert">{{ error }}</p>

    <template v-if="data">
      <section class="card feedback" :class="data.feedback_active ? 'on' : 'off'">
        <span aria-hidden="true">{{ data.feedback_active ? '✓' : 'ⓘ' }}</span>
        <span v-if="data.feedback_active">
          <strong>AI belajar dari performa.</strong> Topik dengan respons tertinggi dan terendah ikut dikirim
          sebagai acuan saat membuat konten berikutnya.
        </span>
        <span v-else>
          <strong>AI belum memakai data performa.</strong> Butuh minimal 4 hari konten yang sudah terukur dan dilihat orang
          (sekarang {{ measuredDays }}).
        </span>
      </section>

      <section class="tiles" aria-label="Ringkasan per kanal">
        <div v-for="c in channels" :key="c.ch" class="card tile">
          <span class="label">{{ CHANNEL_LABEL[c.ch] }}</span>
          <template v-if="c.ch === 'article'">
            <span class="value">{{ num(c.posts) }}</span>
            <span class="muted sub">artikel terbit · kunjungan dibaca di analitik web lewat UTM</span>
          </template>
          <template v-else>
          <span class="value">{{ c.has_views ? num(c.views) : num(interactions(c)) }}</span>
          <span class="muted sub">
            {{ c.has_views ? 'tayangan' : 'interaksi' }} · {{ c.measured }}/{{ c.posts }} postingan terukur
          </span>
          <span class="muted sub">
            {{ num(c.likes) }} suka · {{ num(c.comments) }} komentar · {{ num(c.shares) }} bagikan<template v-if="c.saves"> · {{ num(c.saves) }} simpan</template>
          </span>
          </template>
        </div>
        <p v-if="!channels.length" class="card muted">Belum ada konten yang terbit dalam {{ data.days }} hari terakhir.</p>
      </section>

      <section class="card stack">
        <div>
          <h2>Topik paling direspons</h2>
          <p class="muted small">Skor 1 = rata-rata. Tiap kanal dibandingkan dengan dirinya sendiri, jadi kanal besar tidak mendominasi.</p>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Tanggal</th><th>Topik</th><th class="num">Skor</th><th class="num">Tayangan</th><th class="num">Interaksi</th></tr></thead>
            <tbody>
              <tr v-for="t in data.topics" :key="t.day + t.topic">
                <td class="nowrap">{{ fmtDay(t.day) }}</td>
                <td>{{ t.topic }}<div class="muted small hook">{{ t.hooks.x_thread || t.hooks.threads || Object.values(t.hooks)[0] }}</div></td>
                <td class="num"><strong>{{ t.score.toLocaleString('id-ID') }}</strong></td>
                <td class="num">{{ num(t.views) }}</td>
                <td class="num">{{ num(t.engagement) }}</td>
              </tr>
              <tr v-if="!data.topics.length"><td colspan="5" class="muted">Belum ada metrik. Klik "Perbarui metrik" setelah ada konten terbit.</td></tr>
            </tbody>
          </table>
        </div>
      </section>

      <section ref="postList" class="card stack">
        <h2>Per postingan</h2>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>Tanggal</th><th>Kanal</th><th>Topik</th><th class="num">Tayangan</th><th class="num">Suka</th>
                <th class="num">Komentar</th><th class="num">Bagikan</th><th class="num">Simpan</th><th>Diperbarui</th></tr>
            </thead>
            <tbody>
              <tr v-for="p in shownPosts" :key="p.id">
                <td class="nowrap">{{ fmtDay(p.day) }}</td>
                <td class="nowrap">{{ CHANNEL_LABEL[p.channel] }}</td>
                <td>{{ p.topic }}</td>
                <template v-if="p.measured_at">
                  <td class="num">{{ num(p.views) }}</td><td class="num">{{ num(p.likes) }}</td>
                  <td class="num">{{ num(p.comments) }}</td><td class="num">{{ num(p.shares) }}</td>
                  <td class="num">{{ num(p.saves) }}</td>
                </template>
                <td v-else colspan="5" class="muted">
                  {{ p.channel === 'article' ? 'Lihat analitik web' : 'Belum diukur' }}
                </td>
                <td class="nowrap small">
                  <span v-if="p.error" class="err-text" :title="p.error">⚠ Gagal dibaca</span>
                  <span v-else-if="p.measured_at" class="muted">{{ fmtTime(p.measured_at) }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <Pagination :page="postPage" :per-page="posts.perPage" :total="data.posts.length" label="postingan" @change="goTo" />
      </section>
    </template>
  </div>
</template>

<style scoped>
.w-auto { width: auto; }
.intro { margin: -8px 0 0; font-size: 13px; }
.small { font-size: 12px; margin: 2px 0 0; }
.tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 16px; }
.tile { display: grid; gap: 4px; }
.label { font-size: 13px; color: var(--muted); }
.value { font-size: 26px; font-weight: 600; font-variant-numeric: tabular-nums; }
.sub { font-size: 12px; }
.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.nowrap { white-space: nowrap; }
.hook { max-width: 520px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.feedback { display: flex; gap: 10px; align-items: flex-start; padding: 14px 18px; }
.feedback.on { background: var(--ok-soft); color: var(--ok-ink); border-color: transparent; }
.feedback.off { background: var(--info-soft); color: var(--info-ink); border-color: transparent; }
.err { color: var(--bad-ink); }
.err-text { color: var(--bad-ink); }
</style>
