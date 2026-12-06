import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { LinkInfo } from '@streamcut/shared'
import { EngineApiError, type EngineClient } from '../api/engineClient'
import { makeProbe, makeProject, makeTask } from '../test/fixtures'
import { useEngineStore } from './engine'
import { useProjectStore } from './project'
import { extractLinks } from '../lib/platform'
import { fastModeFor, useSourceStore } from './source'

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
    // a 46-minute VOD and no saved choice: fast mode is on automatically
    expect(createProjectFromUrl).toHaveBeenCalledWith({ url: URL, quality_id: 'q2', auto_analyze: true, fast_mode: true })
    expect(useProjectStore.getState().current?.id).toBe(project.id)
    expect(useEngineStore.getState().tasks.t1.status).toBe('queued')
  })

  it('fast mode: the saved choice wins over the length rule and is remembered', async () => {
    expect(fastModeFor(null, 25 * 60)).toBe(false)
    expect(fastModeFor(null, 31 * 60)).toBe(true)
    expect(fastModeFor(false, 3 * 3600)).toBe(false)
    const createProjectFromUrl = vi.fn(async () => ({ project: makeProject(), task: makeTask({ status: 'queued' }) }))
    useEngineStore.setState({ client: mockClient({ probeLink: async () => makeProbe(), createProjectFromUrl, listProjects: async () => [] }) })
    useSourceStore.getState().setFastMode(false)
    expect(localStorage.getItem('streamcut.fastMode')).toBe('0')
    await useSourceStore.getState().check(URL)
    await useSourceStore.getState().startDownload()
    expect(createProjectFromUrl).toHaveBeenCalledWith(expect.objectContaining({ fast_mode: false }))
    localStorage.removeItem('streamcut.fastMode')
    useSourceStore.setState({ fastMode: null })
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

describe('several links at once', () => {
  beforeEach(() => {
    useSourceStore.getState().clear()
    useProjectStore.setState({ current: null, recent: [] })
    useEngineStore.setState({ tasks: {}, client: null })
    ;(window as unknown as { streamcut: unknown }).streamcut = { log: vi.fn() }
  })

  it('extracts links from lines, spaces and glued text', () => {
    expect(extractLinks('https://youtu.be/a1\nhttps://www.twitch.tv/videos/2  kick.com/x/videos/3')).toEqual([
      'https://youtu.be/a1', 'https://www.twitch.tv/videos/2', 'kick.com/x/videos/3',
    ])
    expect(extractLinks('https://youtu.be/a1https://youtu.be/b2https://youtu.be/a1')).toEqual(['https://youtu.be/a1', 'https://youtu.be/b2'])
    expect(extractLinks('https://vimeo.com/1 hello')).toEqual([])
  })

  it('queues each link as its own analysed project; a failing link does not stop the rest', async () => {
    const probeLink = vi.fn(async (url: string) => {
      if (url.includes('bad')) throw new EngineApiError('vod_private', 'private', 400)
      return makeProbe({ url })
    })
    const createProjectFromUrl = vi.fn(async () => ({ project: makeProject(), task: makeTask({ status: 'queued' }) }))
    useEngineStore.setState({ client: mockClient({ probeLink, createProjectFromUrl, listProjects: vi.fn(async () => []) }) })
    expect(useSourceStore.getState().takeBatch('https://youtu.be/one1111111\nhttps://youtu.be/bad1111111\nhttps://youtu.be/two2222222')).toBe(true)
    await useSourceStore.getState().queueBatch()
    expect(useSourceStore.getState().batch.map((b) => b.state)).toEqual(['added', 'failed', 'added'])
    expect(createProjectFromUrl).toHaveBeenCalledTimes(2)
    expect(createProjectFromUrl).toHaveBeenCalledWith(expect.objectContaining({ auto_analyze: true, quality_id: 'q1' }))
    await useSourceStore.getState().queueBatch() // retry: only the failed one is tried again
    expect(probeLink).toHaveBeenCalledTimes(4)
  })

  it('one link is not a batch', () => {
    expect(useSourceStore.getState().takeBatch('https://youtu.be/one1111111')).toBe(false)
    expect(useSourceStore.getState().batch).toEqual([])
  })
})
