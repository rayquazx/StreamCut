// Source screen state: link input, metadata probe, quality choice, project start.
import { create } from 'zustand'
import type { ChannelVods, LinkInfo } from '@streamcut/shared'
import { toUiError, type UiError } from '../lib/errors'
import { notifyError } from '../lib/notify'
import { extractLinks, looksLikeLink } from '../lib/platform'
import { useEngineStore } from './engine'
import { useProjectStore } from './project'

interface SourceStore {
  url: string
  probe: LinkInfo | null
  probing: boolean
  probeError: UiError | null
  qualityId: string | null
  /** create-project request in flight */
  starting: boolean
  startError: UiError | null
  /** Queue the analysis as soon as the source is ready (link and file). */
  autoAnalyze: boolean
  /** Links: audio + chat first, the video in pieces for the selected clips. null = auto (on for VODs > 30 min). */
  fastMode: boolean | null
  /** Several links pasted at once: each becomes a project in the job queue. */
  batch: BatchLink[]
  setAutoAnalyze(on: boolean): void
  setFastMode(on: boolean): void
  /** Detects several links in pasted text; returns true when it switched to batch mode. */
  takeBatch(text: string): boolean
  queueBatch(): Promise<void>
  /** A channel link: its latest past broadcasts to pick from. */
  channel: ChannelPick | null
  loadChannel(url: string, limit?: number): Promise<void>
  toggleChannelVod(url: string): void
  queueChannel(): Promise<void>
  setUrl(url: string): void
  check(url?: string): Promise<void>
  selectQuality(id: string): void
  startDownload(): Promise<void>
  importFile(path: string): Promise<void>
  /** Several dropped files: one project each (the engine queues the imports); the first becomes current. */
  importFiles(paths: string[]): Promise<number>
  retry(): Promise<void>
  cancel(taskId: string): Promise<void>
  clear(): void
}

export interface BatchLink {
  url: string
  state: 'pending' | 'adding' | 'added' | 'skipped' | 'failed'
  error?: UiError
}

export interface ChannelPick {
  url: string
  limit: number
  loading: boolean
  error: UiError | null
  data: ChannelVods | null
  /** VOD urls ticked for the queue */
  picked: string[]
}

export const CHANNEL_DEFAULT_LIMIT = 5
let probeSeq = 0
let channelSeq = 0
const AUTO_ANALYZE_KEY = 'streamcut.autoAnalyze'

function savedAutoAnalyze(): boolean {
  try {
    return localStorage.getItem(AUTO_ANALYZE_KEY) !== '0'
  } catch {
    return true // storage unavailable: default on
  }
}
const FAST_MODE_KEY = 'streamcut.fastMode'
/** Fast mode is on by default only where it pays off: long VODs (a short clip downloads fast anyway). */
export const FAST_MODE_AUTO_S = 30 * 60

function savedFastMode(): boolean | null {
  try {
    const v = localStorage.getItem(FAST_MODE_KEY)
    return v === null ? null : v === '1'
  } catch {
    return null // storage unavailable: automatic
  }
}

/** Whether a link with this duration is downloaded in fast mode (the user's choice, else by length). */
export function fastModeFor(choice: boolean | null, durationS: number | null | undefined): boolean {
  return choice ?? (durationS ?? 0) > FAST_MODE_AUTO_S
}
const client = () => useEngineStore.getState().client

async function startWith(set: (p: Partial<SourceStore>) => void, fn: () => Promise<void>): Promise<void> {
  set({ starting: true, startError: null })
  try {
    await fn()
  } catch (err) {
    set({ startError: toUiError(err) })
  } finally {
    set({ starting: false })
  }
}

