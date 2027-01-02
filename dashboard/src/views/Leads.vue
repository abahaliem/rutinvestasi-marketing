<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { api, ask, errText, fmtTime, notify, type Job, type Lead, type LeadOverview, type Page } from '../api'
import StatusBadge from '../components/StatusBadge.vue'
import WatchList from '../components/WatchList.vue'
import Pagination from '../components/Pagination.vue'

const PER_PAGE = 10

const leads = ref<Lead[]>([])
const status = ref('pending')
const drafts = ref<Record<number, string>>({})
const busy = ref<number | null>(null)
const error = ref('')
const page = ref(1)
const total = ref(0)
const list = ref<HTMLElement | null>(null)
let latest = 0
// Draft yang diketik tapi belum dikirim; tetap ada saat pindah halaman.
const unsaved = new Map<number, string>()

const xLen = (t: string) => t.replace(/https?:\/\/\S+/g, 'x'.repeat(23)).length
// Batas balasan per platform (X dihitung dengan aturan URL 23 karakter).
const LIMIT: Record<string, number> = { x: 280, threads: 480, instagram: 600, facebook: 600, youtube: 600, bluesky: 300 }
const PLATFORM: Record<string, string> = {
  x: 'X', threads: 'Threads', instagram: 'Instagram', facebook: 'Facebook', youtube: 'YouTube', bluesky: 'Bluesky',
}
const KIND: Record<string, string> = {
  mention: 'Mention', search: 'Pencarian', comment: 'Komentar',
  watch: 'Pantauan · balas komentar', watch_post: 'Pantauan · komentar kita',
}
const TABS = [
  ['pending', 'Menunggu'], ['queued', 'Antrean'], ['replied', 'Dibalas'], ['rejected', 'Dilewati'], ['skipped', 'Tidak relevan'], ['', 'Semua'],
] as const
const info = ref<LeadOverview | null>(null)
const count = (s: string) => {
  const c = info.value?.counts ?? {}
  return s ? (c[s] ?? 0) : Object.values(c).reduce((a, b) => a + b, 0)
}
async function loadInfo() {
  try { info.value = await api.get<LeadOverview>('/leads/overview') } catch (e) { error.value = errText(e) }
}
const refresh = () => Promise.all([load(), loadInfo()])

// ---- cari lead sekarang: job berjalan di server, hasilnya dimuat saat selesai ----
const searching = ref(false)
let timer: number | undefined
async function poll() {
  try {
    const job = (await api.get<Record<string, Job>>('/jobs')).search
    if (job?.state === 'running') {
      searching.value = true
      timer = window.setTimeout(poll, 3000)
      return
    }
    if (searching.value) {
      const before = count('pending')
      await refresh()
      const found = count('pending') - before
      notify(job?.state === 'failed' ? `Pencarian gagal: ${job.error}`
        : found > 0 ? `${found} lead baru` : 'Selesai, belum ada lead baru', job?.state === 'failed')
    }
  } catch (e) {
    notify(errText(e), true)
  }
  searching.value = false
}
async function search() {
  searching.value = true
  try {
    await api.post('/jobs/search')
    timer = window.setTimeout(poll, 2000)
  } catch (e) {
    searching.value = false
    notify(errText(e), true)
  }
}
onUnmounted(() => window.clearTimeout(timer))

const len = (l: Lead, t: string) => (l.platform === 'x' ? xLen(t) : t.length)
const limit = (l: Lead) => LIMIT[l.platform] ?? 280

