// Source screen state: link input, metadata probe, quality choice, project start.
import { create } from 'zustand'
import type { LinkInfo } from '@streamcut/shared'
import { toUiError, type UiError } from '../lib/errors'
import { looksLikeLink } from '../lib/platform'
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
  setUrl(url: string): void
  check(url?: string): Promise<void>
  selectQuality(id: string): void
  startDownload(): Promise<void>
  importFile(path: string): Promise<void>
  retry(): Promise<void>
  cancel(taskId: string): Promise<void>
  clear(): void
}

let probeSeq = 0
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

  setUrl: (url) => {
    if (url === get().url) return
    probeSeq++ // invalidate in-flight probes
    set({ url, probe: null, probeError: null, probing: false, qualityId: null, startError: null })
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
      const res = await c.createProjectFromUrl({ url: probe.url, quality_id: qualityId })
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
      const res = await c.createProjectFromFile(path)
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
    set({ url: '', probe: null, probeError: null, probing: false, qualityId: null, startError: null })
  },
}))
