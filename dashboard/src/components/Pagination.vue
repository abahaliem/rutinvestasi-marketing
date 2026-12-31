<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ page: number; perPage: number; total: number; label: string }>()
const emit = defineEmits<{ change: [page: number] }>()

const pages = computed(() => Math.max(1, Math.ceil(props.total / props.perPage)))
const from = computed(() => (props.page - 1) * props.perPage + 1)
const to = computed(() => Math.min(props.page * props.perPage, props.total))
const num = (n: number) => n.toLocaleString('id-ID')

// Halaman pertama, terakhir, dan tetangga halaman aktif; 0 = celah (…).
const numbers = computed(() => {
  const shown = [...new Set([1, props.page - 1, props.page, props.page + 1, pages.value])]
    .filter((n) => n >= 1 && n <= pages.value)
    .sort((a, b) => a - b)
  return shown.flatMap((n, i) => {
    const gap = i ? n - shown[i - 1] : 1
    return gap === 1 ? [n] : gap === 2 ? [n - 1, n] : [0, n]
  })
})

// aria-disabled (bukan disabled) agar fokus keyboard tidak hilang di halaman pertama/terakhir.
function go(n: number) {
  if (n >= 1 && n <= pages.value && n !== props.page) emit('change', n)
}
</script>

<template>
  <nav v-if="pages > 1" class="row pager" :aria-label="`Halaman ${label}`">
    <span class="muted info" role="status">{{ from === to ? num(from) : `${num(from)}–${num(to)}` }} dari {{ num(total) }}</span>
    <span class="spacer" />
    <button type="button" class="btn small" :aria-disabled="page <= 1" @click="go(page - 1)">Sebelumnya</button>
    <template v-for="(n, i) in numbers" :key="n || `celah-${i}`">
      <span v-if="!n" class="muted" aria-hidden="true">…</span>
      <button v-else type="button" class="btn small n" :class="{ primary: n === page }"
        :aria-label="`Halaman ${n}`" :aria-current="n === page ? 'page' : undefined" @click="go(n)">{{ n }}</button>
    </template>
    <button type="button" class="btn small" :aria-disabled="page >= pages" @click="go(page + 1)">Berikutnya</button>
  </nav>
</template>

<style scoped>
.pager { gap: 6px; }
.info { font-size: 13px; font-variant-numeric: tabular-nums; }
.n { min-width: 34px; justify-content: center; font-variant-numeric: tabular-nums; }
.btn[aria-disabled="true"] { opacity: 0.55; cursor: not-allowed; }
.btn[aria-disabled="true"]:hover { background: var(--surface); }
@media (max-width: 640px) {
  .info { flex-basis: 100%; }
  .spacer { display: none; }
  .pager .btn { padding-inline: 8px; }
}
@media (pointer: coarse) { .pager .btn { min-height: 44px; min-width: 44px; } }
</style>
