// Composition screen state: batch settings, the active clip's view, debounced saves.
import { create } from 'zustand'
import type { BannerSnapshot, LibraryBanner, Background, BatchComposition, ClipComposition, ClipCompositionView, Moment, OverlayBox } from '@streamcut/shared'
import { toUiError, type UiError } from '../lib/errors'
import type { OverlayName } from '../lib/composition'
import { useEngineStore } from './engine'
import { useMomentsStore } from './moments'
import { useProjectStore } from './project'
import { notifyError } from '../lib/notify'

export const SAVE_DELAY_MS = 300

/** One banner removal: enough to undo (snapshot) and to redo (scope + clip). */
export interface BannerAction {
  scope: 'clip' | 'all'
  momentId: string
  snapshot: BannerSnapshot
}

interface CompositionStore {
  projectId: string | null
  momentId: string | null
  view: ClipCompositionView | null
  /**
   * previewVersion() of the last view the engine confirmed. The preview frame URL is keyed by it,
   * not by the optimistic `view`: a frame requested before the debounced save would be rendered
   * from the old settings and then cached by Chromium under the new URL (stale layout / fit mode).
   */
  savedPreview: string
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
  /** «Вернуть авто»: the overlay goes back to its automatic place (fit: in the background bands). */
  resetOverlay(name: 'subtitles' | 'hook'): void
  autocrop(): Promise<void>
  /** Canvas shows the original frame with the crop window ('crop') or for drawing the webcam ('webcam'). */
  sourceMode: 'off' | 'crop' | 'webcam'
  setSourceMode(mode: 'off' | 'crop' | 'webcam'): void
  /** Copy this clip's layout / crop / fit / PiP / webcam settings to every selected clip. */
  applyToAll(): Promise<void>
  appliedToAll: boolean
  uploadBanner(path: string, forClip: boolean): Promise<void>
  uploadWatermark(path: string): Promise<void>
  removeWatermark(): Promise<void>
  /** «Удалить баннер?» is open (from the panel, the Delete key or the canvas context menu). */
  bannerConfirm: boolean
  setBannerConfirm(open: boolean): void
  removeBanner(scope: 'clip' | 'all'): Promise<void>
  /** Banner removals that can be undone (Ctrl+Z) / redone (Ctrl+Y, Ctrl+Shift+Z); newest last. */
  bannerHistory: { undo: BannerAction[]; redo: BannerAction[] }
  undoBannerRemoval(): Promise<void>
  redoBannerRemoval(): Promise<void>
  /** The project's banner library. */
  library: LibraryBanner[]
  loadLibrary(): Promise<void>
  deleteFromLibrary(name: string): Promise<void>
  useFromLibrary(name: string, forClip: boolean): Promise<void>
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
  const b = view.batch
  return JSON.stringify([view.frame, view.layout, b.background_id, b.background_color, b.bg_blur, b.bg_dim, clip, view.crop?.points, view.start, view.end])
}

let batchTimer: ReturnType<typeof setTimeout> | null = null
let clipTimer: ReturnType<typeof setTimeout> | null = null
let pendingBatch: BatchComposition | null = null
let pendingClip: { projectId: string; momentId: string; clip: ClipComposition } | null = null

/** The clip as stored: automatic overlays and an inherited fill are sent as null (they follow the engine). */
export function clipToSave(clip: ClipComposition, auto: string[], fillFromBatch: boolean): ClipComposition {
  const out: ClipComposition = { ...clip }
  for (const name of auto) (out as Record<string, unknown>)[name] = null
  if (fillFromBatch) out.fill = null
  return out
}

