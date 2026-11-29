<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { api, CHANNEL_LABEL, errText, fmtDay, notify, type ContentDetail } from '../api'
import StatusBadge from './StatusBadge.vue'

const props = defineProps<{ id: number }>()
const emit = defineEmits<{ close: []; changed: [] }>()

const dlg = ref<HTMLDialogElement | null>(null)
const item = ref<ContentDetail | null>(null)
const draft = ref<any>(null)
const busy = ref(false)
const videoUrl = ref('')

const editable = computed(() => item.value && item.value.status !== 'published')
const dirty = computed(() => item.value && JSON.stringify(draft.value) !== JSON.stringify(item.value.payload))

// Perkiraan panjang menurut X: URL dihitung 23 karakter.
const xLen = (t: string) => t.replace(/https?:\/\/\S+/g, 'x'.repeat(23)).length

async function load() {
  item.value = await api.get<ContentDetail>(`/content/${props.id}`)
  // salinan biasa: structuredClone gagal pada proxy reaktif Vue
  draft.value = JSON.parse(JSON.stringify(item.value.payload))
  if (item.value.has_video) {
    try { videoUrl.value = await api.blobUrl(`/content/${props.id}/video`) } catch { videoUrl.value = '' }
  }
}

async function act(fn: () => Promise<unknown>, ok: string) {
  busy.value = true
  try {
    await fn()
    notify(ok)
    emit('changed')
    await load()
  } catch (e) {
    notify(errText(e), true)
  } finally {
    busy.value = false
  }
}

const save = () => act(() => api.put(`/content/${props.id}`, { payload: draft.value }), 'Perubahan disimpan dan diperiksa ulang')
const approve = () => act(() => api.post(`/content/${props.id}/approve`), 'Disetujui, terbit sesuai jadwal')
const reject = () => act(() => api.post(`/content/${props.id}/reject`), 'Konten dibuang')
const publishNow = () => {
  if (!confirm('Terbitkan konten ini sekarang ke platform?')) return
  act(() => api.post(`/content/${props.id}/publish`), 'Penerbitan dimulai')
}

function close() { dlg.value?.close() }

onMounted(async () => {
  dlg.value?.showModal()
  try { await load() } catch (e) { notify(errText(e), true); close() }
})
onUnmounted(() => { if (videoUrl.value) URL.revokeObjectURL(videoUrl.value) })
</script>

