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
    const id = lastProjectId()
    if (store.current) void store.refresh()
    else if (id)
      void store.open(id).catch((err) => {
        // Forget the project only if it is really gone and nothing else was opened meanwhile;
        // transient errors keep it for the next try.
        if (err instanceof EngineApiError && err.code === 'project_not_found' && !useProjectStore.getState().current) {
          store.setCurrent(null)
        }
      })
  }, [client])

  useEffect(
    () =>
      useEngineStore.subscribe((state, prev) => {
        const projects = useProjectStore.getState()
        if (state.connected && !prev.connected) {
          void projects.refresh()
          void projects.loadRecent()
          return
        }
        for (const task of Object.values(state.tasks)) {
          const before = prev.tasks[task.id]
          if (!task.ref || !before || !isActive(before) || isActive(task)) continue
          // fast mode: preview / pieces / full video run under `video:<id>` (they must not block the analysis)
          const ref = task.ref.startsWith('video:') ? task.ref.slice('video:'.length) : task.ref
          if (projects.current?.id === ref) void projects.refresh()
          void projects.loadRecent()
        }
      }),
    [],
  )
}