export const useCompositionStore = create<CompositionStore>((set, get) => {
  async function refreshAss(): Promise<void> {
    const c = client()
    const { projectId, momentId, view } = get()
    if (!c || !projectId || !momentId || !view) return
    try {
      const ass = await c.getClipSubtitles(projectId, momentId)
      if (get().momentId === momentId) set({ ass, assBox: view.clip.subtitles ?? null })
    } catch (err) {
      set({ ass: null })
      notifyError(err, 'composition.subtitles', { once: 'composition.subtitles' })
    }
  }

  /** Remove the banner (scope) from a clip; returns the history entry or null on error. */
  async function doRemove(scope: 'clip' | 'all', momentId: string): Promise<BannerAction | null> {
    const c = client()
    const projectId = get().projectId
    if (!c || !projectId) return null
    await get().flush() // a pending clip save must not write the old banner back afterwards
    try {
      const res = await c.removeClipBanner(projectId, momentId, scope)
      if (get().momentId === momentId) set({ view: res.view, savedPreview: previewVersion(res.view) })
      set({ bannerWarning: null, error: null })
      void get().loadLibrary()
      return { scope, momentId, snapshot: res.undo }
    } catch (err) {
      set({ error: toUiError(err) })
      return null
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
      if (mid) {
        const view = await c.getClipComposition(pid, mid) // new zones / warnings
        if (get().momentId === mid) set({ view, savedPreview: previewVersion(view), error: null })
      }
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
      if (get().momentId === job.momentId) {
        set({ savedPreview: previewVersion(view) }) // the engine now renders these settings
        if (!pendingClip) {
          set({ view, error: null })
          await refreshAss()
        }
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
    savedPreview: '',
    sourceMode: 'off',
    bannerConfirm: false,
    bannerHistory: { undo: [], redo: [] },
    library: [],
    appliedToAll: false,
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
          set({ view, savedPreview: previewVersion(view), backgrounds, t: 0 })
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
      // what the engine filled in (automatic overlay places, the batch fill) stays "not set" unless edited
      const auto = (view.auto_overlays ?? []).filter((name) => !(name in patch))
      const fillFromBatch = (view.fill_from_batch ?? false) && !('fill' in patch)
      set({ view: { ...view, clip, layout: clip.layout ?? view.batch.layout, auto_overlays: auto, fill_from_batch: fillFromBatch } })
      pendingClip = { projectId, momentId, clip: clipToSave(clip, auto, fillFromBatch) }
      if (clipTimer) clearTimeout(clipTimer)
      clipTimer = setTimeout(() => void saveClip(), SAVE_DELAY_MS)
    },

    setOverlayBox: (name, box) => get().updateClip({ [name]: box } as Partial<ClipComposition>),

    resetOverlay: (name) => {
      const { view, projectId, momentId } = get()
      if (!view || !projectId || !momentId) return
      const auto = [...new Set([...(view.auto_overlays ?? []), name])]
      set({ view: { ...view, auto_overlays: auto } })
      pendingClip = { projectId, momentId, clip: clipToSave(view.clip, auto, view.fill_from_batch ?? false) }
      if (clipTimer) clearTimeout(clipTimer)
      void saveClip() // the engine answers with the automatic position
    },

    setSourceMode: (sourceMode) => set({ sourceMode }),

    setBannerConfirm: (bannerConfirm) => set({ bannerConfirm }),

    removeBanner: async (scope) => {
      const { projectId, momentId } = get()
      set({ bannerConfirm: false })
      if (!projectId || !momentId) return
      const ok = await doRemove(scope, momentId)
      if (ok) set((st) => ({ bannerHistory: { undo: [...st.bannerHistory.undo, ok], redo: [] } }))
    },

    undoBannerRemoval: async () => {
      const c = client()
      const { projectId, momentId, bannerHistory } = get()
      const action = bannerHistory.undo[bannerHistory.undo.length - 1]
      if (!c || !projectId || !momentId || !action) return
      await get().flush()
      try {
        const view = await c.restoreClipBanner(projectId, action.momentId, action.snapshot)
        if (action.momentId === momentId) set({ view, savedPreview: previewVersion(view) })
        else await get().load(momentId)
        set((st) => ({ error: null, bannerHistory: { undo: st.bannerHistory.undo.slice(0, -1), redo: [...st.bannerHistory.redo, action] } }))
        void get().loadLibrary()
      } catch (err) {
        set({ error: toUiError(err) })
      }
    },

    redoBannerRemoval: async () => {
      const { bannerHistory } = get()
      const action = bannerHistory.redo[bannerHistory.redo.length - 1]
      if (!action) return
      const again = await doRemove(action.scope, action.momentId)
      if (again) set((st) => ({ bannerHistory: { undo: [...st.bannerHistory.undo, again], redo: st.bannerHistory.redo.slice(0, -1) } }))
    },

    loadLibrary: async () => {
      const c = client()
      const { projectId } = get()
      if (!c || !projectId) return
      try {
        set({ library: await c.listBanners(projectId) })
      } catch (err) {
        set({ library: [] })
        notifyError(err, 'composition.banners')
      }
    },

    deleteFromLibrary: async (name) => {
      const c = client()
      const { projectId } = get()
      if (!c || !projectId) return
      try {
        const library = await c.deleteLibraryBanner(projectId, name)
        // removals that would need this file can no longer be undone
        const keep = (a: BannerAction) => a.snapshot.batch_asset !== name && !Object.values(a.snapshot.clips ?? {}).some((cs) => cs.banner_asset === name)
        set((st) => ({ library, error: null, bannerHistory: { undo: st.bannerHistory.undo.filter(keep), redo: st.bannerHistory.redo.filter(keep) } }))
      } catch (err) {
        set({ error: toUiError(err) })
      }
    },

    useFromLibrary: async (name, forClip) => {
      const c = client()
      const { projectId, momentId } = get()
      if (!c || !projectId) return
      await get().flush()
      try {
        await c.useLibraryBanner(projectId, name, forClip ? (momentId ?? undefined) : undefined)
        await get().load(momentId)
        void get().loadLibrary()
      } catch (err) {
        set({ error: toUiError(err) })
      }
    },

    applyToAll: async () => {
      const c = client()
      const { projectId, momentId } = get()
      if (!c || !projectId || !momentId) return
      await get().flush()
      try {
        const view = await c.applyClipCompositionToAll(projectId, momentId)
        set({ view, savedPreview: previewVersion(view), appliedToAll: true, error: null })
        setTimeout(() => set({ appliedToAll: false }), 2500)
      } catch (err) {
        set({ error: toUiError(err) })
      }
    },

    autocrop: async () => {
      const c = client()
      const { projectId, momentId } = get()
      if (!c || !projectId || !momentId) return
      set({ loading: true })
      try {
        const view = await c.autocropClip(projectId, momentId)
        set({ view, savedPreview: previewVersion(view), error: null })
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
        void get().loadLibrary()
        await get().load(momentId)
      } catch (err) {
        set({ error: toUiError(err) })
      }
    },

    uploadWatermark: async (path) => {
      const c = client()
      const { projectId, momentId } = get()
      if (!c || !projectId) return
      try {
        await get().flush()
        const info = await c.uploadWatermark(projectId, path)
        set({ bannerWarning: info.warning ?? null })
        await get().load(momentId)
      } catch (err) {
        set({ error: toUiError(err) })
      }
    },

    removeWatermark: async () => {
      const c = client()
      const { projectId, momentId } = get()
      if (!c || !projectId) return
      try {
        await get().flush()
        await c.removeWatermark(projectId)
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