<template>
  <dialog ref="dlg" class="sheet" closedby="any" aria-labelledby="cd-title" @close="emit('close')">
    <div class="head row">
      <div>
        <h2 id="cd-title">{{ item ? CHANNEL_LABEL[item.channel] : 'Memuat…' }}</h2>
        <span v-if="item" class="muted">{{ fmtDay(item.day) }} · {{ item.topic }}</span>
      </div>
      <span class="spacer" />
      <StatusBadge v-if="item" :status="item.status" />
      <button class="btn small" aria-label="Tutup" @click="close">✕</button>
    </div>

    <div v-if="item && draft" class="body">
      <div v-if="item.issues.length" class="issues" role="alert">
        <strong>Ditahan pemeriksa otomatis:</strong>
        <ul><li v-for="i in item.issues" :key="i">{{ i }}</li></ul>
      </div>
      <p v-if="item.error" class="issues">Error terakhir: {{ item.error }}</p>
      <p v-if="item.external_id" class="muted">ID/URL terbit: {{ item.external_id }}</p>

      <!-- Artikel -->
      <template v-if="item.channel === 'article'">
        <div class="field"><label for="a-title">Judul</label>
          <input id="a-title" v-model="draft.title" class="input" :disabled="!editable" /></div>
        <div class="field"><label for="a-meta">Meta description <span class="muted">({{ draft.meta_description.length }}/160)</span></label>
          <textarea id="a-meta" v-model="draft.meta_description" class="input" rows="2" :disabled="!editable" /></div>
        <div class="field"><label for="a-slug">Slug</label>
          <input id="a-slug" v-model="draft.slug" class="input" :disabled="!editable" /></div>
        <div class="field"><label for="a-body">Isi (Markdown)</label>
          <textarea id="a-body" v-model="draft.markdown" class="input mono" rows="16" :disabled="!editable" /></div>
      </template>

      <!-- Thread X -->
      <template v-else-if="item.channel === 'x_thread'">
        <div v-for="(_, i) in draft.posts" :key="i" class="field">
          <label :for="`p-${i}`">Post {{ i + 1 }}
            <span :class="xLen(draft.posts[i]) > 280 ? 'over' : 'muted'">({{ xLen(draft.posts[i]) }}/280)</span></label>
          <div class="row nowrap">
            <textarea :id="`p-${i}`" v-model="draft.posts[i]" class="input" rows="3" :disabled="!editable" />
            <button v-if="editable && draft.posts.length > 3" class="btn small danger" :aria-label="`Hapus post ${i + 1}`"
              @click="draft.posts.splice(i, 1)">✕</button>
          </div>
        </div>
        <button v-if="editable" class="btn small add" @click="draft.posts.push('')">+ Tambah post</button>
      </template>

      <!-- TikTok -->
      <template v-else>
        <video v-if="videoUrl" :src="videoUrl" controls playsinline class="video" />
        <p v-else class="muted">Video dirender otomatis saat konten dibuat atau sebelum terbit.</p>
        <div class="field"><label for="t-hook">Hook (2 detik pertama)</label>
          <input id="t-hook" v-model="draft.hook" class="input" :disabled="!editable" /></div>
        <fieldset v-for="(sc, i) in draft.scenes" :key="i" class="scene">
          <legend>Adegan {{ i + 1 }}</legend>
          <div class="field"><label :for="`s-n-${i}`">Narasi</label>
            <textarea :id="`s-n-${i}`" v-model="sc.narration" class="input" rows="2" :disabled="!editable" /></div>
          <div class="field"><label :for="`s-t-${i}`">Teks di layar</label>
            <input :id="`s-t-${i}`" v-model="sc.on_screen_text" class="input" :disabled="!editable" /></div>
        </fieldset>
        <div class="field"><label for="t-cap">Caption</label>
          <textarea id="t-cap" v-model="draft.caption" class="input" rows="2" :disabled="!editable" /></div>
        <div class="field"><label for="t-tags">Hashtag (pisahkan dengan spasi)</label>
          <input id="t-tags" class="input" :disabled="!editable" :value="draft.hashtags.join(' ')"
            @change="draft.hashtags = ($event.target as HTMLInputElement).value.split(/\s+/).map((h: string) => h.replace(/^#/, '')).filter(Boolean)" /></div>
      </template>
    </div>

    <div v-if="item && editable" class="foot row">
      <button class="btn danger" :disabled="busy" @click="reject">Buang</button>
      <span class="spacer" />
      <button class="btn" :disabled="busy || !dirty" @click="save">Simpan</button>
      <button v-if="item.status !== 'approved'" class="btn" :disabled="busy || !!dirty || item.issues.length > 0" @click="approve">Setujui</button>
      <button class="btn primary" :disabled="busy || !!dirty || item.issues.length > 0" @click="publishNow">Terbitkan sekarang</button>
    </div>
  </dialog>
</template>

<style scoped>
.issues { background: var(--warn-soft); color: var(--warn-ink); border-radius: 10px; padding: 12px 14px; margin: 0; }
.issues ul { margin: 6px 0 0; padding-left: 18px; }
.add { justify-self: start; }
.mono { font-family: ui-monospace, monospace; font-size: 13px; }
.over { color: var(--bad-ink); font-weight: 600; }
.nowrap { flex-wrap: nowrap; align-items: flex-start; }
.scene { border: 1px solid var(--line); border-radius: 10px; padding: 12px; display: grid; gap: 10px; margin: 0; }
.scene legend { padding: 0 6px; font-weight: 500; }
.video { width: min(260px, 100%); aspect-ratio: 9 / 16; border-radius: 12px; background: #000; justify-self: center; }
</style>
