// Current project + recent projects (read from the engine's projects folder).
import { create } from 'zustand'
import type { Project, TaskInfo } from '@streamcut/shared'
import { EngineApiError } from '../api/engineClient'
import { useEngineStore } from './engine'
import { notifyError } from '../lib/notify'

const LAST_PROJECT_KEY = 'streamcut.lastProjectId'

function remember(id: string | null): void {
  try {
    if (id) localStorage.setItem(LAST_PROJECT_KEY, id)
    else localStorage.removeItem(LAST_PROJECT_KEY)
  } catch {
    // storage unavailable: not critical
  }
}

export function lastProjectId(): string | null {
  try {
    return localStorage.getItem(LAST_PROJECT_KEY)
  } catch {
    return null
  }
}

interface ProjectStore {
  current: Project | null
  recent: Project[]
  /** Bumped on every reload so <img> re-fetches the poster. */
  version: number
  setCurrent(project: Project | null): void
  open(id: string): Promise<boolean>
  refresh(): Promise<void>
  loadRecent(): Promise<void>
}

const client = () => useEngineStore.getState().client

export const useProjectStore = create<ProjectStore>((set, get) => ({
  current: null,
  recent: [],
  version: 0,
  setCurrent: (project) => {
    remember(project?.id ?? null)
    set((s) => ({ current: project, version: s.version + 1 }))
  },
  open: async (id) => {
    const c = client()
    if (!c) return false
    const currentId = get().current?.id
    const project = await c.getProject(id)
    if (client() !== c || get().current?.id !== currentId) return false
    get().setCurrent(project)
    return true
  },
  refresh: async () => {
    const c = client()
    const id = get().current?.id
    if (!c || !id) return
    try {
      const project = await c.getProject(id)
      if (client() === c && get().current?.id === id) set((s) => ({ current: project, version: s.version + 1 }))
    } catch (err) {
      // Only a deleted project folder closes the project; network hiccups keep it.
      if (client() === c && err instanceof EngineApiError && err.code === 'project_not_found' && get().current?.id === id) {
        get().setCurrent(null)
      }
    }
  },
  loadRecent: async () => {
    const c = client()
    if (!c) return
    try {
      set({ recent: await c.listProjects() })
    } catch (err) {
      set({ recent: [] })
      notifyError(err, 'project.recent')
    }
  },
}))

export const isProjectReady = (p: Project | null | undefined) => p?.status === 'ready'

const SOURCE_TASKS = new Set(['download', 'import'])

/** The project's source pipeline task (download / import) — not analysis or other jobs. */
export function selectProjectTask(tasks: Record<string, TaskInfo>, project: Project | null): TaskInfo | undefined {
  if (!project) return undefined
  const candidates = Object.values(tasks).filter((t) => t.ref === project.id && SOURCE_TASKS.has(t.kind))
  const own = project.task_id ? tasks[project.task_id] : undefined
  if (own && SOURCE_TASKS.has(own.kind)) return own
  return candidates.sort((a, b) => b.created_at - a.created_at)[0]
}
