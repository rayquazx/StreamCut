// Moments of the current project: list, filters, sorting, selection, edits.
import { create } from 'zustand'
import type { LabelsExportResult, ManualMomentCreate, Moment, MomentCategory, MomentPatch, WhisperModelName } from '@streamcut/shared'
import { toUiError, type UiError } from '../lib/errors'
import { useEngineStore } from './engine'
import { useProjectStore } from './project'

/** 'review' = moments the engine is unsure about (low confidence or a sanity flag); 'rejected' = 👎 (hidden elsewhere). */
export type CategoryFilter = 'all' | 'review' | 'rejected' | MomentCategory
export type SortKey = 'score' | 'time' | 'duration'
export const PAGE = 20
export const CATEGORIES: MomentCategory[] = ['funny', 'rage', 'sad', 'hype', 'wholesome']

interface MomentsStore {
  projectId: string | null
  moments: Moment[]
  ready: boolean
  hasChat: boolean
  classifier: string | null
  loading: boolean
  error: UiError | null
  filter: CategoryFilter
  sort: SortKey
  visible: number
  activeId: string | null
  busy: boolean
  load(): Promise<void>
  reset(): void
  setFilter(f: CategoryFilter): void
  setSort(s: SortKey): void
  showMore(): void
  setActive(id: string | null): void
  patch(id: string, patch: Partial<MomentPatch>): Promise<void>
  toggleSelected(id: string): Promise<void>
  vote(id: string, value: -1 | 1): Promise<void>
  setCategory(id: string, category: MomentCategory): Promise<void>
  rescore(): Promise<void>
  addManual(body: ManualMomentCreate): Promise<boolean>
  deleteManual(id: string): Promise<void>
  merge(a: string, b: string): Promise<void>
  exportLabels(reviewedUntil?: number): Promise<LabelsExportResult | null>
  startAnalysis(model?: WhisperModelName, reclassify?: boolean): Promise<void>
}

const client = () => useEngineStore.getState().client
const currentId = () => useProjectStore.getState().current?.id ?? null

export const useMomentsStore = create<MomentsStore>((set, get) => ({
  projectId: null,
  moments: [],
  ready: false,
  hasChat: false,
  classifier: null,
  loading: false,
  error: null,
  filter: 'all',
  sort: 'score',
  visible: PAGE,
  activeId: null,
  busy: false,

  load: async () => {
    const c = client()
    const id = currentId()
    if (!c || !id) return
    if (get().projectId !== id) get().reset()
    set({ loading: true, projectId: id })
    try {
      const res = await c.listMoments(id)
      if (currentId() !== id) return
      const activeId = get().activeId && res.moments.some((m) => m.id === get().activeId) ? get().activeId : (res.moments[0]?.id ?? null)
      set({ moments: res.moments, ready: res.ready, hasChat: res.has_chat, classifier: res.classifier ?? null, error: null, activeId })
    } catch (err) {
      set({ error: toUiError(err) })
    } finally {
      set({ loading: false })
    }
  },

  reset: () =>
    set({ projectId: null, moments: [], ready: false, hasChat: false, classifier: null, error: null, visible: PAGE, activeId: null, filter: 'all' }),

  setFilter: (filter) => set({ filter, visible: PAGE }),
  setSort: (sort) => set({ sort }),
  showMore: () => set((s) => ({ visible: s.visible + PAGE })),
  setActive: (activeId) => set({ activeId }),

  patch: async (momentId, patch) => {
    const c = client()
    const id = get().projectId
    if (!c || !id) return
    const before = get().moments.find((m) => m.id === momentId)
    if (!before) return
    // Optimistic update for instant UI feedback; rolled back on error.
    set({
      moments: get().moments.map((m) =>
        m.id === momentId
          ? {
              ...m,
              ...(patch.selected != null ? { selected: patch.selected } : {}),
              ...(patch.vote != null ? { vote: patch.vote } : {}),
              ...(patch.category != null ? { category: patch.category } : {}),
              ...(patch.start != null ? { start: patch.start, edited: true } : {}),
              ...(patch.end != null ? { end: patch.end, edited: true } : {}),
            }
          : m,
      ),
    })
    try {
      const updated = await c.updateMoment(id, momentId, patch)
      if (get().projectId !== id || currentId() !== id) return
      set((s) => ({ moments: s.moments.map((m) => (m.id === momentId ? updated : m)), error: null }))
    } catch (err) {
      if (get().projectId !== id || currentId() !== id) return
      set((s) => ({
        moments: s.moments.map((m) => (m.id === momentId ? before : m)),
        error: toUiError(err),
      }))
    }
  },

  toggleSelected: async (momentId) => {
    const m = get().moments.find((x) => x.id === momentId)
    if (m) await get().patch(momentId, { selected: !m.selected })
  },

  vote: async (momentId, value) => {
    const m = get().moments.find((x) => x.id === momentId)
    if (m) await get().patch(momentId, { vote: m.vote === value ? 0 : value })
  },

  setCategory: async (momentId, category) => {
    const m = get().moments.find((x) => x.id === momentId)
    if (m && m.category !== category) await get().patch(momentId, { category })
  },

  rescore: async () => {
    const c = client()
    const id = get().projectId ?? currentId()
    if (!c || !id) return
    set({ busy: true })
    try {
      const res = await c.rescoreMoments(id, {})
      set({ moments: res.moments, ready: res.ready, hasChat: res.has_chat, classifier: res.classifier ?? null, error: null })
    } catch (err) {
      set({ error: toUiError(err) })
    } finally {
      set({ busy: false })
    }
  },

  addManual: async (body) => {
    const c = client()
    const id = get().projectId
    if (!c || !id) return false
    try {
      const m = await c.addManualMoment(id, body)
      if (get().projectId !== id) return false
      set((s) => ({ moments: [...s.moments, m], activeId: m.id, filter: 'all', error: null }))
      return true
    } catch (err) {
      set({ error: toUiError(err) })
      return false
    }
  },

  deleteManual: async (momentId) => {
    const c = client()
    const id = get().projectId
    if (!c || !id) return
    try {
      const res = await c.deleteManualMoment(id, momentId)
      if (get().projectId !== id) return
      set({ moments: res.moments, activeId: res.moments[0]?.id ?? null, error: null })
    } catch (err) {
      set({ error: toUiError(err) })
    }
  },

  merge: async (a, b) => {
    const c = client()
    const id = get().projectId
    if (!c || !id) return
    try {
      const m = await c.mergeMoments(id, [a, b])
      if (get().projectId !== id) return
      set((s) => ({
        moments: [...s.moments.map((x) => (x.id === a || x.id === b ? { ...x, selected: false } : x)), m],
        activeId: m.id, filter: 'all', error: null,
      }))
    } catch (err) {
      set({ error: toUiError(err) })
    }
  },

  exportLabels: async (reviewedUntil) => {
    const c = client()
    const id = get().projectId
    if (!c || !id) return null
    try {
      return await c.exportLabels(id, reviewedUntil)
    } catch (err) {
      set({ error: toUiError(err) })
      return null
    }
  },

  startAnalysis: async (model, reclassify) => {
    const c = client()
    const id = currentId()
    if (!c || !id) return
    set({ busy: true, error: null })
    try {
      const task = await c.startAnalysis(id, model, reclassify)
      useEngineStore.getState().addTask(task)
      void useProjectStore.getState().refresh()
    } catch (err) {
      set({ error: toUiError(err) })
    } finally {
      set({ busy: false })
    }
  },
}))

