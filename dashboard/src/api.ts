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
  patch: <T>(p: string, b: unknown) => request<T>('PATCH', p, b),
  del: <T>(p: string) => request<T>('DELETE', p),
  async blobUrl(p: string): Promise<string> {
    const res = await fetch(`/api${p}`, { headers: { Authorization: `Bearer ${token.value}` } })
    if (!res.ok) throw new ApiError(res.status, `HTTP ${res.status}`)
    return URL.createObjectURL(await res.blob())
  },
}

// ---------- tipe data ----------
export interface Page<T> { items: T[]; total: number; page: number; per_page: number }
export type Channel = 'article' | 'x_thread' | 'tiktok' | 'threads' | 'threads_pagi' | 'threads_siang' | 'instagram' | 'facebook' | 'youtube' | 'instagram_pagi' | 'facebook_pagi' | 'video_siang' | 'instagram_siang' | 'facebook_siang'
export type Platform = 'x' | 'tiktok' | 'threads' | 'instagram' | 'facebook' | 'youtube' | 'bluesky'
export const VIDEO_CHANNELS: Channel[] = ['tiktok', 'instagram', 'facebook', 'youtube', 'video_siang', 'instagram_siang', 'facebook_siang']
export type ContentStatus = 'draft' | 'approved' | 'blocked' | 'published' | 'failed' | 'rejected'

export interface ContentRow {
  id: number; day: string; channel: Channel; topic: string; status: ContentStatus
  issues: string[]; external_id: string | null; error: string | null; updated_at: string
}
export interface ImageMeta { headline: string; highlight: string; alt_text: string; credit: string }
export interface ContentDetail extends ContentRow {
  payload: any; has_video: boolean; video_enabled: boolean; has_image: boolean; image: ImageMeta | null
}

export interface Lead {
  id: number; platform: string; source_id: string; kind: 'mention' | 'search' | 'comment' | 'watch' | 'watch_post'; url: string
  author: string; text: string; score: number; reason: string; draft: string; status: string
  issues: string[]; reply_id: string | null; created_at: string
}

export interface WatchIn { platform: string; handle: string; label: string }
export interface LeadOverview {
  sources: { platform: string; state: 'active' | 'login' | 'off'; note: string }[]
  suggestions: WatchIn[]; counts: Record<string, number>; last_search: string | null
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
  logins: Record<Platform, { connected: boolean; configured: boolean; username?: string; refreshable?: boolean }>
  schedule: { generate_at: string; publish_at: string; article_publish_at: string; threads_extra_at: string[]; image_morning_at: string; video_noon_at: string; auto_publish: boolean }
}

export interface ChannelPerf {
  posts: number; measured: number; views: number; likes: number; comments: number; shares: number; saves: number
  has_views: boolean
}
export interface PostPerf {
  id: number; day: string; channel: Channel; topic: string; external_id: string | null
  views: number | null; likes: number | null; comments: number | null; shares: number | null; saves: number | null
  error: string | null; measured_at: string | null
}
export interface TopicPerf { day: string; topic: string; score: number; views: number; engagement: number; hooks: Record<string, string> }
export interface Performance {
  days: number; channels: Partial<Record<Channel, ChannelPerf>>; posts: PostPerf[]; topics: TopicPerf[]
  feedback_active: boolean
}

export interface Job { state: 'running' | 'done' | 'failed'; started_at: string; finished_at: string | null; error: string | null }

export const CHANNEL_LABEL: Record<Channel, string> = {
  article: 'Artikel', x_thread: 'Thread X', tiktok: 'Video TikTok', threads: 'Threads malam',
  threads_pagi: 'Threads pagi', threads_siang: 'Threads siang',
  instagram: 'Post Instagram', facebook: 'Post Facebook', youtube: 'YouTube Shorts',
  instagram_pagi: 'Instagram pagi', facebook_pagi: 'Facebook pagi',
  video_siang: 'Naskah video siang', instagram_siang: 'Instagram siang', facebook_siang: 'Facebook siang',
}

export const PLATFORM_LABEL: Record<Platform, string> = {
  x: 'X', tiktok: 'TikTok', threads: 'Threads', instagram: 'Instagram', facebook: 'Facebook Page', youtube: 'YouTube',
  bluesky: 'Bluesky',
}
// Facebook dan Instagram terhubung lewat satu login Meta.
export const PLATFORM_AUTH: Record<Platform, string> = {
  x: 'x', tiktok: 'tiktok', threads: 'threads', instagram: 'meta', facebook: 'meta', youtube: 'youtube',
  bluesky: 'bluesky',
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

// ---------- dialog konfirmasi (pengganti confirm() bawaan browser) ----------
export interface AskOptions {
  title: string
  body?: string
  ok: string
  danger?: boolean
}
export const asking = ref<(AskOptions & { resolve: (yes: boolean) => void }) | null>(null)
export function ask(opts: AskOptions): Promise<boolean> {
  asking.value?.resolve(false)
  return new Promise((resolve) => (asking.value = { ...opts, resolve }))
}
