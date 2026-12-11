// Clip library: every moment of every project, searched by streamer, category, date and words said in it.
import { create } from 'zustand'
import type { LibraryClip, LibraryFacet, LibraryQuery } from '@streamcut/shared'
import { toUiError, type UiError } from '../lib/errors'
import { notifyError } from '../lib/notify'
import { useEditorStore } from './editor'
import { useEngineStore } from './engine'
import { useMomentsStore } from './moments'
import { useNavigation } from './navigation'
import { useProjectStore } from './project'

export const LIBRARY_PAGE = 40
export type LibraryPeriod = 'all' | 'week' | 'month' | 'year'
export type LibrarySort = LibraryQuery['sort']

export const PERIOD_DAYS: Record<Exclude<LibraryPeriod, 'all'>, number> = { week: 7, month: 30, year: 365 }

export interface LibraryFilters {
  q: string
  streamer: string | null
  category: string | null
  period: LibraryPeriod
  selected: boolean
  exported: boolean
  sort: LibrarySort
}

export const DEFAULT_FILTERS: LibraryFilters = {
  q: '', streamer: null, category: null, period: 'all', selected: false, exported: false, sort: 'relevance',
}

/** The engine query for these filters (`now` in epoch seconds, for the period). */
export function toQuery(f: LibraryFilters, offset: number, now = Date.now() / 1000): Partial<LibraryQuery> {
  return {
    q: f.q.trim() || undefined,
    streamer: f.streamer ?? undefined,
    category: f.category ?? undefined,
    date_from: f.period === 'all' ? undefined : now - PERIOD_DAYS[f.period] * 86400,
    selected: f.selected || undefined,
    exported: f.exported || undefined,
    // without words to match, "relevance" means best first
    sort: f.sort === 'relevance' && !f.q.trim() ? 'score' : f.sort,
    offset,
    limit: LIBRARY_PAGE,
  }
}

/** Snippet text split into plain and highlighted ([[hit]]) parts. */
export function snippetParts(snippet: string): { text: string; hit: boolean }[] {
  return snippet
    .split(/(\[\[.*?\]\])/)
    .filter(Boolean)
    .map((part) => (part.startsWith('[[') && part.endsWith(']]') ? { text: part.slice(2, -2), hit: true } : { text: part, hit: false }))
}

interface LibraryStore {
  filters: LibraryFilters
  items: LibraryClip[]
  total: number
  streamers: LibraryFacet[]
  categories: LibraryFacet[]
  loading: boolean
  error: UiError | null
  /** first load done (the empty state is only shown after it) */
  loaded: boolean
  setFilters(patch: Partial<LibraryFilters>): void
  search(): Promise<void>
  more(): Promise<void>
  rebuild(): Promise<void>
  /** Switch to the clip's project and show it on «Моменты» (or in the editor if it is selected). */
  open(clip: LibraryClip, where: 'moments' | 'editor'): Promise<void>
}

const client = () => useEngineStore.getState().client
let seq = 0

export const useLibraryStore = create<LibraryStore>((set, get) => ({
  filters: DEFAULT_FILTERS,
  items: [],
  total: 0,
  streamers: [],
  categories: [],
  loading: false,
  error: null,
  loaded: false,

  setFilters: (patch) => {
    set((s) => ({ filters: { ...s.filters, ...patch } }))
    void get().search()
  },

  search: async () => {
    const c = client()
    if (!c) return
    const mine = ++seq
    set({ loading: true, error: null })
    try {
      const page = await c.searchLibrary(toQuery(get().filters, 0))
      if (mine !== seq) return
      set({ items: page.items, total: page.total, streamers: page.streamers, categories: page.categories, loaded: true })
    } catch (err) {
      if (mine === seq) set({ error: toUiError(err), loaded: true })
    } finally {
      if (mine === seq) set({ loading: false })
    }
  },

  more: async () => {
    const c = client()
    const { items, total, loading, filters } = get()
    if (!c || loading || items.length >= total) return
    const mine = ++seq
    set({ loading: true })
    try {
      const page = await c.searchLibrary(toQuery(filters, items.length))
      if (mine !== seq) return
      set((s) => ({ items: [...s.items, ...page.items], total: page.total }))
    } catch (err) {
      notifyError(err, 'library.more')
    } finally {
      if (mine === seq) set({ loading: false })
    }
  },

  rebuild: async () => {
    const c = client()
    if (!c) return
    set({ loading: true })
    try {
      await c.rebuildLibrary()
    } catch (err) {
      notifyError(err, 'library.rebuild')
    } finally {
      set({ loading: false })
    }
    await get().search()
  },

  open: async (clip, where) => {
    try {
      if (useProjectStore.getState().current?.id !== clip.project_id) {
        if (!(await useProjectStore.getState().open(clip.project_id))) return
      }
      await useMomentsStore.getState().load()
      // a category filter on «Моменты» could hide the clip
      useMomentsStore.getState().setFilter('all')
      useMomentsStore.getState().setActive(clip.moment_id)
      if (where === 'editor' && clip.selected) {
        useEditorStore.setState({ momentId: clip.moment_id })
        useNavigation.getState().go('editor')
      } else {
        useNavigation.getState().go('moments')
      }
    } catch (err) {
      notifyError(err, 'library.open')
    }
  },
}))
