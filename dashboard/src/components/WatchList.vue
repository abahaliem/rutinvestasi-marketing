<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api, ask, errText, notify, type WatchIn } from '../api'
import { usePaged } from '../paged'
import Pagination from './Pagination.vue'

interface Watch { id: number; platform: 'x' | 'threads' | 'youtube' | 'bluesky'; handle: string; label: string; active: number }

defineProps<{ suggestions: WatchIn[] }>()
const emit = defineEmits<{ change: [] }>()

const items = ref<Watch[]>([])
const { page, shown, perPage, go } = usePaged(() => items.value, 10)
const platform = ref<Watch['platform']>('youtube')
const handle = ref('')
const label = ref('')
const busy = ref(false)
const PLATFORM: Record<string, string> = { x: 'X', threads: 'Threads', youtube: 'YouTube', bluesky: 'Bluesky' }
const HINT: Record<string, string> = {
  youtube: '@namachannel atau link channel',
  threads: 'username Threads atau link profil',
  x: 'username X atau link profil',
  bluesky: 'handle Bluesky (mis. nama.bsky.social) atau link profil',
}

async function load() {
  try { items.value = await api.get<Watch[]>('/watchlist') } catch (e) { notify(errText(e), true) }
}
async function save(w: WatchIn) {
  busy.value = true
  try {
    items.value = await api.post<Watch[]>('/watchlist', w)
    notify('Akun ditambahkan ke pantauan')
    emit('change')
    return true
  } catch (e) {
    notify(errText(e), true)
    return false
  } finally {
    busy.value = false
  }
}
async function add() {
  if (await save({ platform: platform.value, handle: handle.value, label: label.value })) handle.value = label.value = ''
}
async function toggle(w: Watch) {
  try { items.value = await api.patch<Watch[]>(`/watchlist/${w.id}`, { active: !w.active }) } catch (e) { notify(errText(e), true) }
}
async function remove(w: Watch) {
  if (!(await ask({ title: `Hapus ${w.label || w.handle} dari pantauan?`, ok: 'Hapus', danger: true }))) return
  try { items.value = await api.del<Watch[]>(`/watchlist/${w.id}`); emit('change') } catch (e) { notify(errText(e), true) }
}
onMounted(load)
</script>

<template>
  <section class="card stack">
    <div>
      <h2>Akun yang dipantau</h2>
      <p class="muted small">
        Dicek tiap 2 jam. Sistem menyiapkan draft komentar kita (paling banyak satu per akun per hari) dan draft
        balasan untuk pertanyaan orang di sana. Semua menunggu persetujuanmu.
      </p>
    </div>
    <form class="row add" @submit.prevent="add">
      <select v-model="platform" class="input w-auto" aria-label="Platform">
        <option value="youtube">YouTube</option>
        <option value="threads">Threads</option>
        <option value="x">X</option>
        <option value="bluesky">Bluesky</option>
      </select>
      <input v-model="handle" class="input grow" :placeholder="HINT[platform]" aria-label="Username atau link" required />
      <input v-model="label" class="input w-label" placeholder="Nama (opsional)" aria-label="Nama tampilan" />
      <button class="btn primary" :disabled="busy || !handle.trim()">Tambah</button>
    </form>
    <div v-if="suggestions.length" class="row">
      <span class="muted small flat">Saran channel YouTube:</span>
      <button v-for="w in suggestions" :key="w.handle" class="btn small" :disabled="busy" @click="save(w)">+ {{ w.label }}</button>
    </div>
    <p v-if="!items.length" class="muted small">Belum ada akun. Tambahkan channel atau akun investasi yang ingin dipantau.</p>
    <ul v-else class="list">
      <li v-for="w in shown" :key="w.id" class="row" :class="{ off: !w.active }">
        <span class="chip">{{ PLATFORM[w.platform] }}</span>
        <strong>{{ w.label || w.handle }}</strong>
        <span v-if="w.label" class="muted small">{{ w.handle }}</span>
        <span class="spacer" />
        <button class="btn small" @click="toggle(w)">{{ w.active ? 'Jeda' : 'Aktifkan' }}</button>
        <button class="btn small danger" :aria-label="`Hapus ${w.label || w.handle}`" @click="remove(w)">Hapus</button>
      </li>
    </ul>
    <Pagination :page="page" :per-page="perPage" :total="items.length" label="akun yang dipantau" @change="go" />
  </section>
</template>

<style scoped>
.small { font-size: 12px; margin: 4px 0 0; }
.flat { margin: 0; }
.add { flex-wrap: wrap; }
.w-auto { width: auto; }
.grow { flex: 1; min-width: 200px; }
.w-label { width: 180px; }
.list { list-style: none; margin: 0; padding: 0; display: grid; gap: 8px; }
.list li { padding: 8px 0; border-bottom: 1px solid var(--line); }
.off { opacity: 0.55; }
.chip { font-size: 12px; background: var(--surface-2); padding: 2px 9px; border-radius: 999px; }
</style>
