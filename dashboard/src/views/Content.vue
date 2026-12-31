<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { api, CHANNEL_LABEL, errText, fmtDay, type ContentRow, type Page } from '../api'
import StatusBadge from '../components/StatusBadge.vue'
import ContentDialog from '../components/ContentDialog.vue'
import Pagination from '../components/Pagination.vue'

const PER_PAGE = 20

const rows = ref<ContentRow[]>([])
const status = ref('')
const channel = ref('')
const days = ref(30)
const error = ref('')
const loading = ref(false)
const openId = ref<number | null>(null)
const page = ref(1)
const total = ref(0)
const list = ref<HTMLElement | null>(null)
let latest = 0

async function load() {
  const mine = ++latest // abaikan jawaban lama bila filter/halaman sudah berganti
  loading.value = true
  const q = new URLSearchParams({
    days: String(days.value), page: String(page.value), per_page: String(PER_PAGE),
  })
  if (status.value) q.set('status', status.value)
  if (channel.value) q.set('channel', channel.value)
  try {
    const r = await api.get<Page<ContentRow>>(`/content?${q}`)
    if (mine !== latest) return
    rows.value = r.items
    total.value = r.total
    page.value = r.page
    error.value = ''
  } catch (e) {
    if (mine === latest) error.value = errText(e)
  } finally {
    if (mine === latest) loading.value = false
  }
}
async function goTo(n: number) {
  page.value = n
  await load()
  list.value?.scrollIntoView({ block: 'start' })
}
watch([status, channel, days], () => { page.value = 1; load() })
onMounted(load)
</script>

<template>
  <div class="stack">
    <h1>Konten</h1>
    <div class="row filters" role="group" aria-label="Filter">
      <select v-model="status" class="input" aria-label="Status">
        <option value="">Semua status</option>
        <option value="draft">Menunggu</option>
        <option value="blocked">Diblokir</option>
        <option value="approved">Disetujui</option>
        <option value="published">Terbit</option>
        <option value="failed">Gagal</option>
        <option value="rejected">Dibuang</option>
      </select>
      <select v-model="channel" class="input" aria-label="Kanal">
        <option value="">Semua kanal</option>
        <option v-for="(l, c) in CHANNEL_LABEL" :key="c" :value="c">{{ l }}</option>
      </select>
      <select v-model.number="days" class="input" aria-label="Rentang waktu">
        <option :value="7">7 hari</option>
        <option :value="30">30 hari</option>
        <option :value="90">90 hari</option>
      </select>
    </div>

    <p v-if="error" class="card err" role="alert">{{ error }}</p>
    <div ref="list" class="card table-wrap">
      <table>
        <thead><tr><th>Tanggal</th><th>Kanal</th><th>Topik</th><th>Status</th></tr></thead>
        <tbody>
          <tr v-for="r in rows" :key="r.id" class="clickable" tabindex="0"
              @click="openId = r.id" @keydown.enter="openId = r.id">
            <td class="nowrap">{{ fmtDay(r.day) }}</td>
            <td class="nowrap">{{ CHANNEL_LABEL[r.channel] }}</td>
            <td>{{ r.topic }}<div v-if="r.issues.length" class="warn-text">{{ r.issues.length }} masalah ditemukan</div></td>
            <td><StatusBadge :status="r.status" /></td>
          </tr>
          <tr v-if="!rows.length && !loading"><td colspan="4" class="muted">Tidak ada konten untuk filter ini.</td></tr>
        </tbody>
      </table>
    </div>
    <Pagination :page="page" :per-page="PER_PAGE" :total="total" label="konten" @change="goTo" />
    <ContentDialog v-if="openId !== null" :id="openId" @close="openId = null" @changed="load" />
  </div>
</template>

<style scoped>
.filters .input { width: auto; min-width: 150px; }
.nowrap { white-space: nowrap; }
.err { color: var(--bad-ink); }
.warn-text { color: var(--warn-ink); font-size: 12px; }
</style>
