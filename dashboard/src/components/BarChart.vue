<script setup lang="ts">
// Grafik batang satu seri: jumlah konten terbit per hari (14 hari).
// Satu seri -> tanpa legenda (judul yang menamai), batang tipis, ujung atas membulat 4px,
// grid samar, tooltip saat hover/fokus, dan tabel alternatif untuk pembaca layar.
import { computed, ref } from 'vue'
import { fmtDay } from '../api'

const props = defineProps<{ data: { day: string; count: number }[] }>()

const W = 640, H = 200, PAD_L = 28, PAD_B = 26, PAD_T = 10
const max = computed(() => Math.max(3, ...props.data.map((d) => d.count)))
const ticks = computed(() => {
  const step = Math.ceil(max.value / 3)
  return [0, step, step * 2, step * 3]
})
const top = computed(() => ticks.value[ticks.value.length - 1])
const slot = computed(() => (W - PAD_L) / Math.max(1, props.data.length))
const barW = computed(() => Math.min(22, slot.value - 6))
const y = (v: number) => PAD_T + (H - PAD_T - PAD_B) * (1 - v / top.value)
const hover = ref<number | null>(null)

function barPath(i: number, v: number) {
  const x = PAD_L + i * slot.value + (slot.value - barW.value) / 2
  const y0 = H - PAD_B, y1 = y(v), w = barW.value, r = Math.min(4, (y0 - y1) / 2, w / 2)
  if (v <= 0) return ''
  return `M${x},${y0} V${y1 + r} Q${x},${y1} ${x + r},${y1} H${x + w - r} Q${x + w},${y1} ${x + w},${y1 + r} V${y0} Z`
}
const shortDay = (d: string) => d.slice(8)
</script>

<template>
  <figure class="chart">
    <svg :viewBox="`0 0 ${W} ${H}`" role="img" aria-label="Konten terbit per hari, 14 hari terakhir">
      <g v-for="t in ticks" :key="t">
        <line :x1="PAD_L" :x2="W" :y1="y(t)" :y2="y(t)" class="grid" />
        <text :x="PAD_L - 8" :y="y(t) + 4" text-anchor="end" class="axis">{{ t }}</text>
      </g>
      <g v-for="(d, i) in data" :key="d.day">
        <rect
          :x="PAD_L + i * slot" :y="PAD_T" :width="slot" :height="H - PAD_T - PAD_B"
          fill="transparent" tabindex="0" :aria-label="`${fmtDay(d.day)}: ${d.count} konten`"
          @mouseenter="hover = i" @mouseleave="hover = null" @focus="hover = i" @blur="hover = null"
        />
        <path :d="barPath(i, d.count)" class="bar" :class="{ dim: hover !== null && hover !== i }" pointer-events="none" />
        <text
          v-if="i % 2 === (data.length - 1) % 2"
          :x="PAD_L + i * slot + slot / 2" :y="H - 8" text-anchor="middle" class="axis"
        >{{ shortDay(d.day) }}</text>
      </g>
    </svg>
    <div
      v-if="hover !== null"
      class="tip"
      :style="{ left: `${((PAD_L + hover * slot + slot / 2) / W) * 100}%`, top: `${(y(data[hover].count) / H) * 100}%` }"
    >
      <strong>{{ data[hover].count }}</strong> konten terbit<br /><span>{{ fmtDay(data[hover].day) }}</span>
    </div>
    <table class="sr-only">
      <caption>Konten terbit per hari</caption>
      <tr v-for="d in data" :key="d.day"><th>{{ d.day }}</th><td>{{ d.count }}</td></tr>
    </table>
  </figure>
</template>

<style scoped>
.chart { position: relative; margin: 0; }
svg { width: 100%; height: auto; display: block; overflow: visible; }
.grid { stroke: var(--grid); stroke-width: 1; }
.axis { fill: var(--muted); font-size: 11px; font-family: inherit; }
.bar { fill: var(--chart-bar); transition: opacity 0.15s; }
.bar.dim { opacity: 0.45; }
rect:focus { outline: none; }
.tip {
  position: absolute; transform: translate(-50%, calc(-100% - 10px)); pointer-events: none;
  background: var(--navy); color: #fff; font-size: 12px; padding: 6px 10px; border-radius: 8px; white-space: nowrap;
}
.tip span { opacity: 0.8; }
.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
</style>
