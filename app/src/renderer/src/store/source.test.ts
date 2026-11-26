import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { LinkInfo } from '@streamcut/shared'
import { EngineApiError, type EngineClient } from '../api/engineClient'
import { makeProbe, makeProject, makeTask } from '../test/fixtures'
import { useEngineStore } from './engine'
import { useProjectStore } from './project'
import { useSourceStore } from './source'

const mockClient = (overrides: Partial<EngineClient>) => overrides as EngineClient
const URL = 'https://youtu.be/dQw4w9WgXcQ'

describe('source store', () => {
  beforeEach(() => {
    useSourceStore.getState().clear()
    useProjectStore.setState({ current: null, recent: [] })
    useEngineStore.setState({ tasks: {}, client: null })
  })

  it('probes a link and preselects the best quality', async () => {
    const probeLink = vi.fn(async () => makeProbe())
    useEngineStore.setState({ client: mockClient({ probeLink }) })
    await useSourceStore.getState().check(URL)
    const s = useSourceStore.getState()
    expect(probeLink).toHaveBeenCalledWith(URL)
    expect(s.probe?.title).toBe('Стрим')
    expect(s.qualityId).toBe('q1')
    expect(s.probing).toBe(false)
  })

  it('rejects unknown hosts without calling the engine', async () => {
    const probeLink = vi.fn()
    useEngineStore.setState({ client: mockClient({ probeLink }) })
    await useSourceStore.getState().check('https://vimeo.com/1')
    expect(probeLink).not.toHaveBeenCalled()
    expect(useSourceStore.getState().probeError?.code).toBe('unsupported_platform')
  })

  it('keeps engine error codes', async () => {
    const probeLink = vi.fn(async () => {
      throw new EngineApiError('vod_subscribers_only', 'subs', 400)
    })
    useEngineStore.setState({ client: mockClient({ probeLink }) })
    await useSourceStore.getState().check('https://www.twitch.tv/videos/1')
    expect(useSourceStore.getState().probeError).toEqual({ code: 'vod_subscribers_only', params: {} })
  })

  it('ignores a stale probe after the link changed', async () => {
    let resolve!: (v: LinkInfo) => void
    const probeLink = vi.fn(() => new Promise<LinkInfo>((r) => (resolve = r)))
    useEngineStore.setState({ client: mockClient({ probeLink }) })
    const pending = useSourceStore.getState().check(URL)
    useSourceStore.getState().setUrl('https://youtu.be/other111111')
    resolve(makeProbe())
    await pending
    expect(useSourceStore.getState().probe).toBeNull()
  })

  it('starts a download: project becomes current, task is tracked', async () => {
    const project = makeProject({ status: 'downloading', task_id: 't1' })
    const task = makeTask({ status: 'queued', ref: project.id })
    const createProjectFromUrl = vi.fn(async () => ({ project, task }))
    useEngineStore.setState({
      client: mockClient({ probeLink: async () => makeProbe(), createProjectFromUrl, listProjects: async () => [project] }),
    })
    await useSourceStore.getState().check(URL)
    useSourceStore.getState().selectQuality('q2')
    const { startDownload } = useSourceStore.getState()
    await Promise.all([startDownload(), startDownload()])
    expect(createProjectFromUrl).toHaveBeenCalledTimes(1)
    expect(createProjectFromUrl).toHaveBeenCalledWith({ url: URL, quality_id: 'q2' })
    expect(useProjectStore.getState().current?.id).toBe(project.id)
    expect(useEngineStore.getState().tasks.t1.status).toBe('queued')
  })

  it('does not overwrite a newer WebSocket update with the REST copy', () => {
    useEngineStore.setState({ tasks: { t1: makeTask({ progress: 0.3 }) } })
    useEngineStore.getState().addTask(makeTask({ status: 'queued', progress: 0 }))
    expect(useEngineStore.getState().tasks.t1.progress).toBe(0.3)
  })

  it('surfaces disk_full with sizes and creates no project', async () => {
    const createProjectFromUrl = vi.fn(async () => {
      throw new EngineApiError('disk_full', 'no space', 507, { need_bytes: 2e9, free_bytes: 1e9 })
    })
    useEngineStore.setState({ client: mockClient({ probeLink: async () => makeProbe(), createProjectFromUrl }) })
    await useSourceStore.getState().check(URL)
    await useSourceStore.getState().startDownload()
    expect(useSourceStore.getState().startError).toEqual({ code: 'disk_full', params: { need_bytes: 2e9, free_bytes: 1e9 } })
    expect(useProjectStore.getState().current).toBeNull()
  })
})
