import { describe, expect, it } from 'vitest'
import { makeProbe, makeProject, makeTask } from '../test/fixtures'
import { sourceStepStatus } from './sourceStatus'

describe('sourceStepStatus', () => {
  it('nothing yet', () => expect(sourceStepStatus(null, undefined, null)).toBeNull())

  it('link checked', () => expect(sourceStepStatus(null, undefined, makeProbe())).toEqual({ state: 'checked' }))

  it('downloading with percent', () =>
    expect(sourceStepStatus(makeProject({ status: 'downloading' }), makeTask({ progress: 0.45, stage: 'download' }), null)).toEqual({
      state: 'downloading',
      percent: 45,
    }))

  it('processing after download', () =>
    expect(sourceStepStatus(makeProject({ status: 'processing' }), makeTask({ progress: 0.95, stage: 'audio' }), null)).toEqual({
      state: 'processing',
      percent: 95,
    }))

  it('ready', () =>
    expect(sourceStepStatus(makeProject({ status: 'ready' }), makeTask({ status: 'done' }), null)).toEqual({ state: 'ready' }))

  it('active status without a live task means interrupted', () =>
    expect(sourceStepStatus(makeProject({ status: 'downloading' }), undefined, null)).toEqual({ state: 'interrupted' }))
})

describe('selectProjectTask', () => {
  it('ignores analysis tasks of the same project', async () => {
    const { selectProjectTask } = await import('../store/project')
    const project = makeProject({ status: 'ready' })
    const tasks = { a: makeTask({ id: 'a', kind: 'analysis', ref: project.id }) }
    expect(selectProjectTask(tasks, project)).toBeUndefined()
    expect(sourceStepStatus(project, selectProjectTask(tasks, project), null)).toEqual({ state: 'ready' })
  })
})
