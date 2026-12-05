// Export screen state: batch settings (debounced save), queue state, live progress from the task's items.
import { create } from 'zustand'
import type { ExportJob, ExportPreset, ExportSettings, ExportState, TaskInfo } from '@streamcut/shared'
import { toUiError, type UiError } from '../lib/errors'
import { useEngineStore } from './engine'
import { useProjectStore } from './project'

export const SAVE_DELAY_MS = 300
const PRESET_FIELDS = ['container', 'codec', 'resolution', 'fps'] as const

interface ExportStore {
  projectId: string | null
  state: ExportState | null
  presets: ExportPreset[]
  error: UiError | null
  busy: boolean
  load(): Promise<void>
  refresh(): Promise<void>
  update(patch: Partial<ExportSettings>): void
  start(): Promise<void>
  cancelAll(): Promise<void>
  cancel(momentId: string): Promise<void>
  retry(momentId: string): Promise<void>
  /** Continue an export cut off by closing the app (only the unfinished clips). */
  resume(): Promise<void>
  flush(): Promise<void>
}

const client = () => useEngineStore.getState().client

/** Choosing a preset fills its fields; editing a field by hand makes the settings "custom". */
export function applyPatch(s: ExportSettings, patch: Partial<ExportSettings>, presets: ExportPreset[]): ExportSettings {
  if (patch.preset && patch.preset !== 'custom') {
    const p = presets.find((x) => x.id === patch.preset)
    if (p) return { ...s, ...patch, container: p.container, codec: p.codec, resolution: p.resolution, fps: p.fps }
  }
  const next = { ...s, ...patch }
  if (!patch.preset && PRESET_FIELDS.some((f) => f in patch && patch[f] !== s[f])) next.preset = 'custom'
  if (next.container === 'webm') next.codec = 'h264' // VP9 is implied by webm
  if (next.container === 'mp4' && next.codec === 'prores') next.codec = 'h264'
  return next
}

/** Jobs with live progress from the running task (WebSocket), falling back to the last fetched state. */
export function liveJobs(state: ExportState | null, task: TaskInfo | undefined): ExportJob[] {
  if (!state) return []
  if (!task?.items || (task.status !== 'running' && task.status !== 'queued')) return state.jobs
  const items = Object.fromEntries(task.items.map((i) => [i.id, i]))
  return state.jobs.map((j) => {
    const it = items[j.moment_id]
    return it ? { ...j, status: it.status, progress: it.progress, eta_s: it.eta_s, encoder: it.detail ?? j.encoder } : j
  })
}

let timer: ReturnType<typeof setTimeout> | null = null
let pending: ExportSettings | null = null

export const useExportStore = create<ExportStore>((set, get) => {
  const pid = () => useProjectStore.getState().current?.id ?? null

  async function save(): Promise<void> {
    const c = client()
    const id = get().projectId
    const body = pending
    pending = null
    if (!c || !id || !body) return
    try {
      await c.putExportSettings(id, body)
      if (!pending) await get().refresh() // too_long flags depend on the preset
    } catch (err) {
      set({ error: toUiError(err) })
    }
  }

  async function call(fn: (id: string) => Promise<ExportState>): Promise<void> {
    const id = get().projectId
    if (!id) return
    set({ busy: true })
    try {
      set({ state: await fn(id), error: null })
    } catch (err) {
      set({ error: toUiError(err) })
    } finally {
      set({ busy: false })
    }
  }

  return {
    projectId: null,
    state: null,
    presets: [],
    error: null,
    busy: false,

    load: async () => {
      const c = client()
      const id = pid()
      if (!c || !id) return
      if (get().projectId !== id) set({ state: null })
      set({ projectId: id })
      try {
        const [state, presets] = await Promise.all([c.getExportState(id), get().presets.length ? Promise.resolve(get().presets) : c.listExportPresets()])
        if (get().projectId === id) set({ state, presets, error: null })
      } catch (err) {
        set({ error: toUiError(err) })
      }
    },

    refresh: async () => {
      const c = client()
      const id = get().projectId
      if (!c || !id) return
      try {
        const state = await c.getExportState(id)
        if (get().projectId === id) set({ state: pending ? { ...state, settings: get().state?.settings ?? state.settings } : state })
      } catch (err) {
        set({ error: toUiError(err) })
      }
    },

    update: (patch) => {
      const state = get().state
      if (!state) return
      const settings = applyPatch(state.settings, patch, get().presets)
      set({ state: { ...state, settings } })
      pending = settings
      if (timer) clearTimeout(timer)
      timer = setTimeout(() => void save(), SAVE_DELAY_MS)
    },

    start: async () => {
      await get().flush()
      await call((id) => client()!.startExport(id)) // progress then arrives over the WebSocket
    },

    cancelAll: async () => {
      const taskId = get().state?.task_id
      const c = client()
      if (!c || !taskId) return
      try {
        await c.cancelTask(taskId)
      } catch (err) {
        set({ error: toUiError(err) })
      }
    },

    cancel: (mid) => call((id) => client()!.cancelExportClip(id, mid)),
    retry: (mid) => call((id) => client()!.retryExportClip(id, mid)),
    resume: () => call((id) => client()!.resumeExport(id)),

    flush: async () => {
      if (timer) clearTimeout(timer)
      timer = null
      await save()
    },
  }
})
