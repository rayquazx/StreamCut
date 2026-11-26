import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, waitFor } from '@testing-library/react'
import type { EngineClient } from '../api/engineClient'
import { EngineApiError } from '../api/engineClient'
import { useEngineStore } from '../store/engine'
import { useProjectStore } from '../store/project'
import { makeProject } from '../test/fixtures'
import { useProjectSync } from './useProjectSync'

function Probe() {
  useProjectSync()
  return null
}

describe('useProjectSync', () => {
  beforeEach(() => {
    localStorage.clear()
    useProjectStore.setState({ current: null, recent: [] })
    useEngineStore.setState({ client: null, tasks: {} })
  })

  it('reopens the last project once the engine is available', async () => {
    localStorage.setItem('streamcut.lastProjectId', 'Мой стрим')
    const getProject = vi.fn(async () => makeProject({ status: 'ready' }))
    render(<Probe />)
    useEngineStore.setState({ client: { getProject, listProjects: async () => [] } as unknown as EngineClient })
    await waitFor(() => expect(useProjectStore.getState().current?.id).toBe('Мой стрим'))
    expect(getProject).toHaveBeenCalledWith('Мой стрим')
  })

  it('keeps the remembered project on a transient engine error', async () => {
    localStorage.setItem('streamcut.lastProjectId', 'Мой стрим')
    const getProject = vi.fn(async () => {
      throw new EngineApiError('network', 'down', 0)
    })
    render(<Probe />)
    useEngineStore.setState({ client: { getProject, listProjects: async () => [] } as unknown as EngineClient })
    await waitFor(() => expect(getProject).toHaveBeenCalled())
    expect(localStorage.getItem('streamcut.lastProjectId')).toBe('Мой стрим')
  })

  it('forgets a project that no longer exists', async () => {
    localStorage.setItem('streamcut.lastProjectId', 'gone')
    const getProject = vi.fn(async () => {
      throw new EngineApiError('project_not_found', 'gone', 404)
    })
    render(<Probe />)
    useEngineStore.setState({ client: { getProject, listProjects: async () => [] } as unknown as EngineClient })
    await waitFor(() => expect(localStorage.getItem('streamcut.lastProjectId')).toBeNull())
  })
})
