import { create } from 'zustand'
import type { TaskInfo, WsServerMessage } from '@streamcut/shared'
import type { EngineStatus } from '../../../preload/api'
import { createEngineClient, type EngineClient } from '../api/engineClient'

interface EngineStore {
  status: EngineStatus | null
  /** WebSocket event stream is connected. */
  connected: boolean
  tasks: Record<string, TaskInfo>
  client: EngineClient | null
  setStatus(status: EngineStatus): void
  setConnected(connected: boolean): void
  applyMessage(msg: WsServerMessage): void
}

export const useEngineStore = create<EngineStore>((set) => ({
  status: null,
  connected: false,
  tasks: {},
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
      return { tasks: { ...s.tasks, [msg.task.id]: msg.task } }
    }),
}))

export const isActive = (t: TaskInfo) => t.status === 'queued' || t.status === 'running'

export function selectActiveTasks(s: Pick<EngineStore, 'tasks'>): TaskInfo[] {
  return Object.values(s.tasks)
    .filter(isActive)
    .sort((a, b) => a.created_at - b.created_at)
}
