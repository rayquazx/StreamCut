// Source screen state: link input, metadata probe, quality choice, project start.
import { create } from 'zustand'
import type { LinkInfo } from '@streamcut/shared'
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
  setUrl(url: string): void
  check(url?: string): Promise<void>
  selectQuality(id: string): void
  startDownload(): Promise<void>
  importFile(path: string): Promise<void>
  retry(): Promise<void>
  cancel(taskId: string): Promise<void>
  clear(): void
}

export interface BatchLink {
  url: string
  state: 'pending' | 'adding' | 'added' | 'failed'
}

let probeSeq = 0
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
    set({ url: '', probe: null, probeError: null, probing: false, qualityId: null, startError: null,
      batch: links.map((url) => ({ url, state: 'pending' })) })
    return true
  },

  queueBatch: async () => {
    const c = client()
    if (!c || get().starting) return
    set({ starting: true })
    const mark = (url: string, state: BatchLink['state']) =>
      set((s) => ({ batch: s.batch.map((b) => (b.url === url ? { ...b, state } : b)) }))
    for (const { url, state } of get().batch) {
      if (state === 'added') continue
      mark(url, 'adding')
      try {
        const probe = await c.probeLink(url)
        const quality = probe.qualities.find((q) => q.height <= 1080) ?? probe.qualities[0]
        if (!quality) throw { code: 'quality_unavailable' } satisfies UiError
        // always analysed: adding a batch means "process these unattended"
        const res = await c.createProjectFromUrl({
          url: probe.url, quality_id: quality.id, auto_analyze: true, fast_mode: fastModeFor(get().fastMode, probe.duration_s),
        })
        useEngineStore.getState().addTask(res.task)
        mark(url, 'added')
      } catch (err) {
        mark(url, 'failed')
        notifyError(err, 'source.batch', { detail: `${url}` })
      }
    }
    set({ starting: false })
    void useProjectStore.getState().loadRecent()
  },

  setUrl: (url) => {
    if (url === get().url) return
    probeSeq++ // invalidate in-flight probes
    set({ url, probe: null, probeError: null, probing: false, qualityId: null, startError: null, batch: [] })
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
      set({ probeError: toUiError(err) })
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
    set({ url: '', probe: null, probeError: null, probing: false, qualityId: null, startError: null, batch: [] })
  },
}))
