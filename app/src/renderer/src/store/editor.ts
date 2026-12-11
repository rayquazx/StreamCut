// Clip editor state: local edits with undo/redo, debounced saves, the ASS script and the proxy video.
import { create } from 'zustand'
import type { ClipComposition, ClipEdit, ClipEditView, ClipMusic, Cue, GainPoint, OverlayBox, SubtitleStyle } from '@streamcut/shared'
import { toUiError, type UiError } from '../lib/errors'
import { addCut, keptSegments, pieces, toOut, toSrc, type Seg } from '../lib/editor'
import { useEngineStore } from './engine'
import { useMomentsStore } from './moments'
import { useProjectStore } from './project'
import { clipToSave, selectedClips } from './composition'

export const SAVE_DELAY_MS = 300
export const HISTORY_LIMIT = 100
/** Gestures (drags, typing) within this window become one undo step. */
export const COALESCE_MS = 800
export const MUSIC_DEFAULTS = { volume: 0.25, duck_db: -12 }

/** Music gain at output time t from the engine's ducking envelope (linear between points, 1 = no ducking). */
export function gainAt(points: GainPoint[], t: number): number {
  if (!points.length) return 1
  if (t <= points[0].t) return points[0].g
  for (let i = 1; i < points.length; i++) {
    const a = points[i - 1]
    const b = points[i]
    if (t <= b.t) return b.t > a.t ? a.g + ((b.g - a.g) * (t - a.t)) / (b.t - a.t) : b.g
  }
  return points[points.length - 1].g
}

export interface Snapshot {
  edit: ClipEdit
  start: number
  end: number
  splits: number[]
  subtitles: OverlayBox | null
  banner: OverlayBox | null
}

export type Selection = { kind: 'piece'; index: number } | { kind: 'cue'; id: string } | null

interface EditorStore {
  projectId: string | null
  momentId: string | null
  view: ClipEditView | null
  comp: ClipComposition | null
  doc: Snapshot | null
  past: Snapshot[]
  future: Snapshot[]
  styles: SubtitleStyle[]
  ass: string | null
  /** Subtitle box the current ASS was built with (the canvas is shifted while dragging). */
  assBox: OverlayBox | null
  t: number
  selection: Selection
  saving: boolean
  loading: boolean
  error: UiError | null
  load(momentId?: string | null): Promise<void>
  selectClip(momentId: string): Promise<void>
  apply(fn: (doc: Snapshot) => Snapshot, coalesceKey?: string): void
  undo(): void
  redo(): void
  setT(t: number): void
  select(sel: Selection): void
  splitAtPlayhead(): void
  deleteSelection(): void
  setCues(fn: (cues: Cue[]) => Cue[], coalesceKey?: string): void
  resetCues(): void
  ensureProxy(): Promise<void>
  render(): Promise<string | null>
  /** Copy a music file into the project and use it in this clip (keeps the current levels). */
  uploadMusic(path: string): Promise<void>
  setMusic(patch: Partial<ClipMusic> | null, coalesceKey?: string): void
  /** Same music settings for every selected clip. */
  applyMusicToAll(): Promise<boolean>
  /** Save the current style + overrides as the user's preset and switch the clip to it. */
  saveStylePreset(name: string): Promise<void>
  deleteStylePreset(id: string): Promise<void>
  flush(): Promise<void>
}

const client = () => useEngineStore.getState().client

/** Kept segments of the current document. */
export function docSegments(doc: Snapshot | null): Seg[] {
  if (!doc) return []
  return keptSegments(doc.start, doc.end, doc.edit.cuts ?? [])
}

let saveTimer: ReturnType<typeof setTimeout> | null = null
let lastKey: { key: string; at: number } | null = null
let dirtyEdit = false
let dirtyComp = false
// what the engine fills in for this clip (Composition «Весь экран»: automatic overlay places, the batch fill)
let compAuto: string[] = []
let compFillFromBatch = false

