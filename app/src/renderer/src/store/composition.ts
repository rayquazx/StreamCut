// Composition screen state: batch settings, the active clip's view, debounced saves.
import { create } from 'zustand'
import type { Background, BatchComposition, ClipComposition, ClipCompositionView, Moment, OverlayBox } from '@streamcut/shared'
import { toUiError, type UiError } from '../lib/errors'
import type { OverlayName } from '../lib/composition'
import { useEngineStore } from './engine'
import { useMomentsStore } from './moments'
import { useProjectStore } from './project'

export const SAVE_DELAY_MS = 300

interface CompositionStore {
  projectId: string | null
  momentId: string | null
  view: ClipCompositionView | null
  backgrounds: Background[]
  overlay: OverlayName
  t: number
  loading: boolean
  saving: boolean
  error: UiError | null
  bannerWarning: string | null
  /** Real subtitles (ASS, drawn by JASSUB) and the box they were built with. */
  ass: string | null
  assBox: OverlayBox | null
  load(momentId?: string | null): Promise<void>
  selectClip(momentId: string): Promise<void>
  setOverlay(name: OverlayName): void
  setT(t: number): void
  updateBatch(patch: Partial<BatchComposition>): void
  updateClip(patch: Partial<ClipComposition>): void
  setOverlayBox(name: OverlayName, box: OverlayBox): void
  autocrop(): Promise<void>
  uploadBanner(path: string, forClip: boolean): Promise<void>
  addBackground(path: string): Promise<void>
  flush(): Promise<void>
}

const client = () => useEngineStore.getState().client

/** Selected moments in timeline order: these are the clips of the batch. */
export function selectedClips(moments: Moment[]): Moment[] {
  return moments.filter((m) => m.selected).sort((a, b) => a.start - b.start)
}

/** Changes that alter the rendered preview frame (overlay positions do not: they are HTML on top). */
export function previewVersion(view: ClipCompositionView | null): string {
  if (!view) return ''
  const { subtitles: _s, banner: _b, ...clip } = view.clip
  return JSON.stringify([view.frame, view.layout, view.batch.background_id, clip, view.crop?.points, view.start, view.end])
}

let batchTimer: ReturnType<typeof setTimeout> | null = null
let clipTimer: ReturnType<typeof setTimeout> | null = null
let pendingBatch: BatchComposition | null = null
let pendingClip: { projectId: string; momentId: string; clip: ClipComposition } | null = null

export const useCompositionStore = create<CompositionStore>((set, get) => {
  async function refreshAss(): Promise<void> {
    const c = client()
    const { projectId, momentId, view } = get()
    if (!c || !projectId || !momentId || !view) return
    try {
      const ass = await c.getClipSubtitles(projectId, momentId)
      if (get().momentId === momentId) set({ ass, assBox: view.clip.subtitles ?? null })
    } catch {
      set({ ass: null })
    }
  }

  async function saveBatch(): Promise<void> {
    const c = client()
    const pid = get().projectId
    const batch = pendingBatch
    pendingBatch = null
    if (!c || !pid || !batch) return
    set({ saving: true })
    try {
      await c.putComposition(pid, batch)
      const mid = get().momentId
      if (mid) set({ view: await c.getClipComposition(pid, mid), error: null }) // new zones / warnings
      await refreshAss()
    } catch (err) {
      set({ error: toUiError(err) })
    } finally {
      set({ saving: false })
    }
  }

  async function saveClip(): Promise<void> {
    const c = client()
    const job = pendingClip
    pendingClip = null
    if (!c || !job) return
    set({ saving: true })
    try {
      const view = await c.putClipComposition(job.projectId, job.momentId, job.clip)
      // ignore stale answers after switching clips; keep local overlay edits made meanwhile
      if (get().momentId === job.momentId && !pendingClip) {
        set({ view, error: null })
        await refreshAss()
      }
    } catch (err) {
      set({ error: toUiError(err) })
    } finally {
      set({ saving: false })
    }
  }

  return {
    projectId: null,
    momentId: null,
    view: null,
    backgrounds: [],
    overlay: 'subtitles',
    t: 0,
    loading: false,
    saving: false,
    error: null,
    bannerWarning: null,
    ass: null,
    assBox: null,

    load: async (momentId) => {
      const c = client()
      const pid = useProjectStore.getState().current?.id
      if (!c || !pid) return
      const clips = selectedClips(useMomentsStore.getState().moments)
      const mid = momentId ?? get().momentId ?? clips[0]?.id ?? null
      if (get().projectId !== pid) set({ view: null, momentId: null, ass: null })
      set({ projectId: pid, momentId: mid, loading: true, error: null })
      try {
        const [view, backgrounds] = await Promise.all([mid ? c.getClipComposition(pid, mid) : Promise.resolve(null), c.listBackgrounds()])
        if (get().momentId === mid) {
          set({ view, backgrounds, t: 0 })
          await refreshAss()
        }
      } catch (err) {
        set({ error: toUiError(err) })
      } finally {
        set({ loading: false })
      }
    },

    selectClip: async (momentId) => {
      await get().flush()
      await get().load(momentId)
    },

    setOverlay: (overlay) => set({ overlay }),
    setT: (t) => set({ t }),

    updateBatch: (patch) => {
      const view = get().view
      if (!view) return
      const batch = { ...view.batch, ...patch }
      set({ view: { ...view, batch, frame: batch.format ?? view.frame, layout: view.clip.layout ?? batch.layout ?? view.layout } })
      pendingBatch = batch
      if (batchTimer) clearTimeout(batchTimer)
      batchTimer = setTimeout(() => void saveBatch(), SAVE_DELAY_MS)
    },

    updateClip: (patch) => {
      const { view, projectId, momentId } = get()
      if (!view || !projectId || !momentId) return
      const clip = { ...view.clip, ...patch }
      set({ view: { ...view, clip, layout: clip.layout ?? view.batch.layout } })
      pendingClip = { projectId, momentId, clip }
      if (clipTimer) clearTimeout(clipTimer)
      clipTimer = setTimeout(() => void saveClip(), SAVE_DELAY_MS)
    },

    setOverlayBox: (name, box) => get().updateClip({ [name]: box } as Partial<ClipComposition>),

    autocrop: async () => {
      const c = client()
      const { projectId, momentId } = get()
      if (!c || !projectId || !momentId) return
      set({ loading: true })
      try {
        set({ view: await c.autocropClip(projectId, momentId), error: null })
      } catch (err) {
        set({ error: toUiError(err) })
      } finally {
        set({ loading: false })
      }
    },

    uploadBanner: async (path, forClip) => {
      const c = client()
      const { projectId, momentId } = get()
      if (!c || !projectId) return
      try {
        await get().flush()
        const info = await c.uploadBanner(projectId, path, forClip ? (momentId ?? undefined) : undefined)
        set({ bannerWarning: info.warning ?? null })
        await get().load(momentId)
      } catch (err) {
        set({ error: toUiError(err) })
      }
    },

    addBackground: async (path) => {
      const c = client()
      if (!c) return
      try {
        const bg = await c.addBackground(path, 'custom')
        set({ backgrounds: await c.listBackgrounds() })
        get().updateBatch({ background_id: bg.id })
      } catch (err) {
        set({ error: toUiError(err) })
      }
    },

    flush: async () => {
      if (batchTimer) clearTimeout(batchTimer)
      if (clipTimer) clearTimeout(clipTimer)
      batchTimer = clipTimer = null
      await Promise.all([saveBatch(), saveClip()])
    },
  }
})