export const useSourceStore = create<SourceStore>((set, get) => ({
  url: '',
  probe: null,
  probing: false,
  probeError: null,
  qualityId: null,
  starting: false,
  startError: null,
  autoAnalyze: savedAutoAnalyze(),
  fastMode: savedFastMode(),
  batch: [],
  channel: null,

  setFastMode: (on) => {
    set({ fastMode: on })
    try {
      localStorage.setItem(FAST_MODE_KEY, on ? '1' : '0')
    } catch {
      // storage unavailable: the choice lasts for this session
    }
  },

  setAutoAnalyze: (on) => {
    set({ autoAnalyze: on })
    try {
      localStorage.setItem(AUTO_ANALYZE_KEY, on ? '1' : '0')
    } catch {
      // storage unavailable: the choice lasts for this session
    }
  },

  takeBatch: (text) => {
    const links = extractLinks(text)
    if (links.length < 2) return false
    probeSeq++
    set({ url: '', probe: null, probeError: null, probing: false, qualityId: null, startError: null, channel: null,
      batch: links.map((url) => ({ url, state: 'pending' })) })
    return true
  },

  queueBatch: async () => {
    const c = client()
    if (!c || get().starting) return
    const urls = get().batch.filter((b) => b.state !== 'added' && b.state !== 'skipped').map((b) => b.url)
    if (!urls.length) return
    set((s) => ({ starting: true, batch: s.batch.map((b) => (urls.includes(b.url) ? { ...b, state: 'adding' } : b)) }))
    try {
      // the engine probes, skips VODs that already have a project and queues the rest in order
      const res = await c.queueBatch({ urls, auto_analyze: true, fast_mode: get().fastMode })
      const byUrl = new Map(res.items.map((i) => [i.url, i]))
      for (const item of res.items) if (item.task) useEngineStore.getState().addTask(item.task)
      set((s) => ({
        batch: s.batch.map((b) => {
          const item = byUrl.get(b.url)
          if (!item) return b
          const state = item.status === 'queued' ? 'added' : item.status === 'skipped' ? 'skipped' : 'failed'
          return { ...b, state, error: item.error_code ? { code: item.error_code } : undefined }
        }),
      }))
      const failed = res.items.filter((i) => i.status === 'failed')
      if (failed.length) {
        notifyError({ code: failed[0].error_code ?? 'unknown' }, 'source.batch', {
          detail: failed.map((i) => `${i.url}: ${i.error_code} ${i.error_message ?? ''}`).join('\n'),
        })
      }
    } catch (err) {
      set((s) => ({ batch: s.batch.map((b) => (b.state === 'adding' ? { ...b, state: 'failed' } : b)) }))
      notifyError(err, 'source.batch')
    } finally {
      set({ starting: false })
      void useProjectStore.getState().loadRecent()
    }
  },

  loadChannel: async (url, limit) => {
    const c = client()
    if (!c) return
    const current = get().channel
    const n = limit ?? current?.limit ?? CHANNEL_DEFAULT_LIMIT
    const seq = ++channelSeq
    set({ channel: { url, limit: n, loading: true, error: null, data: current?.url === url ? current.data : null, picked: [] } })
    try {
      const data = await c.listChannelVods(url, n)
      if (seq !== channelSeq) return
      // new VODs are ticked; imported ones are shown but left out
      const picked = data.vods.filter((v) => !v.project_id).map((v) => v.url)
      set({ channel: { url, limit: n, loading: false, error: null, data, picked } })
    } catch (err) {
      if (seq !== channelSeq) return
      set({ channel: { url, limit: n, loading: false, error: toUiError(err), data: null, picked: [] } })
    }
  },

  toggleChannelVod: (url) =>
    set((s) => {
      if (!s.channel) return {}
      const picked = s.channel.picked.includes(url) ? s.channel.picked.filter((u) => u !== url) : [...s.channel.picked, url]
      return { channel: { ...s.channel, picked } }
    }),

  queueChannel: async () => {
    const ch = get().channel
    if (!ch?.picked.length) return
    // newest first in the listing; queue the oldest first so they finish in stream order
    const order = (ch.data?.vods ?? []).map((v) => v.url).filter((u) => ch.picked.includes(u)).reverse()
    set({ batch: order.map((url) => ({ url, state: 'pending' })) })
    await get().queueBatch()
  },
  setUrl: (url) => {
    if (url === get().url) return
    probeSeq++ // invalidate in-flight probes
    set({ url, probe: null, probeError: null, probing: false, qualityId: null, startError: null, batch: [], channel: null })
  },

  check: async (raw) => {
    const url = (raw ?? get().url).trim()
    if (raw !== undefined) get().setUrl(raw)
    const c = client()
    if (!url) return
    if (!looksLikeLink(url)) {
      set({ probeError: { code: 'unsupported_platform' } })
      return
    }
    if (!c) {
      set({ probeError: { code: 'network' } })
      return
    }
    const seq = ++probeSeq
    set({ probing: true, probeError: null, probe: null })
    try {
      const probe = await c.probeLink(url)
      if (seq !== probeSeq) return
      // Default: best quality up to 1080p (4K is overkill for vertical clips).
      const preferred = probe.qualities.find((q) => q.height <= 1080) ?? probe.qualities[0]
      set({ probe, qualityId: preferred?.id ?? null })
    } catch (err) {
      if (seq !== probeSeq) return
      const error = toUiError(err)
      if (error.code === 'channel_link') void get().loadChannel(url) // not a failure: offer its latest VODs
      else set({ probeError: error })
    } finally {
      if (seq === probeSeq) set({ probing: false })
    }
  },

  selectQuality: (id) => set({ qualityId: id }),

  startDownload: async () => {
    const { probe, qualityId, starting } = get()
    const c = client()
    if (starting || !probe || !qualityId || !c) return
    await startWith(set, async () => {
      const res = await c.createProjectFromUrl({
        url: probe.url, quality_id: qualityId, auto_analyze: get().autoAnalyze, fast_mode: fastModeFor(get().fastMode, probe.duration_s),
      })
      useEngineStore.getState().addTask(res.task)
      useProjectStore.getState().setCurrent(res.project)
      void useProjectStore.getState().loadRecent()
    })
  },

  importFile: async (path) => {
    const c = client()
    if (get().starting) return
    if (!c) {
      set({ startError: { code: 'network' } })
      return
    }
    await startWith(set, async () => {
      const res = await c.createProjectFromFile(path, get().autoAnalyze)
      useEngineStore.getState().addTask(res.task)
      get().setUrl('')
      useProjectStore.getState().setCurrent(res.project)
      void useProjectStore.getState().loadRecent()
    })
  },

  importFiles: async (paths) => {
    const c = client()
    if (!c) {
      set({ startError: { code: 'network' } })
      return 0
    }
    if (paths.length === 1) {
      await get().importFile(paths[0])
      return get().startError ? 0 : 1
    }
    let added = 0
    for (const path of paths) {
      try {
        const res = await c.createProjectFromFile(path, get().autoAnalyze)
        useEngineStore.getState().addTask(res.task)
        if (added === 0) useProjectStore.getState().setCurrent(res.project)
        added += 1
      } catch (err) {
        notifyError(err, 'source.importFiles', { detail: path })
      }
    }
    if (added) void useProjectStore.getState().loadRecent()
    return added
  },

  retry: async () => {
    const c = client()
    const project = useProjectStore.getState().current
    if (get().starting || !c || !project) return
    await startWith(set, async () => {
      const res = await c.retryProject(project.id)
      useEngineStore.getState().addTask(res.task)
      useProjectStore.getState().setCurrent(res.project)
    })
  },

  cancel: async (taskId) => {
    try {
      await client()?.cancelTask(taskId)
    } catch (err) {
      set({ startError: toUiError(err) })
    }
  },

  clear: () => {
    probeSeq++
    set({ url: '', probe: null, probeError: null, probing: false, qualityId: null, startError: null, batch: [], channel: null })
  },
}))