export const useEditorStore = create<EditorStore>((set, get) => {
  async function refreshAss(): Promise<void> {
    const c = client()
    const { projectId, momentId, doc } = get()
    if (!c || !projectId || !momentId) return
    try {
      const ass = await c.getClipSubtitles(projectId, momentId)
      if (get().momentId === momentId) set({ ass, assBox: doc?.subtitles ?? null })
    } catch (err) {
      set({ error: toUiError(err) })
    }
  }

  async function save(): Promise<void> {
    const c = client()
    const { projectId, momentId, doc, comp } = get()
    if (!c || !projectId || !momentId || !doc) return
    const editDirty = dirtyEdit
    const compDirty = dirtyComp
    dirtyEdit = dirtyComp = false
    if (!editDirty && !compDirty) return
    set({ saving: true })
    try {
      if (compDirty && comp) {
        const clip = { ...comp, subtitles: doc.subtitles, banner: doc.banner }
        const moved = JSON.stringify(doc.subtitles) !== JSON.stringify(comp.subtitles)
        compAuto = compAuto.filter((name) => !(name === 'subtitles' && moved))
        await c.putClipComposition(projectId, momentId, clipToSave(clip, compAuto, compFillFromBatch))
        set({ comp: clip })
      }
      if (editDirty) {
        const view = await c.putClipEdit(projectId, momentId, { edit: doc.edit, start: doc.start, end: doc.end })
        if (get().momentId !== momentId) return
        set({ view })
        // the engine normalises (merges cuts, regroups phrases): adopt it unless the user kept editing
        if (!dirtyEdit) set((s) => (s.doc ? { doc: { ...s.doc, edit: view.edit, start: view.start, end: view.end } } : s))
        if (!view.proxy.ready && !view.proxy.task_id) void get().ensureProxy()
      }
      await refreshAss()
      if (editDirty) void useMomentsStore.getState().load() // trim changes the moment bounds
    } catch (err) {
      set({ error: toUiError(err) })
    } finally {
      set({ saving: false })
    }
  }

  function schedule(editChanged: boolean, compChanged: boolean): void {
    dirtyEdit ||= editChanged
    dirtyComp ||= compChanged
    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = setTimeout(() => void save(), SAVE_DELAY_MS)
  }

  function replaceDoc(next: Snapshot, prev: Snapshot): void {
    const editChanged = next.edit !== prev.edit || next.start !== prev.start || next.end !== prev.end
    const compChanged = next.subtitles !== prev.subtitles || next.banner !== prev.banner
    set({ doc: next })
    if (editChanged || compChanged) schedule(editChanged, compChanged)
  }

  return {
    projectId: null,
    momentId: null,
    view: null,
    comp: null,
    doc: null,
    past: [],
    future: [],
    styles: [],
    ass: null,
    assBox: null,
    t: 0,
    selection: null,
    saving: false,
    loading: false,
    error: null,

    load: async (momentId) => {
      const c = client()
      const pid = useProjectStore.getState().current?.id
      if (!c || !pid) return
      const clips = selectedClips(useMomentsStore.getState().moments)
      const mid = momentId ?? get().momentId ?? clips[0]?.id ?? null
      if (get().projectId !== pid || get().momentId !== mid) {
        set({ view: null, comp: null, doc: null, past: [], future: [], ass: null, selection: null, t: 0 })
      }
      set({ projectId: pid, momentId: mid, loading: true, error: null })
      if (!mid) return set({ loading: false })
      try {
        const [view, comp, styles] = await Promise.all([
          c.ensureClipProxy(pid, mid),
          c.getClipComposition(pid, mid),
          get().styles.length ? Promise.resolve(get().styles) : c.listSubtitleStyles(),
        ])
        if (get().momentId !== mid) return
        const doc: Snapshot = {
          edit: view.edit, start: view.start, end: view.end, splits: [],
          subtitles: comp.clip.subtitles ?? null, banner: comp.clip.banner ?? null,
        }
        compAuto = comp.auto_overlays ?? []
        compFillFromBatch = comp.fill_from_batch ?? false
        set({ view, comp: comp.clip, styles, doc })
        await refreshAss()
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

    apply: (fn, coalesceKey) => {
      const prev = get().doc
      if (!prev) return
      const next = fn(prev)
      if (next === prev) return
      const now = Date.now()
      const merge = coalesceKey && lastKey && lastKey.key === coalesceKey && now - lastKey.at < COALESCE_MS
      lastKey = coalesceKey ? { key: coalesceKey, at: now } : null
      if (!merge) set((s) => ({ past: [...s.past, prev].slice(-HISTORY_LIMIT), future: [] }))
      replaceDoc(next, prev)
    },

    undo: () => {
      const { past, doc } = get()
      if (!past.length || !doc) return
      const prev = past[past.length - 1]
      lastKey = null
      set({ past: past.slice(0, -1), future: [doc, ...get().future] })
      replaceDoc(prev, doc)
    },

    redo: () => {
      const { future, doc } = get()
      if (!future.length || !doc) return
      const next = future[0]
      lastKey = null
      set({ future: future.slice(1), past: [...get().past, doc] })
      replaceDoc(next, doc)
    },

    setT: (t) => set({ t }),
    select: (selection) => set({ selection }),

    splitAtPlayhead: () => {
      const { doc, t } = get()
      if (!doc) return
      const src = toSrc(docSegments(doc), t)
      get().apply((d) => ({ ...d, splits: [...d.splits, Math.round(src * 1000) / 1000] }))
    },

    deleteSelection: () => {
      const { selection, doc } = get()
      if (!doc || !selection) return
      if (selection.kind === 'cue') {
        get().setCues((cues) => cues.filter((c) => c.id !== selection.id))
      } else {
        const all = piecesOf(doc) // selection.index addresses pieces in time order
        const piece = all[selection.index]
        if (!piece || all.length <= 1) return
        get().apply((d) => ({ ...d, edit: { ...d.edit, cuts: addCut(d.edit.cuts ?? [], piece[0], piece[1]) } }))
      }
      set({ selection: null })
    },

    setCues: (fn, coalesceKey) => {
      const view = get().view
      get().apply((d) => {
        const base = d.edit.cues ?? view?.cues ?? []
        return { ...d, edit: { ...d.edit, cues: fn(base.map((c) => ({ ...c, words: [...c.words] }))) } }
      }, coalesceKey)
    },

    resetCues: () => get().apply((d) => ({ ...d, edit: { ...d.edit, cues: null } })),

    ensureProxy: async () => {
      const c = client()
      const { projectId, momentId } = get()
      if (!c || !projectId || !momentId) return
      try {
        const view = await c.ensureClipProxy(projectId, momentId)
        if (get().momentId === momentId) set({ view })
      } catch (err) {
        set({ error: toUiError(err) })
      }
    },

    render: async () => {
      const c = client()
      const { projectId, momentId } = get()
      if (!c || !projectId || !momentId) return null
      await get().flush()
      try {
        const task = await c.renderClip(projectId, momentId)
        useEngineStore.getState().addTask(task)
        return task.id
      } catch (err) {
        set({ error: toUiError(err) })
        return null
      }
    },

    uploadMusic: async (path) => {
      const c = client()
      const { projectId } = get()
      if (!c || !projectId) return
      try {
        const info = await c.uploadMusic(projectId, path)
        get().setMusic({ asset: info.asset, offset: 0 })
      } catch (err) {
        set({ error: toUiError(err) })
      }
    },

    setMusic: (patch, coalesceKey) => {
      get().apply((d) => {
        if (patch === null) return { ...d, edit: { ...d.edit, music: null } }
        const prev = d.edit.music ?? { asset: '', volume: MUSIC_DEFAULTS.volume, duck_db: MUSIC_DEFAULTS.duck_db, offset: 0 }
        const music = { ...prev, ...patch }
        return music.asset ? { ...d, edit: { ...d.edit, music } } : d
      }, coalesceKey)
    },

    saveStylePreset: async (name) => {
      const c = client()
      const { view, doc } = get()
      if (!c || !view || !doc) return
      try {
        const preset = await c.createSubtitlePreset({
          name, base: doc.edit.style_id ?? view.style.id, overrides: doc.edit.style ?? {},
        })
        set((s) => ({ styles: [...s.styles, preset] }))
        get().apply((d) => ({ ...d, edit: { ...d.edit, style_id: preset.id, style: {} } }))
      } catch (err) {
        set({ error: toUiError(err) })
      }
    },

    deleteStylePreset: async (id) => {
      const c = client()
      if (!c) return
      try {
        const styles = await c.deleteSubtitlePreset(id)
        set({ styles })
        // the engine falls back to the default style; say so in the document too
        if (get().doc?.edit.style_id === id) get().apply((d) => ({ ...d, edit: { ...d.edit, style_id: null } }))
      } catch (err) {
        set({ error: toUiError(err) })
      }
    },

    applyMusicToAll: async () => {
      const c = client()
      const { projectId, momentId } = get()
      if (!c || !projectId || !momentId) return false
      await get().flush()
      try {
        const view = await c.applyClipMusicToAll(projectId, momentId)
        if (get().momentId === momentId) set({ view })
        return true
      } catch (err) {
        set({ error: toUiError(err) })
        return false
      }
    },

    flush: async () => {
      if (saveTimer) clearTimeout(saveTimer)
      saveTimer = null
      await save()
    },
  }
})

/** Video pieces in time order (kept segments split at the user's split points). */
export function piecesOf(doc: Snapshot): Seg[] {
  return pieces(docSegments(doc), doc.splits)
}

/** Banner visibility in output seconds (null range = the whole clip). */
export function bannerOut(doc: Snapshot): [number, number] {
  const segs = docSegments(doc)
  const r = doc.edit.banner_range
  if (!r) return [0, toOut(segs, doc.end)]
  return [toOut(segs, r.start), toOut(segs, r.end)]
}