// --- selectors (pure, unit-tested) ---------------------------------------------

export const duration = (m: Moment) => Math.max(0, m.end - m.start)

export function filterAndSort(moments: Moment[], filter: CategoryFilter, sort: SortKey): Moment[] {
  const rejected = (m: Moment) => m.vote === -1
  const keep: (m: Moment) => boolean =
    filter === 'rejected' ? rejected
    : filter === 'all' ? (m) => !rejected(m)
    : filter === 'review' ? (m) => !rejected(m) && m.needs_review
    : (m) => !rejected(m) && m.category === filter
  const list = moments.filter(keep)
  const by: Record<SortKey, (a: Moment, b: Moment) => number> = {
    score: (a, b) => b.score - a.score || a.start - b.start,
    time: (a, b) => a.start - b.start,
    duration: (a, b) => duration(b) - duration(a) || b.score - a.score,
  }
  return [...list].sort(by[sort])
}

export function categoryCounts(moments: Moment[]): Record<CategoryFilter, number> {
  const counts: Record<CategoryFilter, number> = { all: 0, review: 0, rejected: 0, funny: 0, rage: 0, sad: 0, hype: 0, wholesome: 0 }
  for (const m of moments) {
    if (m.vote === -1) {
      counts.rejected++
      continue
    }
    counts.all++
    counts[m.category]++
    if (m.needs_review) counts.review++
  }
  return counts
}

export interface SelectionSummary {
  count: number
  totalS: number
  avgS: number
  left: number
}

export function selectionSummary(moments: Moment[]): SelectionSummary {
  const picked = moments.filter((m) => m.selected)
  const totalS = picked.reduce((s, m) => s + duration(m), 0)
  return { count: picked.length, totalS, avgS: picked.length ? totalS / picked.length : 0, left: moments.length - picked.length }
}

/** A glued clip is 15-90 s (mirror of the engine's MERGE_MAX_S). */
export const MERGE_MAX_S = 90

/** Output length of two moments glued together (overlap counted once, the gap cut). */
export function mergedLength(a: Moment, b: Moment): number {
  const [x, y] = a.start <= b.start ? [a, b] : [b, a]
  return (Math.max(x.end, y.end) - x.start) - Math.max(0, y.start - x.end)
}

/** The nearest moments before and after `m` in time (rejected ones are skipped). */
export function mergeNeighbors(moments: Moment[], m: Moment): { prev: Moment | null; next: Moment | null } {
  const others = moments.filter((x) => x.id !== m.id && x.vote !== -1).sort((p, q) => p.start - q.start)
  const prev = [...others].reverse().find((x) => x.start < m.start) ?? null
  const next = others.find((x) => x.start >= m.start) ?? null
  return { prev, next }
}
