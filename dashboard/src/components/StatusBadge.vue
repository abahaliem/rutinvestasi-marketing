<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ status: string }>()

// Status tidak pernah hanya warna: selalu ada ikon + label.
const MAP: Record<string, { label: string; icon: string; tone: string }> = {
  draft: { label: 'Menunggu', icon: '◷', tone: 'info' },
  approved: { label: 'Disetujui', icon: '✓', tone: 'info' },
  blocked: { label: 'Diblokir', icon: '⛔', tone: 'warn' },
  published: { label: 'Terbit', icon: '●', tone: 'ok' },
  failed: { label: 'Gagal', icon: '✕', tone: 'bad' },
  rejected: { label: 'Dibuang', icon: '–', tone: 'muted' },
  pending: { label: 'Menunggu', icon: '◷', tone: 'info' },
  queued: { label: 'Antre kirim', icon: '⧗', tone: 'info' },
  replied: { label: 'Dibalas', icon: '●', tone: 'ok' },
  skipped: { label: 'Tidak relevan', icon: '–', tone: 'muted' },
  new: { label: 'Baru', icon: '◷', tone: 'info' },
  connected: { label: 'Terhubung', icon: '●', tone: 'ok' },
  active: { label: 'Aktif', icon: '●', tone: 'ok' },
  off: { label: 'Mati', icon: '–', tone: 'muted' },
  disconnected: { label: 'Belum login', icon: '!', tone: 'warn' },
}
const s = computed(() => MAP[props.status] ?? { label: props.status, icon: '•', tone: 'muted' })
</script>

<template>
  <span class="badge" :class="s.tone"><span aria-hidden="true">{{ s.icon }}</span>{{ s.label }}</span>
</template>

<style scoped>
.badge {
  display: inline-flex; align-items: center; gap: 5px; white-space: nowrap;
  font-size: 12px; font-weight: 500; padding: 2px 9px; border-radius: 999px;
}
.ok { background: var(--ok-soft); color: var(--ok-ink); }
.warn { background: var(--warn-soft); color: var(--warn-ink); }
.bad { background: var(--bad-soft); color: var(--bad-ink); }
.info { background: var(--info-soft); color: var(--info-ink); }
.muted { background: var(--surface-2); color: var(--muted); }
</style>
