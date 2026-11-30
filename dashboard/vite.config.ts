import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// `npm run dev` mem-proxy /api ke `rmkt dashboard` di port 8081.
export default defineConfig({
  plugins: [vue()],
  server: { proxy: { '/api': 'http://127.0.0.1:8081' } },
})
