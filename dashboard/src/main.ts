import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import Overview from './views/Overview.vue'
import Content from './views/Content.vue'
import Leads from './views/Leads.vue'
import Performance from './views/Performance.vue'
import Settings from './views/Settings.vue'
import './style.css'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: Overview, meta: { title: 'Ringkasan' } },
    { path: '/konten', component: Content, meta: { title: 'Konten' } },
    { path: '/performa', component: Performance, meta: { title: 'Performa' } },
    { path: '/lead', component: Leads, meta: { title: 'Lead' } },
    { path: '/pengaturan', component: Settings, meta: { title: 'Pengaturan' } },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})
router.afterEach((to) => { document.title = `${to.meta.title ?? ''} · Rutinvestasi Marketing` })

createApp(App).use(router).mount('#app')
