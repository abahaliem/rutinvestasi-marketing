<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { api, CHANNEL_LABEL, errText, fmtDay, type ContentRow } from '../api'
import StatusBadge from '../components/StatusBadge.vue'
import ContentDialog from '../components/ContentDialog.vue'

const rows = ref<ContentRow[]>([])
const status = ref('')
const channel = ref('')
const days = ref(30)
const error = ref('')
const loading = ref(false)
const openId = ref<number | null>(null)

async function load() {
  loading.value = true
  const q = new URLSearchParams({ days: String(days.value) })
  if (status.value) q.set('status', status.value)
  if (channel.value) q.set('channel', channel.value)
  try {
    rows.value = await api.get<ContentRow[]>(`/content?${q}`)
    error.value = ''
  } catch (e) {
    error.value = errText(e)
  } finally {
    loading.value = false
  }
}
watch([status, channel, days], load)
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
    <div class="card table-wrap">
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
    <ContentDialog v-if="openId !== null" :id="openId" @close="openId = null" @changed="load" />
  </div>
</template>

<style scoped>
.filters .input { width: auto; min-width: 150px; }
.nowrap { white-space: nowrap; }
.err { color: var(--bad-ink); }
.warn-text { color: var(--warn-ink); font-size: 12px; }
</style>
