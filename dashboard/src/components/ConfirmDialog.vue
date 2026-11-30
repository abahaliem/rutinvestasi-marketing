<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import { asking } from '../api'

const dlg = ref<HTMLDialogElement | null>(null)

watch(asking, async (s) => {
  if (!s) return
  await nextTick()
  if (dlg.value && !dlg.value.open) dlg.value.showModal()
})

function answer(yes: boolean) {
  const s = asking.value
  asking.value = null
  if (dlg.value?.open) dlg.value.close()
  s?.resolve(yes)
}
</script>

<template>
  <dialog ref="dlg" class="sheet confirm" closedby="any" role="alertdialog" aria-labelledby="cf-title"
    aria-describedby="cf-body" @close="answer(false)">
    <template v-if="asking">
      <div class="body">
        <h2 id="cf-title">{{ asking.title }}</h2>
        <p v-if="asking.body" id="cf-body" class="muted">{{ asking.body }}</p>
      </div>
      <div class="foot row">
        <span class="spacer" />
        <button class="btn" autofocus @click="answer(false)">Batal</button>
        <button class="btn" :class="asking.danger ? 'danger-solid' : 'primary'" @click="answer(true)">
          {{ asking.ok }}
        </button>
      </div>
    </template>
  </dialog>
</template>

<style scoped>
.confirm { width: min(440px, calc(100vw - 32px)); }
.confirm h2 { margin: 0; font-size: 18px; }
.confirm p { margin: 0; }
</style>
