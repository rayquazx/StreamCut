// A background job that fails (download, analysis, export… possibly of another project) gets a toast.
import { useEffect } from 'react'
import type { TaskInfo } from '@streamcut/shared'
import { notifyError } from '../lib/notify'
import { useEngineStore } from '../store/engine'

/** Tasks that just turned `failed` (seen before in another state: no toasts for old failures on reconnect). */
export function newlyFailed(prev: Record<string, TaskInfo>, next: Record<string, TaskInfo>): TaskInfo[] {
  return Object.values(next).filter((t) => t.status === 'failed' && prev[t.id] !== undefined && prev[t.id].status !== 'failed')
}

export function useTaskFailureToasts(): void {
  useEffect(
    () =>
      useEngineStore.subscribe((state, prev) => {
        if (state.tasks === prev.tasks) return
        for (const task of newlyFailed(prev.tasks, state.tasks)) {
          notifyError({ code: task.error_code ?? 'internal' }, `task:${task.kind}`, {
            detail: `${task.kind} ${task.id}${task.ref ? ` (${task.ref})` : ''}: ${task.error ?? 'failed'}`,
          })
        }
      }),
    [],
  )
}
