// «Первая настройка»: the speech model is not in the installer (~480 MB), so on first launch the app
// downloads the missing models one by one with total progress, speed and time left. The engine
// resumes partial files and checks sha256, so «Повторить» after a dropped connection continues.
import { create } from 'zustand'
import type { ModelInfo, TaskInfo, WhisperModelName } from '@streamcut/shared'
import { isActive, useEngineStore } from './engine'
import { logWarn, notifyError } from '../lib/notify'

/** Models the analysis needs: the chosen Whisper plus the small ones (bundled in the installer),
 *  then extras picked in the first-run wizard (`cuda-runtime` for Whisper on the GPU). */
export function requiredModels(whisper: WhisperModelName, extra: string[] = []): string[] {
  return [`whisper-${whisper}`, 'yamnet', 'sentiment', 'yunet', ...extra]
}

export type SetupPhase = 'idle' | 'needed' | 'downloading' | 'failed' | 'done'

export interface SetupProgress {
  /** 0..1 over all missing models. */
  value: number
  downloaded: number
  total: number
  speed: number | null
  eta: number | null
}

interface SetupStore {
  phase: SetupPhase
  /** Missing models, in download order. */
  queue: ModelInfo[]
  /** Index in `queue` being downloaded. */
  current: number
  taskId: string | null
  /** Failed task: error code (i18n errors.<code>) and the model it was for. */
  error: { code: string; model: string } | null
  skipped: boolean
  check(whisper: WhisperModelName, extra?: string[]): Promise<void>
  start(): Promise<void>
  skip(): void
}

let unsubscribe: (() => void) | null = null

export const useSetupStore = create<SetupStore>((set, get) => {
  /** Follow the current download task; go to the next model when it finishes. */
  function watch(taskId: string): void {
    unsubscribe?.()
    const onTask = (task: TaskInfo | undefined) => {
      if (!task || isActive(task) || get().taskId !== taskId) return
      unsubscribe?.()
      unsubscribe = null
      if (task.status === 'done') {
        const next = get().current + 1
        if (next < get().queue.length) {
          set({ current: next })
          void download()
        } else {
          set({ phase: 'done', taskId: null })
        }
      } else if (task.status === 'cancelled') {
        set({ phase: 'needed', taskId: null })
      } else {
        const model = get().queue[get().current]?.id ?? ''
        set({ phase: 'failed', taskId: null, error: { code: task.error_code ?? 'model_download_failed', model } })
      }
    }
    unsubscribe = useEngineStore.subscribe((s) => onTask(s.tasks[taskId]))
    onTask(useEngineStore.getState().tasks[taskId])
  }

  async function download(): Promise<void> {
    const client = useEngineStore.getState().client
    const model = get().queue[get().current]
    if (!client || !model) return
    try {
      const task = await client.downloadModel(model.id)
      useEngineStore.getState().addTask(task)
      set({ taskId: task.id })
      watch(task.id)
    } catch (err) {
      set({ phase: 'failed', error: { code: 'model_download_failed', model: model.id } })
      notifyError(err, 'setup.download', { silent: true }) // the setup screen shows the failure
    }
  }

  return {
    phase: 'idle',
    queue: [],
    current: 0,
    taskId: null,
    error: null,
    skipped: false,

    check: async (whisper, extra = []) => {
      const client = useEngineStore.getState().client
      if (!client || get().phase === 'downloading') return
      let models: ModelInfo[]
      try {
        models = await client.listModels()
      } catch (err) {
        logWarn('setup.check', 'cannot list models', err) // the engine reports its own problems; do not block the app
        return
      }
      const need = requiredModels(whisper, extra)
      const queue = need.map((id) => models.find((m) => m.id === id)).filter((m): m is ModelInfo => !!m && !m.installed)
      set({ queue, current: 0, error: null, phase: queue.length ? 'needed' : 'done' })
      if (queue.length && !get().skipped) await get().start()
    },

    start: async () => {
      if (!get().queue.length) return
      set({ phase: 'downloading', error: null, skipped: false })
      await download()
    },

    skip: () => set({ skipped: true }),
  }
})

/** Total progress across the queue from the current task's byte counters. */
export function setupProgress(queue: ModelInfo[], current: number, task: TaskInfo | undefined): SetupProgress {
  const total = queue.reduce((sum, m) => sum + m.approx_bytes, 0)
  const finished = queue.slice(0, current).reduce((sum, m) => sum + m.approx_bytes, 0)
  const tr = task?.transfer
  const inCurrent = tr ? tr.downloaded_bytes : (task?.progress ?? 0) * (queue[current]?.approx_bytes ?? 0)
  const downloaded = Math.min(total, finished + inCurrent)
  const speed = tr?.speed_bps ?? null
  return {
    value: total ? downloaded / total : 0,
    downloaded,
    total,
    speed,
    eta: speed ? (total - downloaded) / speed : null,
  }
}