async function load() {
  const mine = ++latest // abaikan jawaban lama bila filter/halaman sudah berganti
  const q = new URLSearchParams({ status: status.value, page: String(page.value), per_page: String(PER_PAGE) })
  try {
    const r = await api.get<Page<Lead>>(`/leads?${q}`)
    if (mine !== latest) return
    for (const l of leads.value) {
      const text = drafts.value[l.id]
      if (l.status === 'pending' && text !== l.draft) unsaved.set(l.id, text)
      else unsaved.delete(l.id)
    }
    leads.value = r.items
    total.value = r.total
    page.value = r.page
    drafts.value = Object.fromEntries(r.items.map((l) => [l.id, unsaved.get(l.id) ?? l.draft]))
    // Pilihan hanya berlaku untuk lead yang terlihat di halaman ini.
    selected.value = new Set(selectable.value.filter((l) => selected.value.has(l.id)).map((l) => l.id))
    error.value = ''
  } catch (e) {
    if (mine === latest) error.value = errText(e)
  }
}
async function goTo(n: number) {
  page.value = n
  await load()
  list.value?.scrollIntoView({ block: 'start' })
}

async function send(l: Lead) {
  busy.value = l.id
  try {
    if (drafts.value[l.id] !== l.draft) await api.put(`/leads/${l.id}`, { draft: drafts.value[l.id] })
    const r = await api.post<{ message: string }>(`/leads/${l.id}/send`)
    notify(r.message)
    await refresh()
  } catch (e) {
    notify(errText(e), true)
  } finally {
    busy.value = null
  }
}

// Instagram tidak mengizinkan balasan ke postingan orang lain lewat API: salin draft, buka, tandai.
const manual = (l: Lead) => l.platform === 'instagram' && l.kind === 'search'
async function copyAndOpen(l: Lead) {
  try {
    await navigator.clipboard.writeText(drafts.value[l.id] ?? '')
    notify('Draft disalin. Tempel sebagai komentar di Instagram.')
  } catch {
    notify('Gagal menyalin; salin draft secara manual.', true)
  }
  window.open(l.url, '_blank', 'noopener')
}
async function markDone(l: Lead) {
  busy.value = l.id
  try {
    await api.post(`/leads/${l.id}/done`)
    notify('Ditandai sudah dibalas')
    await refresh()
  } catch (e) {
    notify(errText(e), true)
  } finally {
    busy.value = null
  }
}

async function unqueue(l: Lead) {
  busy.value = l.id
  try {
    await api.post(`/leads/${l.id}/unqueue`)
    notify('Batal dikirim, kembali ke Menunggu')
    await refresh()
  } catch (e) {
    notify(errText(e), true)
  } finally {
    busy.value = null
  }
}

async function skip(l: Lead) {
  busy.value = l.id
  try {
    await api.post(`/leads/${l.id}/skip`)
    await refresh()
  } catch (e) {
    notify(errText(e), true)
  } finally {
    busy.value = null
  }
}

// ---- pilih banyak: kirim / lewati sekaligus (tetap persetujuan manusia) ----
const selected = ref<Set<number>>(new Set())
// Draft yang melanggar aturan konten harus diedit dulu, jadi tidak ikut terpilih.
const held = (l: Lead) => l.issues.length > 0 && drafts.value[l.id] === l.draft
const selectable = computed(() => leads.value.filter((l) => l.status === 'pending' && !manual(l) && !held(l)))
const allSelected = computed(() => selectable.value.length > 0 && selectable.value.every((l) => selected.value.has(l.id)))
function toggleSel(id: number) {
  const s = new Set(selected.value)
  s.has(id) ? s.delete(id) : s.add(id)
  selected.value = s
}
function toggleAll() {
  selected.value = allSelected.value ? new Set() : new Set(selectable.value.map((l) => l.id))
}
const bulkBusy = ref(false)
async function bulk(action: 'send' | 'skip') {
  const ids = [...selected.value]
  if (!ids.length) return
  if (action === 'send' && !(await ask({ title: `Kirim ${ids.length} balasan?`,
    body: 'Balasan langsung dikirim. Khusus YouTube, dikirim satu per satu dengan jeda 5 menit.', ok: 'Kirim' }))) return
  bulkBusy.value = true
  try {
    // simpan dulu draft yang diedit
    for (const id of ids) {
      const l = leads.value.find((x) => x.id === id)
      if (l && drafts.value[id] !== l.draft) await api.put(`/leads/${id}`, { draft: drafts.value[id] })
    }
    if (action === 'send') {
      const r = await api.post<{ sent: number; queued: number; results: { ok: boolean; message: string }[] }>('/leads-bulk/send', { ids })
      const failed = r.results.filter((x) => !x.ok)
      notify(`${r.sent} terkirim` + (r.queued ? `, ${r.queued} masuk antrean` : '') + (failed.length ? `, ${failed.length} gagal: ${failed[0].message}` : ''), failed.length > 0)
    } else {
      const r = await api.post<{ skipped: number }>('/leads-bulk/skip', { ids })
      notify(`${r.skipped} dilewati`)
    }
    selected.value = new Set()
    await refresh()
  } catch (e) {
    notify(errText(e), true)
  } finally {
    bulkBusy.value = false
  }
}

