import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ProcessUsage, SystemSnapshot } from '@streamcut/shared'
import '../i18n'
import { useEngineStore } from '../store/engine'
import { makeTask } from '../test/fixtures'
import { STALL_WARNING_MS, TaskActivity } from './TaskActivity'

function proc(patch: Partial<ProcessUsage>): ProcessUsage {
  return { pid: 4242, name: 'ffmpeg.exe', label: 'download', cpu_percent: 35.4, rss_bytes: 1e8, task_id: 't1', ...patch }
}

function system(processes: ProcessUsage[]): SystemSnapshot {
  return { cpu_percent: 10, ram_used_bytes: 1, ram_total_bytes: 2, disks: [], gpu: null, processes } as unknown as SystemSnapshot
}

describe('TaskActivity', () => {
  beforeEach(() => useEngineStore.setState({ tasks: {}, system: null }))
  afterEach(() => vi.useRealTimers())

  it('shows the live ffmpeg of this task only', () => {
    useEngineStore.setState({ system: system([proc({}), proc({ pid: 7, task_id: 'other' })]) })
    render(<TaskActivity task={makeTask({ id: 't1', stage: 'audio', progress: 0.5 })} />)
    expect(screen.getByText('ffmpeg · PID 4242 · CPU 35 %')).toBeTruthy()
    expect(screen.queryByText(/PID 7\b/)).toBeNull()
  })

  it('shows the chat message count on the chat stage', () => {
    render(<TaskActivity task={makeTask({ stage: 'chat', progress: 0.98, count: 12400 })} />)
    expect(screen.getByText(/12\s400 сообщений/)).toBeTruthy()
  })

  it('warns when nothing moves and no process is alive, and offers retry and cancel', () => {
    vi.useFakeTimers()
    const onRetry = vi.fn()
    const onCancel = vi.fn()
    const task = makeTask({ stage: 'audio', progress: 0.97 })
    render(<TaskActivity task={task} onRetry={onRetry} onCancel={onCancel} />)
    expect(screen.queryByRole('alert')).toBeNull()
    act(() => vi.advanceTimersByTime(STALL_WARNING_MS + 5000))
    expect(screen.getByRole('alert').textContent).toMatch(/1 мин/)
    fireEvent.click(screen.getByRole('button', { name: /Повторить/ }))
    fireEvent.click(screen.getByRole('button', { name: /Отмена|Отменить/ }))
    expect(onRetry).toHaveBeenCalledTimes(1)
    expect(onCancel).toHaveBeenCalledTimes(1)
  })

  it('no warning while a process of the task is alive, or when paused, or when turned off', () => {
    vi.useFakeTimers()
    useEngineStore.setState({ system: system([proc({})]) })
    const { rerender } = render(<TaskActivity task={makeTask({ progress: 0.5 })} />)
    act(() => vi.advanceTimersByTime(STALL_WARNING_MS * 2))
    expect(screen.queryByRole('alert')).toBeNull()
    act(() => useEngineStore.setState({ system: system([]) }))
    rerender(<TaskActivity task={makeTask({ progress: 0.5, paused: true })} />)
    act(() => vi.advanceTimersByTime(STALL_WARNING_MS * 2))
    expect(screen.queryByRole('alert')).toBeNull()
    rerender(<TaskActivity task={makeTask({ progress: 0.6 })} stallWarning={false} />)
    act(() => vi.advanceTimersByTime(STALL_WARNING_MS * 2))
    expect(screen.queryByRole('alert')).toBeNull()
  })
})
