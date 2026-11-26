// Loads moments for the current project and reloads them when its analysis finishes.
import { useEffect } from 'react'
import { isActive, useEngineStore } from '../store/engine'
import { useMomentsStore } from '../store/moments'
import { useProjectStore } from '../store/project'

export function useMomentsSync(): void {
  const projectId = useProjectStore((s) => s.current?.id ?? null)
  const client = useEngineStore((s) => s.client)

  useEffect(() => {
    if (!projectId) {
      useMomentsStore.getState().reset()
      return
    }
    if (client) void useMomentsStore.getState().load()
  }, [projectId, client])

  useEffect(
    () =>
      useEngineStore.subscribe((state, prev) => {
        for (const task of Object.values(state.tasks)) {
          const before = prev.tasks[task.id]
          if (task.kind !== 'analysis' || !before || !isActive(before) || isActive(task)) continue
          if (task.ref === useProjectStore.getState().current?.id) void useMomentsStore.getState().load()
        }
      }),
    [],
  )
}