watch(status, () => { selected.value = new Set(); page.value = 1; load() })
onMounted(() => { refresh(); poll() })
</script>

<template>
  <div class="stack">
    <div class="row">
      <h1>Lead</h1>
      <span class="spacer" />
      <button class="btn primary" :disabled="searching" @click="search">{{ searching ? 'Mencari…' : 'Cari lead sekarang' }}</button>
    </div>
    <p class="muted">
      Orang yang bertanya atau bingung soal investasi, lengkap dengan draft balasan. Balasan hanya terkirim setelah
      kamu setujui. Komentar di postingan kita sendiri dibalas otomatis, kecuali yang perlu kamu cek.
    </p>
    <section v-if="info" class="card stack">
      <div class="row">
        <h2>Sumber pencarian</h2>
        <span class="spacer" />
        <span class="muted small">{{ info.last_search ? `Terakhir dicari ${fmtTime(info.last_search)}` : 'Belum pernah dicari' }} · otomatis tiap 2 jam</span>
      </div>
      <ul class="sources">
        <li v-for="s in info.sources" :key="s.platform">
          <span class="row tight"><strong>{{ PLATFORM[s.platform] }}</strong>
            <StatusBadge :status="s.state === 'login' ? 'disconnected' : s.state" /></span>
          <span v-if="s.note" class="muted small">{{ s.note }}</span>
        </li>
      </ul>
    </section>
    <div class="row tabs" role="group" aria-label="Status lead">
      <button v-for="[value, label] in TABS" :key="value" class="btn small" :class="{ primary: status === value }"
        :aria-pressed="status === value" @click="status = value">{{ label }} ({{ count(value) }})</button>
    </div>
    <div ref="list" class="anchor" />
    <div v-if="selectable.length" class="card row bulk">
      <label class="row check"><input type="checkbox" :checked="allSelected" @change="toggleAll" /> Pilih semua di halaman ini</label>
      <span class="muted">{{ selected.size }} dipilih</span>
      <span class="spacer" />
      <button class="btn" :disabled="!selected.size || bulkBusy" @click="bulk('skip')">Lewati yang dipilih</button>
      <button class="btn primary" :disabled="!selected.size || bulkBusy" @click="bulk('send')">
        {{ bulkBusy ? 'Memproses…' : `Kirim yang dipilih (${selected.size})` }}</button>
    </div>
    <p v-if="error" class="card err" role="alert">{{ error }}</p>
    <p v-if="!leads.length && !error" class="card muted">{{ status === 'pending'
      ? 'Tidak ada yang menunggu. Klik "Cari lead sekarang", atau tambah akun yang dipantau di bawah.'
      : 'Tidak ada lead di daftar ini.' }}</p>

    <article v-for="l in leads" :key="l.id" class="card stack lead">
      <div class="row">
        <input v-if="l.status === 'pending' && !manual(l) && !held(l)" type="checkbox" :checked="selected.has(l.id)"
          :aria-label="`Pilih ${l.author}`" @change="toggleSel(l.id)" />
        <strong>{{ /^@| /.test(l.author) ? l.author : '@' + l.author }}</strong>
        <span class="chip">{{ PLATFORM[l.platform] ?? l.platform }} · {{ KIND[l.kind] ?? l.kind }}</span>
        <span v-if="l.kind !== 'comment' && l.kind !== 'watch_post'" class="chip">Skor {{ l.score }}/10</span>
        <StatusBadge :status="l.status" />
        <span class="spacer" />
        <span class="muted small">{{ fmtTime(l.created_at) }}</span>
        <a v-if="l.url" :href="l.url" target="_blank" rel="noopener noreferrer">Buka di {{ PLATFORM[l.platform] ?? l.platform }} ↗</a>
      </div>
      <blockquote>{{ l.text }}</blockquote>
      <p v-if="l.reason" class="muted small">Alasan AI: {{ l.reason }}</p>
      <p v-if="held(l)" class="err" role="status">⚠ Edit draft dulu sebelum dikirim: {{ l.issues.join('; ') }}</p>
      <div v-if="l.status === 'pending'" class="field">
        <label :for="`d-${l.id}`">{{ l.kind === 'watch_post' ? 'Draft komentar kita di postingan ini' : 'Draft balasan' }}
          <span :class="len(l, drafts[l.id] ?? '') > limit(l) ? 'over' : 'muted'">({{ len(l, drafts[l.id] ?? '') }}/{{ limit(l) }})</span></label>
        <textarea :id="`d-${l.id}`" v-model="drafts[l.id]" class="input" rows="3" />
      </div>
      <p v-else-if="l.draft" class="reply">↪ {{ l.draft }}</p>
      <div v-if="l.status === 'pending'" class="row">
        <button class="btn" :disabled="busy === l.id" @click="skip(l)">Lewati</button>
        <template v-if="manual(l)">
          <button class="btn" :disabled="!drafts[l.id]?.trim()" @click="copyAndOpen(l)">Salin draft &amp; buka Instagram</button>
          <button class="btn primary" :disabled="busy === l.id" @click="markDone(l)">Tandai sudah dibalas</button>
        </template>
        <button v-else class="btn primary" :disabled="busy === l.id || held(l) || !drafts[l.id]?.trim()" @click="send(l)">
          {{ busy === l.id ? 'Mengirim…' : 'Kirim balasan' }}
        </button>
      </div>
      <div v-else-if="l.status === 'queued'" class="row">
        <button class="btn" :disabled="busy === l.id" @click="unqueue(l)">Batalkan kirim</button>
      </div>
    </article>
    <Pagination :page="page" :per-page="PER_PAGE" :total="total" label="lead" @change="goTo" />
    <WatchList :suggestions="info?.suggestions ?? []" @change="loadInfo" />
  </div>
</template>

<style scoped>
.anchor { margin-bottom: -16px; } /* titik gulir tanpa menambah jarak grid */
.sources { list-style: none; margin: 0; padding: 0; display: grid; gap: 12px; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); }
.sources li { display: grid; gap: 4px; align-content: start; }
.tight { gap: 8px; }
.tabs { gap: 8px; }
.bulk { position: sticky; top: 8px; z-index: 2; padding: 12px 16px; }
.check { gap: 8px; font-weight: 500; }
input[type="checkbox"] { width: 18px; height: 18px; accent-color: var(--brand); }
.chip { font-size: 12px; background: var(--surface-2); padding: 2px 9px; border-radius: 999px; }
blockquote { margin: 0; padding: 10px 14px; border-left: 3px solid var(--accent); background: var(--surface-2); border-radius: 0 10px 10px 0; white-space: pre-wrap; }
.reply { margin: 0; white-space: pre-wrap; }
.small { font-size: 12px; }
.over { color: var(--bad-ink); font-weight: 600; }
.err { color: var(--bad-ink); margin: 0; }
</style>
