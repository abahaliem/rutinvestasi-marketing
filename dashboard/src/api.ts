import { ref } from 'vue'

const KEY = 'rmkt-dashboard-token'

function readToken(): string {
  try { return localStorage.getItem(KEY) ?? '' } catch { return '' }
}

export const token = ref(readToken())

export function setToken(t: string) {
  token.value = t
  try { t ? localStorage.setItem(KEY, t) : localStorage.removeItem(KEY) } catch { /* mode privat */ }
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message) }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${token.value}`,
      ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  if (res.status === 401) {
    setToken('')
    throw new ApiError(401, 'Sesi berakhir, silakan masuk lagi.')
  }
  if (!res.ok) {
    let msg = `HTTP ${res.status}`
    try { const j = await res.json(); msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail) } catch { /* bukan JSON */ }
    throw new ApiError(res.status, msg)
  }
  return res.json() as Promise<T>
}

export const api = {
  get: <T>(p: string) => request<T>('GET', p),
  post: <T>(p: string, b?: unknown) => request<T>('POST', p, b ?? {}),
  put: <T>(p: string, b: unknown) => request<T>('PUT', p, b),
  async blobUrl(p: string): Promise<string> {
    const res = await fetch(`/api${p}`, { headers: { Authorization: `Bearer ${token.value}` } })
    if (!res.ok) throw new ApiError(res.status, `HTTP ${res.status}`)
    return URL.createObjectURL(await res.blob())
  },
}

// ---------- tipe data ----------
export type Channel = 'article' | 'x_thread' | 'tiktok'
export type ContentStatus = 'draft' | 'approved' | 'blocked' | 'published' | 'failed' | 'rejected'

export interface ContentRow {
  id: number; day: string; channel: Channel; topic: string; status: ContentStatus
  issues: string[]; external_id: string | null; error: string | null; updated_at: string
}
export interface ContentDetail extends ContentRow { payload: any; has_video: boolean }

export interface Lead {
  id: number; platform: string; source_id: string; kind: 'mention' | 'search'; url: string
  author: string; text: string; score: number; reason: string; draft: string; status: string
  reply_id: string | null; created_at: string
}

export interface Summary {
  today: string
  today_content: ContentRow[]
  published_30d: Record<Channel, number>
  published_per_day: { day: string; count: number }[]
  needs_attention: number
  leads: Record<string, number>
  replies_today: number
  reply_quota: number
  logins: Record<'x' | 'tiktok', { connected: boolean; username?: string; refreshable?: boolean }>
  schedule: { generate_at: string; publish_at: string; auto_publish: boolean }
}

export interface Job { state: 'running' | 'done' | 'failed'; started_at: string; finished_at: string | null; error: string | null }

export const CHANNEL_LABEL: Record<Channel, string> = {
  article: 'Artikel', x_thread: 'Thread X', tiktok: 'Video TikTok',
}

// ---------- toast ----------
export const toast = ref<{ text: string; error: boolean } | null>(null)
let toastTimer: number | undefined
export function notify(text: string, error = false) {
  toast.value = { text, error }
  clearTimeout(toastTimer)
  toastTimer = window.setTimeout(() => (toast.value = null), 4500)
}
export function errText(e: unknown) { return e instanceof Error ? e.message : String(e) }

export function fmtDay(day: string) {
  return new Date(`${day}T00:00:00`).toLocaleDateString('id-ID', { weekday: 'short', day: 'numeric', month: 'short' })
}
export function fmtTime(iso: string) {
  return new Date(iso).toLocaleString('id-ID', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
}
