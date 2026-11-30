<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api, ask, errText, notify } from '../api'

interface AIView {
  llm_provider: string; llm_base_url: string; llm_model: string; llm_filter_model: string
  api_key_set: boolean; api_key_hint: string; from_dashboard: string[]
}

// Endpoint siap pakai untuk penyedia OpenAI-compatible.
const PRESETS = [
  { name: 'OpenAI', url: 'https://api.openai.com/v1', model: 'gpt-5' },
  { name: 'Google Gemini', url: 'https://generativelanguage.googleapis.com/v1beta/openai', model: 'gemini-2.5-pro' },
  { name: 'DeepSeek', url: 'https://api.deepseek.com/v1', model: 'deepseek-chat' },
  { name: 'Groq', url: 'https://api.groq.com/openai/v1', model: 'llama-3.3-70b-versatile' },
  { name: 'OpenRouter', url: 'https://openrouter.ai/api/v1', model: '' },
  { name: 'Ollama (lokal)', url: 'http://127.0.0.1:11434/v1', model: 'llama3.1' },
]

const view = ref<AIView | null>(null)
const form = ref({ llm_provider: 'anthropic', llm_base_url: '', llm_model: '', llm_filter_model: '' })
const newKey = ref('')
const busy = ref(false)
const test = ref<{ ok: boolean; message: string } | null>(null)
const isClaude = computed(() => form.value.llm_provider === 'anthropic')

function fill(v: AIView) {
  view.value = v
  form.value = { llm_provider: v.llm_provider, llm_base_url: v.llm_base_url, llm_model: v.llm_model, llm_filter_model: v.llm_filter_model }
}
async function load() {
  try { fill(await api.get<AIView>('/settings/ai')) } catch (e) { notify(errText(e), true) }
}
function pickProvider() {
  if (isClaude.value) {
    form.value.llm_base_url = ''
    form.value.llm_model = 'claude-opus-5-5'
    form.value.llm_filter_model = 'claude-haiku-5-5'
  }
}
function applyPreset(e: Event) {
  const p = PRESETS.find((x) => x.name === (e.target as HTMLSelectElement).value)
  if (!p) return
  form.value.llm_base_url = p.url
  if (p.model) form.value.llm_model = p.model
  if (p.model) form.value.llm_filter_model = p.model
}
async function save(clearKey = false) {
  busy.value = true
  test.value = null
  try {
    const body: Record<string, unknown> = { ...form.value }
    if (clearKey) body.llm_api_key = ''
    else if (newKey.value.trim()) body.llm_api_key = newKey.value.trim()
    fill(await api.put<AIView>('/settings/ai', body))
    newKey.value = ''
    notify(clearKey ? 'API key dihapus' : 'Pengaturan AI disimpan')
  } catch (e) {
    notify(errText(e), true)
  } finally {
    busy.value = false
  }
}
async function resetToEnv() {
  if (!(await ask({ title: 'Kembali ke pengaturan .env?', body: 'Semua pengaturan AI yang disimpan dari dashboard akan dihapus.',
    ok: 'Hapus pengaturan', danger: true }))) return
  try { fill(await api.del<AIView>('/settings/ai')); notify('Kembali memakai .env') } catch (e) { notify(errText(e), true) }
}
async function runTest() {
  busy.value = true
  test.value = null
  try { test.value = await api.post<{ ok: boolean; message: string }>('/settings/ai/test') } catch (e) { notify(errText(e), true) }
  finally { busy.value = false }
}
onMounted(load)
</script>

<template>
  <section class="card stack">
    <div>
      <h2>AI</h2>
      <p class="muted small">
        Dipakai untuk membuat konten, membalas komentar, dan menilai lead. Nilai di sini menimpa <code>.env</code>
        dan langsung berlaku tanpa restart. API key disimpan di database server dan tidak pernah ditampilkan lagi.
      </p>
    </div>

    <form v-if="view" class="grid" @submit.prevent="save()">
      <div class="field">
        <label for="ai-provider">Penyedia</label>
        <select id="ai-provider" v-model="form.llm_provider" class="input" @change="pickProvider">
          <option value="anthropic">Claude (Anthropic)</option>
          <option value="openai_compatible">OpenAI-compatible (OpenAI, Gemini, DeepSeek, Groq, OpenRouter, Ollama)</option>
        </select>
      </div>

      <div v-if="!isClaude" class="field">
        <label for="ai-preset">Isi cepat endpoint</label>
        <select id="ai-preset" class="input" @change="applyPreset">
          <option value="">Pilih penyedia…</option>
          <option v-for="p in PRESETS" :key="p.name" :value="p.name">{{ p.name }}</option>
        </select>
      </div>

      <div class="field full">
        <label for="ai-url">Endpoint {{ isClaude ? '(opsional, kosongkan untuk API resmi Claude)' : '' }}</label>
        <input id="ai-url" v-model="form.llm_base_url" class="input mono" :required="!isClaude"
          :placeholder="isClaude ? 'https://api.anthropic.com' : 'https://api.openai.com/v1'" />
      </div>

      <div class="field full">
        <label for="ai-key">API key</label>
        <input id="ai-key" v-model="newKey" type="password" class="input mono" autocomplete="off"
          :placeholder="view.api_key_set ? `Tersimpan ${view.api_key_hint} — isi untuk mengganti` : 'Tempel API key di sini'" />
        <span class="muted small">
          <template v-if="view.api_key_set">
            Key {{ view.from_dashboard.includes('llm_api_key') ? 'dari dashboard' : 'dari .env' }} sudah terpasang.
          </template>
          <template v-else>Belum ada API key. Ollama lokal boleh dikosongkan.</template>
        </span>
      </div>

      <div class="field">
        <label for="ai-model">Model penulis</label>
        <input id="ai-model" v-model="form.llm_model" class="input mono" required />
      </div>
      <div class="field">
        <label for="ai-filter">Model penyaring lead (lebih murah)</label>
        <input id="ai-filter" v-model="form.llm_filter_model" class="input mono" placeholder="sama dengan model penulis" />
      </div>

      <div class="row full actions">
        <button class="btn primary" :disabled="busy">Simpan</button>
        <button type="button" class="btn" :disabled="busy" @click="runTest">{{ busy ? 'Memeriksa…' : 'Tes koneksi' }}</button>
        <span class="spacer" />
        <button v-if="view.from_dashboard.includes('llm_api_key')" type="button" class="btn danger" :disabled="busy"
          @click="save(true)">Hapus API key</button>
        <button v-if="view.from_dashboard.length" type="button" class="btn" :disabled="busy" @click="resetToEnv">Kembali ke .env</button>
      </div>
      <p v-if="test" class="full test" :class="test.ok ? 'ok' : 'bad'" role="status">
        <span aria-hidden="true">{{ test.ok ? '●' : '✕' }}</span> {{ test.message }}
      </p>
    </form>
    <p v-else class="muted">Memuat…</p>
  </section>
</template>

<style scoped>
.small { font-size: 12px; margin: 4px 0 0; }
.grid { display: grid; gap: 14px; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); }
.full { grid-column: 1 / -1; }
.mono { font-family: ui-monospace, monospace; font-size: 13px; }
.actions { gap: 8px; }
.test { margin: 0; padding: 10px 12px; border-radius: 10px; }
.test.ok { background: var(--ok-soft); color: var(--ok-ink); }
.test.bad { background: var(--bad-soft); color: var(--bad-ink); }
</style>
