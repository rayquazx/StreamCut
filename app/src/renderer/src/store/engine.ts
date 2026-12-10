import { create } from 'zustand'
import type { SystemSnapshot, TaskInfo, WsServerMessage, WsWatch } from '@streamcut/shared'
import type { EngineStatus } from '../../../preload/api'
import { createEngineClient, type EngineClient } from '../api/engineClient'

interface EngineStore {
  status: EngineStatus | null
  /** WebSocket event stream is connected. */
  connected: boolean
  tasks: Record<string, TaskInfo>
  /** Live CPU/RAM/GPU/disk snapshot (WebSocket, every ~2 s). */
  system: SystemSnapshot | null
  /** The channel watcher's latest "new VODs queued" event (seq grows with each one). */
  lastWatch: (WsWatch & { seq: number }) | null
  client: EngineClient | null
  setStatus(status: EngineStatus): void
  setConnected(connected: boolean): void
  applyMessage(msg: WsServerMessage): void
  /** Insert a task returned by REST unless the WebSocket already delivered a newer copy. */
  addTask(task: TaskInfo): void
}

export const useEngineStore = create<EngineStore>((set) => ({
  status: null,
  connected: false,
  tasks: {},
  system: null,
  lastWatch: null,
  client: null,
  setStatus: (status) =>
    set({
      status,
      client: status.state === 'running' && status.url && status.token ? createEngineClient(status.url, status.token) : null,
    }),
  setConnected: (connected) => set({ connected }),
  applyMessage: (msg) =>
    set((s) => {
      if (msg.type === 'hello') {
        return { tasks: Object.fromEntries(msg.tasks.map((t) => [t.id, t])) }
      }
      if (msg.type === 'system') return { system: msg.system }
      if (msg.type === 'watch') return { lastWatch: { ...msg, seq: (s.lastWatch?.seq ?? 0) + 1 } }
      return { tasks: { ...s.tasks, [msg.task.id]: msg.task } }
    }),
  addTask: (task) => set((s) => (s.tasks[task.id] ? s : { tasks: { ...s.tasks, [task.id]: task } })),
}))

export const isActive = (t: TaskInfo) => t.status === 'queued' || t.status === 'running'

export function selectActiveTasks(s: Pick<EngineStore, 'tasks'>): TaskInfo[] {
  return Object.values(s.tasks)
    .filter(isActive)
    .sort((a, b) => a.created_at - b.created_at)
}
