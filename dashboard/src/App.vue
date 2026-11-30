<script setup lang="ts">
import { ref } from 'vue'
import { api, ApiError, errText, setToken, toast, token } from './api'
import ConfirmDialog from './components/ConfirmDialog.vue'

const LOGO = '/api/brand/logo'
const input = ref('')
const loginError = ref('')
const checking = ref(false)

async function login() {
  loginError.value = ''
  checking.value = true
  setToken(input.value.trim())
  try {
    await api.get('/summary')
    input.value = ''
  } catch (e) {
    loginError.value = e instanceof ApiError && e.status === 401 ? 'Kode akses salah.' : errText(e)
    setToken('')
  } finally {
    checking.value = false
  }
}

const nav = [
  { to: '/', label: 'Ringkasan' },
  { to: '/konten', label: 'Konten' },
  { to: '/performa', label: 'Performa' },
  { to: '/lead', label: 'Lead' },
  { to: '/pengaturan', label: 'Pengaturan' },
]
</script>

<template>
  <div v-if="!token" class="login">
    <form class="card login-card stack" @submit.prevent="login">
      <img :src="LOGO" alt="" width="56" height="56" class="logo" />
      <div>
        <h1>Rutinvestasi Marketing</h1>
        <p class="muted">Masukkan kode akses dashboard.</p>
      </div>
      <div class="field">
        <label for="tok">Kode akses</label>
        <input id="tok" v-model="input" class="input" type="password" autocomplete="current-password" required />
      </div>
      <p v-if="loginError" class="error" role="alert">{{ loginError }}</p>
      <button class="btn primary" :disabled="checking || !input">{{ checking ? 'Memeriksa…' : 'Masuk' }}</button>
    </form>
  </div>

  <div v-else class="shell">
    <header class="top">
      <div class="brand">
        <img :src="LOGO" alt="" width="34" height="34" />
        <span><strong>Rutinvestasi</strong> Marketing</span>
      </div>
      <nav aria-label="Menu utama">
        <RouterLink v-for="n in nav" :key="n.to" :to="n.to" class="nav-link">{{ n.label }}</RouterLink>
      </nav>
      <button class="btn small" @click="setToken('')">Keluar</button>
    </header>
    <main class="main">
      <RouterView />
    </main>
  </div>

  <ConfirmDialog />
  <div v-if="toast" class="toast" :class="{ error: toast.error }" role="status">{{ toast.text }}</div>
</template>

<style scoped>
.login {
  min-height: 100dvh; display: grid; place-items: center; padding: 16px;
  background: linear-gradient(180deg, var(--brand-deep), #6d3bd6);
}
.login-card { width: min(400px, 100%); }
.logo { border-radius: 14px; }
.error { color: var(--bad-ink); margin: 0; }

.top {
  position: sticky; top: 0; z-index: 10;
  display: flex; align-items: center; gap: 16px; flex-wrap: wrap;
  padding: 10px 24px;
  background: linear-gradient(90deg, var(--brand-deep), #6d3bd6);
  color: #fff;
}
.brand { display: flex; align-items: center; gap: 10px; margin-right: auto; }
.brand img { border-radius: 9px; }
nav { display: flex; gap: 4px; flex-wrap: wrap; }
.nav-link {
  color: #fff; text-decoration: none; padding: 7px 12px; border-radius: 10px; font-weight: 500; opacity: 0.85;
}
.nav-link:hover { opacity: 1; background: rgb(255 255 255 / 0.12); }
.nav-link.router-link-exact-active { opacity: 1; background: rgb(255 255 255 / 0.18); box-shadow: inset 0 -3px 0 var(--accent); }
.top .btn { background: transparent; color: #fff; border-color: rgb(255 255 255 / 0.4); }
.top .btn:hover { background: rgb(255 255 255 / 0.12); }
.top > .btn { order: 2; }
nav { order: 3; }
@media (max-width: 719px) {
  .top { padding: 10px 16px 0; gap: 8px 12px; }
  nav { width: 100%; flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; padding-bottom: 8px; }
  .nav-link { white-space: nowrap; }
}
@media (min-width: 720px) { nav { order: 1; } .top > .btn { order: 2; } }
.main { max-width: 1180px; margin: 0 auto; padding: 24px 16px 64px; }
@media (min-width: 720px) { .main { padding: 28px 24px 64px; } }
</style>
