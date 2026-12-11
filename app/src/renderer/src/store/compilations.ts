// Compilations: clips picked in the library (by hand or «build the best») joined into one longer video.
import { create } from 'zustand'
import type { Compilation, CompilationClip, CompilationRequest, LibraryClip } from '@streamcut/shared'
import { notifyError } from '../lib/notify'
import { useEngineStore } from './engine'
import { PERIOD_DAYS, type LibraryFilters } from './library'

export type CompilationOptions = Omit<CompilationRequest, 'title' | 'clips'>

export const DEFAULT_OPTIONS: Required<CompilationOptions> = {
  format: 'auto', resolution: '1080p', fps: 30, transition: 'none', intro: true, loudnorm: true,
}
export const BEST_TOP_N = 10
export const BEST_MAX_TOTAL_S = 600

const key = (c: { project_id: string; moment_id: string }) => `${c.project_id}/${c.moment_id}`

/** The same chapter lines the engine writes (<name>.chapters.txt): the first one at 0:00. */
export function chapterTime(t: number): string {
  const s = Math.round(t)
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = String(s % 60).padStart(2, '0')
  return h ? `${h}:${String(m).padStart(2, '0')}:${sec}` : `${m}:${sec}`
}

export function chaptersText(clips: CompilationClip[]): string {
  return clips.map((c, i) => `${chapterTime(i === 0 ? 0 : (c.at ?? 0))} ${c.title}`).join('\n')
}

interface CompilationsStore {
  basket: LibraryClip[]
  title: string
  options: Required<CompilationOptions>
  items: Compilation[]
  loaded: boolean
  busy: boolean
  has(clip: LibraryClip): boolean
  toggle(clip: LibraryClip): void
  move(index: number, by: -1 | 1): void
  removeAt(index: number): void
  clear(): void
  setTitle(title: string): void
  setOptions(patch: Partial<CompilationOptions>): void
  /** «Build the best» with the library filters: replaces the picked clips. */
  pickBest(filters: LibraryFilters, topN?: number, now?: number): Promise<void>
  load(): Promise<void>
  start(): Promise<Compilation | null>
  forget(id: string): Promise<void>
}

const client = () => useEngineStore.getState().client

export const useCompilationsStore = create<CompilationsStore>((set, get) => ({
  basket: [],
  title: '',
  options: { ...DEFAULT_OPTIONS },
  items: [],
  loaded: false,
  busy: false,

  has: (clip) => get().basket.some((c) => key(c) === key(clip)),
  toggle: (clip) =>
    set((s) => ({ basket: s.basket.some((c) => key(c) === key(clip)) ? s.basket.filter((c) => key(c) !== key(clip)) : [...s.basket, clip] })),
  move: (index, by) =>
    set((s) => {
      const to = index + by
      if (to < 0 || to >= s.basket.length) return s
      const basket = [...s.basket]
      ;[basket[index], basket[to]] = [basket[to], basket[index]]
      return { basket }
    }),
  removeAt: (index) => set((s) => ({ basket: s.basket.filter((_, i) => i !== index) })),
  clear: () => set({ basket: [] }),
  setTitle: (title) => set({ title }),
  setOptions: (patch) => set((s) => ({ options: { ...s.options, ...patch } })),

  async pickBest(filters, topN = BEST_TOP_N, now = Date.now() / 1000) {
    const c = client()
    if (!c) return
    set({ busy: true })
    try {
      const res = await c.pickCompilation({
        category: filters.category ?? undefined,
        streamer: filters.streamer ?? undefined,
        date_from: filters.period === 'all' ? undefined : now - PERIOD_DAYS[filters.period] * 86400,
        selected_only: filters.selected || undefined,
        top_n: topN,
        max_total_s: BEST_MAX_TOTAL_S,
      })
      set({ basket: res.clips })
    } catch (err) {
      notifyError(err, 'compilation.pick')
    } finally {
      set({ busy: false })
    }
  },

  async load() {
    const c = client()
    if (!c) return
    try {
      set({ items: await c.listCompilations(), loaded: true })
    } catch (err) {
      notifyError(err, 'compilation.list', { silent: true })
      set({ loaded: true })
    }
  },

  async start() {
    const c = client()
    const { basket, title, options } = get()
    if (!c || basket.length === 0) return null
    set({ busy: true })
    try {
      const comp = await c.startCompilation({
        title: title.trim() || basket[0].title,
        clips: basket.map((x) => ({ project_id: x.project_id, moment_id: x.moment_id })),
        ...options,
      })
      set((s) => ({ items: [comp, ...s.items.filter((x) => x.id !== comp.id)], basket: [], title: '' }))
      return comp
    } catch (err) {
      notifyError(err, 'compilation.start')
      return null
    } finally {
      set({ busy: false })
    }
  },

  async forget(id) {
    const c = client()
    if (!c) return
    try {
      set({ items: await c.deleteCompilation(id) })
    } catch (err) {
      notifyError(err, 'compilation.delete')
    }
  },
}))
