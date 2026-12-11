import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { useEngineStore } from '../../store/engine'
import { useNavigation } from '../../store/navigation'
import { useProjectStore } from '../../store/project'
import { useSourceStore } from '../../store/source'
import { makeProject, makeTask } from '../../test/fixtures'
import type { EngineClient } from '../../api/engineClient'
import { QueuePanel } from './QueuePanel'
import { Sidebar } from './Sidebar'

describe('Sidebar', () => {
  beforeEach(() => {
    useNavigation.setState({ screen: 'source' })
    useEngineStore.setState({ status: null, tasks: {}, client: null, connected: false })
    useProjectStore.setState({ current: null, recent: [] })
    useSourceStore.setState({ probe: null })
  })

  it('shows the 4 steps in order; later steps are locked until the source is ready', () => {
    render(<Sidebar />)
    const steps = within(screen.getByRole('navigation')).getAllByRole('button')
    expect(steps.map((b) => b.textContent)).toEqual(['1Источник', '2Моменты', '3Композиция', '4Экспорт'])
    expect(steps[0]).toHaveProperty('ariaCurrent', 'step')
    expect(steps.map((b) => (b as HTMLButtonElement).disabled)).toEqual([false, true, true, true])

    fireEvent.click(steps[2])
    expect(useNavigation.getState().screen).toBe('source')
  })

  it('unlocks steps and marks the source done when the project is ready', () => {
    useProjectStore.setState({ current: makeProject({ status: 'ready' }) })
    render(<Sidebar />)
    const steps = within(screen.getByRole('navigation')).getAllByRole('button')
    expect(screen.getByTestId('source-step-status').textContent).toBe('готово')
    expect(screen.getAllByText('Мой стрим').length).toBeGreaterThan(0)
    fireEvent.click(steps[1])
    expect(useNavigation.getState().screen).toBe('moments')
  })

  it('shows download percent under the source step', () => {
    const project = makeProject({ status: 'downloading', task_id: 't1' })
    useProjectStore.setState({ current: project })
    useEngineStore.setState({ tasks: { t1: makeTask({ progress: 0.45, stage: 'download', ref: project.id }) } })
    render(<Sidebar />)
    expect(screen.getByTestId('source-step-status').textContent).toBe('скачивается 45 %')
  })

  it('marks composition step active while in the editor', () => {
    useProjectStore.setState({ current: makeProject({ status: 'ready' }) })
    useNavigation.setState({ screen: 'editor' })
    render(<Sidebar />)
    expect(screen.getByRole('button', { name: /Композиция/ }).getAttribute('aria-current')).toBe('step')
  })

  it('shows a friendly error when the engine crashed', () => {
    useEngineStore.setState({
      status: {
        state: 'crashed',
        url: null,
        token: null,
        version: null,
        errorCode: 'python_missing',
        errorDetail: null,
        restarts: 3,
      },
    })
    render(<Sidebar />)
    const panel = screen.getByTestId('engine-status')
    expect(panel.textContent).toContain('Ошибка')
    expect(panel.textContent).toContain('npm run setup')
  })

  it('shows batch progress for active tasks', () => {
    useEngineStore.setState({
      tasks: {
        a: { id: 'a', kind: 'demo', status: 'running', progress: 0.5, message: '', error: null, error_code: null, stage: null, transfer: null, eta_s: null, ref: null, created_at: 1, paused: false, items: null, queue_position: null, count: null },
      },
    })
    render(<Sidebar />)
    expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBe('50')
  })
})

describe('queue panel', () => {
  it('lists jobs: running first, then waiting by place, with move up and cancel', () => {
    const promoteTask = vi.fn(async () => makeTask())
    const cancelTask = vi.fn(async () => makeTask())
    useEngineStore.setState({
      client: { promoteTask, cancelTask } as unknown as EngineClient,
      tasks: {
        q2: makeTask({ id: 'q2', kind: 'analysis', status: 'queued', queue_position: 2, ref: 'C' }),
        r: makeTask({ id: 'r', kind: 'analysis', status: 'running', progress: 0.4, eta_s: 120, ref: 'A' }),
        q1: makeTask({ id: 'q1', kind: 'analysis', status: 'queued', queue_position: 1, ref: 'B' }),
        p: makeTask({ id: 'p', kind: 'proxy', status: 'running', ref: 'A' }),
      },
    })
    render(<QueuePanel />)
    const rows = screen.getAllByTestId('queue-row')
    expect(rows.map((r) => r.textContent)).toEqual([
      expect.stringContaining('Анализ · A40% · осталось ~2 мин'),
      expect.stringContaining('В очереди · №1'),
      expect.stringContaining('В очереди · №2'),
    ]) // the proxy is counted but not listed
    expect(within(rows[1]).queryByRole('button', { name: 'Поднять в очереди' })).toBeNull() // already first
    fireEvent.click(within(rows[2]).getByRole('button', { name: 'Поднять в очереди' }))
    expect(promoteTask).toHaveBeenCalledWith('q2')
    fireEvent.click(within(rows[0]).getByRole('button', { name: 'Отменить задачу' }))
    expect(cancelTask).toHaveBeenCalledWith('r')
  })
})
