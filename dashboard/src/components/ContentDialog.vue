<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { api, ask, CHANNEL_LABEL, errText, fmtDay, notify, type ContentDetail } from '../api'
import StatusBadge from './StatusBadge.vue'

const props = defineProps<{ id: number }>()
const emit = defineEmits<{ close: []; changed: [] }>()

const dlg = ref<HTMLDialogElement | null>(null)
const item = ref<ContentDetail | null>(null)
const draft = ref<any>(null)
const busy = ref(false)
const videoUrl = ref('')
const imageUrl = ref('')

const editable = computed(() => item.value && item.value.status !== 'published')
const dirty = computed(() => item.value && JSON.stringify(draft.value) !== JSON.stringify(item.value.payload))

// Perkiraan panjang menurut X: URL dihitung 23 karakter.
const xLen = (t: string) => t.replace(/https?:\/\/\S+/g, 'x'.repeat(23)).length
// Batas per post: X 280 (URL dihitung 23), Threads 500 karakter biasa.
const isThreads = computed(() => item.value?.channel.startsWith('threads') ?? false)
const postLimit = computed(() => (isThreads.value ? 500 : 280))
const postLen = (t: string) => (isThreads.value ? t.length : xLen(t))
const minPosts = computed(() => (isThreads.value ? 1 : 3))
const setTags = (e: Event) => {
  draft.value.hashtags = (e.target as HTMLInputElement).value.split(/\s+/).map((h: string) => h.replace(/^#/, '')).filter(Boolean)
}

// Instagram dan Facebook bisa terbit sebagai foto (gambar harian) atau video.
const isNoonScript = computed(() => item.value?.channel === 'video_siang')
const canBeImage = (ch: string) => ch === 'instagram' || ch === 'facebook'

async function load() {
  item.value = await api.get<ContentDetail>(`/content/${props.id}`)
  // salinan biasa: structuredClone gagal pada proxy reaktif Vue
  if (canBeImage(item.value.channel) && !item.value.payload.format) item.value.payload.format = 'image'
  draft.value = JSON.parse(JSON.stringify(item.value.payload))
  if (item.value.has_image && !imageUrl.value) {
    try { imageUrl.value = await api.blobUrl(`/content/${props.id}/image`) } catch { imageUrl.value = '' }
  }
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
const publishNow = async () => {
  if (!(await ask({ title: 'Terbitkan sekarang?', body: 'Konten ini langsung dikirim ke platform.', ok: 'Terbitkan' }))) return
  act(() => api.post(`/content/${props.id}/publish`), 'Penerbitan dimulai')
}

function close() { dlg.value?.close() }

onMounted(async () => {
  dlg.value?.showModal()
  try { await load() } catch (e) { notify(errText(e), true); close() }
})
onUnmounted(() => {
  if (videoUrl.value) URL.revokeObjectURL(videoUrl.value)
  if (imageUrl.value) URL.revokeObjectURL(imageUrl.value)
})
const asImage = computed(() => !!item.value && (item.value.channel.endsWith('_pagi') && !isThreads.value
  || canBeImage(item.value.channel) && (draft.value?.format ?? 'image') === 'image'))
const showImage = computed(() => item.value && ['article', 'x_thread', 'threads'].includes(item.value.channel) || asImage.value)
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
        <strong>{{ item.status === 'blocked' ? 'Ditahan pemeriksa otomatis:' : 'Catatan pemeriksa otomatis:' }}</strong>
        <ul><li v-for="i in item.issues" :key="i">{{ i }}</li></ul>
      </div>
      <p v-if="item.error" class="issues">Error terakhir: {{ item.error }}</p>
      <p v-if="item.external_id" class="muted">ID/URL terbit: {{ item.external_id }}</p>

      <figure v-if="showImage" class="cover" :class="{ portrait: item.channel.startsWith('instagram') }">
        <img v-if="imageUrl" :src="imageUrl" :alt="item.image?.alt_text || ''" />
        <p v-else class="muted">Gambar dibuat otomatis saat konten dibuat.</p>
        <figcaption v-if="item.image" class="muted">
          <template v-if="item.channel.startsWith('instagram')">Versi tegak khusus Instagram.</template>
          <template v-else>Gambar dipakai bersama artikel, X, Threads, dan Facebook.</template>
          <span v-if="item.image.alt_text"> Teks alternatif: {{ item.image.alt_text }}</span>
          <span v-if="item.image.credit"> · {{ item.image.credit }}</span>
        </figcaption>
      </figure>

      <!-- Artikel -->
      <template v-if="item.channel === 'article'">
        <div class="field"><label for="a-title">Judul</label>
          <input id="a-title" v-model="draft.title" class="input" :disabled="!editable" /></div>
        <div class="field"><label for="a-meta">Meta description <span class="muted">({{ draft.meta_description.length }}/160)</span></label>
          <textarea id="a-meta" v-model="draft.meta_description" class="input" rows="2" :disabled="!editable" /></div>
        <div class="field"><label for="a-slug">Slug</label>
          <input id="a-slug" v-model="draft.slug" class="input" :disabled="!editable" /></div>
        <div v-if="'focus_keyword' in draft" class="field"><label for="a-kw">Kata kunci utama (SEO)</label>
          <input id="a-kw" v-model="draft.focus_keyword" class="input" :disabled="!editable" /></div>
        <div class="field"><label for="a-body">Isi (Markdown)</label>
          <textarea id="a-body" v-model="draft.markdown" class="input mono" rows="16" :disabled="!editable" /></div>
      </template>

      <!-- Thread X / Threads -->
      <template v-else-if="item.channel === 'x_thread' || isThreads">
        <div v-for="(_, i) in draft.posts" :key="i" class="field">
          <label :for="`p-${i}`">Post {{ i + 1 }}
            <span :class="postLen(draft.posts[i]) > postLimit ? 'over' : 'muted'">({{ postLen(draft.posts[i]) }}/{{ postLimit }})</span></label>
          <div class="row nowrap">
            <textarea :id="`p-${i}`" v-model="draft.posts[i]" class="input" rows="3" :disabled="!editable" />
            <button v-if="editable && draft.posts.length > minPosts" class="btn small danger" :aria-label="`Hapus post ${i + 1}`"
              @click="draft.posts.splice(i, 1)">✕</button>
          </div>
        </div>
        <button v-if="editable" class="btn small add" @click="draft.posts.push('')">+ Tambah post</button>
      </template>

      <!-- Skrip video: TikTok (malam) dan video siang -->
      <template v-else-if="item.channel === 'tiktok' || isNoonScript">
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
            @change="setTags" /></div>
      </template>

      <!-- Instagram / Facebook (foto atau video) dan YouTube Shorts: video sama dengan TikTok -->
      <template v-else>
        <div v-if="canBeImage(item.channel)" class="field"><label for="v-format">Terbit sebagai</label>
          <select id="v-format" v-model="draft.format" class="input" :disabled="!editable">
            <option value="image">Foto (gambar harian)</option>
            <option value="video" :disabled="!item.video_enabled">Video{{ item.video_enabled ? '' : ' (dimatikan)' }}</option>
          </select></div>
        <template v-if="!asImage">
          <video v-if="videoUrl" :src="videoUrl" controls playsinline class="video" />
          <p class="muted">{{ item.channel.endsWith('_siang') ? 'Ubah narasi atau teks layar di Naskah video siang.' : 'Video sama dengan Video TikTok hari ini. Ubah narasi atau teks layar di konten TikTok.' }}</p>
        </template>
        <div v-if="item.channel === 'youtube'" class="field"><label for="v-title">Judul
            <span :class="draft.title.length > 100 ? 'over' : 'muted'">({{ draft.title.length }}/100)</span></label>
          <input id="v-title" v-model="draft.title" class="input" :disabled="!editable" /></div>
        <div class="field"><label for="v-cap">{{ item.channel === 'youtube' ? 'Deskripsi' : 'Caption' }}</label>
          <textarea id="v-cap" v-model="draft.caption" class="input" rows="3" :disabled="!editable" /></div>
        <div class="field"><label for="v-tags">Hashtag (pisahkan dengan spasi)</label>
          <input id="v-tags" class="input" :disabled="!editable" :value="draft.hashtags.join(' ')" @change="setTags" /></div>
      </template>
    </div>

    <div v-if="item && editable" class="foot row">
      <button class="btn danger" :disabled="busy" @click="reject">Buang</button>
      <span class="spacer" />
      <button class="btn" :disabled="busy || !dirty" @click="save">Simpan</button>
      <button v-if="item.status !== 'approved'" class="btn" :disabled="busy || !!dirty || item.status === 'blocked'" @click="approve">Setujui</button>
      <button v-if="!isNoonScript" class="btn primary" :disabled="busy || !!dirty || item.status === 'blocked'" @click="publishNow">Terbitkan sekarang</button>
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
.cover { margin: 0; display: grid; gap: 8px; }
.cover img { width: 100%; aspect-ratio: 16 / 9; object-fit: cover; border-radius: 12px; border: 1px solid var(--line); }
.cover.portrait img { aspect-ratio: auto; max-width: 360px; }
.cover figcaption { font-size: 12px; }
.video { width: min(260px, 100%); aspect-ratio: 9 / 16; border-radius: 12px; background: #000; justify-self: center; }
</style>
