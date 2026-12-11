import { beforeEach, describe, expect, it } from 'vitest'
import type { TaskInfo } from '@streamcut/shared'
import type { EngineStatus } from '../../../preload/api'
import { selectActiveTasks, useEngineStore } from './engine'

const task = (id: string, status: TaskInfo['status'], progress = 0, created_at = 1): TaskInfo => ({
  id,
  kind: 'demo',
  status,
  progress,
  message: '',
  error: null,
  error_code: null,
  stage: null,
  transfer: null, eta_s: null,
  ref: null,
  created_at,
  paused: false,
  items: null,
  queue_position: null,
  count: null,
})

const baseStatus: EngineStatus = {
  state: 'starting',
  url: null,
  token: null,
  version: null,
  errorCode: null,
  errorDetail: null,
  restarts: 0,
}

describe('engine store', () => {
  beforeEach(() => useEngineStore.setState({ status: null, tasks: {}, client: null, connected: false }))

  it('hello replaces tasks, task updates upsert', () => {
    const { applyMessage } = useEngineStore.getState()
    applyMessage({ type: 'task', task: task('old', 'done') })
    applyMessage({ type: 'hello', version: '0.1.0', tasks: [task('a', 'running')] })
    expect(Object.keys(useEngineStore.getState().tasks)).toEqual(['a'])

    applyMessage({ type: 'task', task: task('a', 'running', 0.5) })
    applyMessage({ type: 'task', task: task('b', 'queued') })
    expect(useEngineStore.getState().tasks.a.progress).toBe(0.5)
    expect(Object.keys(useEngineStore.getState().tasks)).toHaveLength(2)
  })

  it('selectActiveTasks keeps queued/running sorted by creation', () => {
    const tasks = {
      x: task('x', 'running', 0, 3),
      y: task('y', 'done', 1, 1),
      z: task('z', 'queued', 0, 2),
    }
    expect(selectActiveTasks({ tasks }).map((t) => t.id)).toEqual(['z', 'x'])
  })

  it('creates an API client only while the engine is running', () => {
    const { setStatus } = useEngineStore.getState()
    setStatus(baseStatus)
    expect(useEngineStore.getState().client).toBeNull()
    setStatus({ ...baseStatus, state: 'running', url: 'http://127.0.0.1:1', token: 't' })
    expect(useEngineStore.getState().client).not.toBeNull()
    setStatus({ ...baseStatus, state: 'crashed' })
    expect(useEngineStore.getState().client).toBeNull()
  })
})
