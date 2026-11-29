<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { api, errText, fmtTime, notify, type Lead } from '../api'
import StatusBadge from '../components/StatusBadge.vue'

const leads = ref<Lead[]>([])
const status = ref('pending')
const drafts = ref<Record<number, string>>({})
const busy = ref<number | null>(null)
const error = ref('')

const xLen = (t: string) => t.replace(/https?:\/\/\S+/g, 'x'.repeat(23)).length

async function load() {
  try {
    leads.value = await api.get<Lead[]>(`/leads${status.value ? `?status=${status.value}` : '?status='}`)
    drafts.value = Object.fromEntries(leads.value.map((l) => [l.id, l.draft]))
    error.value = ''
  } catch (e) {
    error.value = errText(e)
  }
}

async function send(l: Lead) {
  busy.value = l.id
  try {
    if (drafts.value[l.id] !== l.draft) await api.put(`/leads/${l.id}`, { draft: drafts.value[l.id] })
    const r = await api.post<{ message: string }>(`/leads/${l.id}/send`)
    notify(r.message)
    await load()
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
    await load()
  } catch (e) {
    notify(errText(e), true)
  } finally {
    busy.value = null
  }
}

watch(status, load)
onMounted(load)
</script>

<template>
  <div class="stack">
    <div class="row">
      <h1>Lead</h1>
      <span class="spacer" />
      <select v-model="status" class="input narrow" aria-label="Status lead">
        <option value="pending">Menunggu balasan</option>
        <option value="replied">Sudah dibalas</option>
        <option value="rejected">Dilewati</option>
        <option value="skipped">Tidak relevan</option>
        <option value="">Semua</option>
      </select>
    </div>
    <p class="muted">
      Balasan ke orang yang tidak menyapa akun kita selalu dikirim manual dari sini atau dari Telegram,
      sesuai aturan otomasi X. Mention ke akun kita dibalas otomatis.
    </p>
    <p v-if="error" class="card err" role="alert">{{ error }}</p>
    <p v-if="!leads.length && !error" class="card muted">Tidak ada lead di daftar ini.</p>

    <article v-for="l in leads" :key="l.id" class="card stack lead">
      <div class="row">
        <strong>@{{ l.author }}</strong>
        <span class="chip">{{ l.kind === 'mention' ? 'Mention' : 'Pencarian' }}</span>
        <span class="chip">Skor {{ l.score }}/10</span>
        <StatusBadge :status="l.status" />
        <span class="spacer" />
        <span class="muted small">{{ fmtTime(l.created_at) }}</span>
        <a :href="l.url" target="_blank" rel="noopener noreferrer">Buka di X ↗</a>
      </div>
      <blockquote>{{ l.text }}</blockquote>
      <p v-if="l.reason" class="muted small">Alasan AI: {{ l.reason }}</p>
      <div v-if="l.status === 'pending'" class="field">
        <label :for="`d-${l.id}`">Draft balasan
          <span :class="xLen(drafts[l.id] ?? '') > 280 ? 'over' : 'muted'">({{ xLen(drafts[l.id] ?? '') }}/280)</span></label>
        <textarea :id="`d-${l.id}`" v-model="drafts[l.id]" class="input" rows="3" />
      </div>
      <p v-else-if="l.draft" class="reply">↪ {{ l.draft }}</p>
      <div v-if="l.status === 'pending'" class="row">
        <button class="btn" :disabled="busy === l.id" @click="skip(l)">Lewati</button>
        <button class="btn primary" :disabled="busy === l.id || !drafts[l.id]?.trim()" @click="send(l)">
          {{ busy === l.id ? 'Mengirim…' : 'Kirim balasan' }}
        </button>
      </div>
    </article>
  </div>
</template>

<style scoped>
.narrow { width: auto; }
.chip { font-size: 12px; background: var(--surface-2); padding: 2px 9px; border-radius: 999px; }
blockquote { margin: 0; padding: 10px 14px; border-left: 3px solid var(--accent); background: var(--surface-2); border-radius: 0 10px 10px 0; white-space: pre-wrap; }
.reply { margin: 0; white-space: pre-wrap; }
.small { font-size: 12px; }
.over { color: var(--bad-ink); font-weight: 600; }
.err { color: var(--bad-ink); }
</style>
