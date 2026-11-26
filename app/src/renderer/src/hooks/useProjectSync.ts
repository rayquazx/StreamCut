// Keeps the current project and the recent list in sync with engine tasks:
// - when the engine connects: load recent projects, reopen the last project
// - when a project's task finishes: reload that project (status, paths, poster)
import { useEffect } from 'react'
import { isActive, useEngineStore } from '../store/engine'
import { EngineApiError } from '../api/engineClient'
import { lastProjectId, useProjectStore } from '../store/project'

export function useProjectSync(): void {
  const client = useEngineStore((s) => s.client)

  useEffect(() => {
    if (!client) return
    const store = useProjectStore.getState()
    void store.loadRecent()
    const id = store.current?.id ?? lastProjectId()
    // Forget the project only if it is really gone; transient errors keep it for the next try.
    if (id) void store.open(id).catch((err) => err instanceof EngineApiError && err.code === 'project_not_found' && store.setCurrent(null))
  }, [client])

  useEffect(
    () =>
      useEngineStore.subscribe((state, prev) => {
        for (const task of Object.values(state.tasks)) {
          const before = prev.tasks[task.id]
          if (!task.ref || !before || !isActive(before) || isActive(task)) continue
          const projects = useProjectStore.getState()
          if (projects.current?.id === task.ref) void projects.refresh()
          void projects.loadRecent()
        }
      }),
    [],
  )
}
