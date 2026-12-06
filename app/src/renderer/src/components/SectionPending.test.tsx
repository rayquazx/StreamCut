import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { EngineClient } from '../api/engineClient'
import '../i18n'
import { FastModeInfo } from '../screens/source/FastModeInfo'
import { useEngineStore } from '../store/engine'
import { makeProject, makeTask } from '../test/fixtures'
import { SectionPending, latestVideoTask } from './SectionPending'

describe('fast mode UI', () => {
  beforeEach(() => useEngineStore.setState({ tasks: {}, client: null }))

  it('picks the newest video task of a kind for the project', () => {
    const tasks = {
      a: makeTask({ id: 'a', kind: 'sections', ref: 'video:p1', created_at: 1 }),
      b: makeTask({ id: 'b', kind: 'sections', ref: 'video:p1', created_at: 2 }),
      c: makeTask({ id: 'c', kind: 'sections', ref: 'p1', created_at: 3 }), // the project's own ref: not a video task
    }
    expect(latestVideoTask(tasks, 'p1', 'sections')?.id).toBe('b')
    expect(latestVideoTask(tasks, 'p1', 'preview_video')).toBeNull()
  })

  it('shows the piece progress and reloads once it is downloaded', () => {
    const onReady = vi.fn()
    useEngineStore.setState({ tasks: { s1: makeTask({ id: 's1', kind: 'sections', ref: 'video:p1', status: 'running', progress: 0.42 }) } })
    render(<SectionPending projectId="p1" onReady={onReady} />)
    expect(screen.getByText(/42 %/)).toBeTruthy()
    expect(onReady).not.toHaveBeenCalled()
    act(() => useEngineStore.setState({ tasks: { s1: makeTask({ id: 's1', kind: 'sections', ref: 'video:p1', status: 'done', progress: 1 }) } }))
    expect(onReady).toHaveBeenCalledTimes(1)
  })

  it('a failed piece shows the reason and a retry', () => {
    const onReady = vi.fn()
    useEngineStore.setState({
      tasks: { s1: makeTask({ id: 's1', kind: 'sections', ref: 'video:p1', status: 'failed', error_code: 'no_internet' }) },
    })
    render(<SectionPending projectId="p1" onReady={onReady} />)
    fireEvent.click(screen.getByRole('button'))
    expect(onReady).toHaveBeenCalledTimes(1)
  })

  it('source card: downloaded pieces and the way to the full video', async () => {
    const downloadFullVideo = vi.fn(async () => makeTask({ id: 'f1', kind: 'full_video', ref: 'video:p1', status: 'queued' }))
    useEngineStore.setState({ client: { downloadFullVideo } as unknown as EngineClient })
    const base = makeProject()
    const project = {
      ...base, id: 'p1',
      source: { ...base.source, fast_mode: true },
      sections: [{ file: 'sections/a.mp4', start: 10, end: 70, size_bytes: 3 * 2 ** 20 }],
    }
    render(<FastModeInfo project={project} />)
    expect(screen.getByTestId('fast-mode-info').textContent).toMatch(/1 фрагмент/)
    await act(async () => fireEvent.click(screen.getByRole('button')))
    expect(downloadFullVideo).toHaveBeenCalledWith('p1')
    expect(useEngineStore.getState().tasks.f1.kind).toBe('full_video')
  })

  it('source card: says so when the platform forced the full download', () => {
    const base = makeProject()
    render(<FastModeInfo project={{ ...base, source: { ...base.source, fast_mode: false, fast_fallback: true } }} />)
    expect(screen.getByTestId('fast-fallback')).toBeTruthy()
  })
})
