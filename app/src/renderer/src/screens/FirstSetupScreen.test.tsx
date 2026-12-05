import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ModelInfo } from '@streamcut/shared'
import type { EngineClient } from '../api/engineClient'
import { useEngineStore } from '../store/engine'
import { setupProgress, useSetupStore } from '../store/setup'
import { makeTask } from '../test/fixtures'
import { FirstSetupScreen } from './FirstSetupScreen'

const MB = 1024 ** 2
const models = (installed: string[]): ModelInfo[] => [
  { id: 'whisper-small', kind: 'whisper', approx_bytes: 480 * MB, installed: installed.includes('whisper-small') },
  { id: 'whisper-medium', kind: 'whisper', approx_bytes: 1500 * MB, installed: false },
  { id: 'yamnet', kind: 'events', approx_bytes: 14 * MB, installed: installed.includes('yamnet') },
  { id: 'sentiment', kind: 'sentiment', approx_bytes: 136 * MB, installed: true },
  { id: 'yunet', kind: 'faces', approx_bytes: 1 * MB, installed: true },
]

describe('first-time setup', () => {
  let download: ReturnType<typeof vi.fn>
  let n = 0

  beforeEach(() => {
    n = 0
    download = vi.fn(async (id: string) => makeTask({ id: `dl-${++n}`, kind: 'model_download', ref: `model:${id}`, status: 'running' }))
    useSetupStore.setState({ phase: 'idle', queue: [], current: 0, taskId: null, error: null, skipped: false })
    useEngineStore.setState({
      tasks: {},
      client: { listModels: async () => models(['sentiment', 'yunet']), downloadModel: download } as unknown as EngineClient,
    })
  })

  const finish = (id: string, patch = {}) => act(() => useEngineStore.getState().applyMessage({ type: 'task', task: makeTask({ id, status: 'done', progress: 1, ...patch }) }))

  it('downloads only what is missing, one by one, then lets the app through', async () => {
    await act(() => useSetupStore.getState().check('small'))
    expect(useSetupStore.getState().queue.map((m) => m.id)).toEqual(['whisper-small', 'yamnet'])
    expect(download).toHaveBeenCalledWith('whisper-small') // starts by itself
    render(<FirstSetupScreen />)
    expect(screen.getByText('Первая настройка')).toBeTruthy()
    // live stats: size, speed, time left
    act(() =>
      useEngineStore.getState().applyMessage({
        type: 'task',
        task: makeTask({ id: 'dl-1', status: 'running', progress: 0.5, transfer: { downloaded_bytes: 240 * MB, total_bytes: 480 * MB, speed_bps: 10 * MB, eta_s: 24 } }),
      }),
    )
    const stats = screen.getByTestId('setup-stats').textContent!
    expect(stats).toContain('240 МБ из 494 МБ')
    expect(stats).toContain('10 МБ/с')
    expect(stats).toMatch(/осталось ~25 с/) // (494-240)/10 for the whole queue
    finish('dl-1')
    await waitFor(() => expect(download).toHaveBeenLastCalledWith('yamnet'))
    finish('dl-2')
    await waitFor(() => expect(useSetupStore.getState().phase).toBe('done'))
  })

  it('without internet shows a clear error and «Повторить» resumes', async () => {
    await act(() => useSetupStore.getState().check('small'))
    render(<FirstSetupScreen />)
    finish('dl-1', { status: 'failed', error_code: 'model_download_failed' })
    const alert = await screen.findByRole('alert')
    expect(alert.textContent).toContain('Не удалось скачать модель Распознавание речи (Whisper small)')
    expect(alert.textContent).toContain('продолжится с того же места')
    fireEvent.click(screen.getByRole('button', { name: /Повторить/ }))
    await waitFor(() => expect(download).toHaveBeenCalledTimes(2))
    expect(download).toHaveBeenLastCalledWith('whisper-small')
    expect(useSetupStore.getState().phase).toBe('downloading')
  })

  it('«Позже» hides the screen; nothing is shown when everything is installed', async () => {
    await act(() => useSetupStore.getState().check('small'))
    act(() => useSetupStore.getState().skip())
    expect(useSetupStore.getState().skipped).toBe(true)
    useSetupStore.setState({ phase: 'idle', skipped: false })
    useEngineStore.setState({ client: { listModels: async () => models(['whisper-small', 'yamnet']), downloadModel: download } as unknown as EngineClient })
    await act(() => useSetupStore.getState().check('small'))
    expect(useSetupStore.getState().phase).toBe('done')
  })

  it('progress counts finished models and the current one', () => {
    const q = models([]).filter((m) => m.id !== 'whisper-medium')
    const p = setupProgress(q, 1, makeTask({ transfer: { downloaded_bytes: 7 * MB, total_bytes: 14 * MB, speed_bps: null, eta_s: null } }))
    expect(p.downloaded).toBe(487 * MB)
    expect(p.total).toBe(631 * MB)
    expect(p.eta).toBeNull()
  })
})
