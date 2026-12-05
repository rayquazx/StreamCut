import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { createElement } from 'react'
import type { TaskInfo } from '@streamcut/shared'
import { EngineApiError } from '../api/engineClient'
import { Notifications } from '../components/Notifications'
import { newlyFailed } from '../hooks/useTaskFailureToasts'
import { useNotifications } from '../store/notifications'
import { makeTask } from '../test/fixtures'
import { errorDetail, notifyError, resetNotifyOnce } from './notify'

const log = vi.fn()

beforeEach(() => {
  log.mockReset()
  resetNotifyOnce()
  useNotifications.setState({ toasts: [], details: null })
  ;(window as unknown as { streamcut: unknown }).streamcut = { log, openLogs: vi.fn() }
})

afterEach(() => {
  delete (window as unknown as { streamcut?: unknown }).streamcut
})

describe('notifyError', () => {
  it('maps the engine code to plain language, logs the details and shows a toast', () => {
    const err = new EngineApiError('disk_full', 'no space', 507, { need_bytes: 5 * 1024 ** 3 })
    const text = notifyError(err, 'export.start')
    expect(text).toMatch(/мест/i) // errors.disk_full in Russian
    expect(log).toHaveBeenCalledWith(expect.objectContaining({ level: 'error', scope: 'export.start' }))
    expect(log.mock.calls[0][0].detail).toContain('disk_full (HTTP 507): no space')
    const [toast] = useNotifications.getState().toasts
    expect(toast).toMatchObject({ kind: 'error', code: 'disk_full', context: 'export.start', text })
  })

  it('unknown errors still say something and keep the stack for the log', () => {
    notifyError(new TypeError('boom'), 'x')
    expect(useNotifications.getState().toasts[0].code).toBe('unknown')
    expect(log.mock.calls[0][0].detail).toContain('TypeError: boom')
  })

  it('silent logs without a toast; once shows a single toast per session', () => {
    notifyError(new Error('a'), 'bg', { silent: true })
    expect(useNotifications.getState().toasts).toHaveLength(0)
    expect(log).toHaveBeenCalledTimes(1)
    for (let i = 0; i < 3; i++) notifyError(new Error(`b${i}`), `render${i}`, { once: 'render' })
    expect(useNotifications.getState().toasts).toHaveLength(1)
    expect(log).toHaveBeenCalledTimes(4) // every failure is still logged
  })

  it('the same message from the same place is not stacked', () => {
    notifyError({ code: 'network' }, 'project.recent')
    notifyError({ code: 'network' }, 'project.recent')
    expect(useNotifications.getState().toasts).toHaveLength(1)
  })

  it('details are readable for every kind of value', () => {
    expect(errorDetail({ code: 'x', params: { a: 1 } })).toBe('x {"a":1}')
    const circular: Record<string, unknown> = {}
    circular.self = circular
    expect(errorDetail(circular)).toBe('[object Object]')
  })
})

describe('Notifications UI', () => {
  it('opens the details dialog with the code and a logs button', () => {
    render(createElement(Notifications))
    act(() => {
      notifyError(new EngineApiError('ffmpeg_missing', 'ffmpeg not found', 500), 'source.import')
    })
    fireEvent.click(screen.getByRole('button', { name: 'Подробнее' }))
    const dialog = screen.getByTestId('error-dialog')
    expect(dialog.textContent).toContain('code: ffmpeg_missing')
    expect(dialog.textContent).toContain('where: source.import')
    fireEvent.click(screen.getByRole('button', { name: 'Открыть папку логов' }))
    expect((window as unknown as { streamcut: { openLogs: () => void } }).streamcut.openLogs).toHaveBeenCalled()
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByTestId('error-dialog')).toBeNull()
  })

  it('closes a toast', () => {
    render(createElement(Notifications))
    act(() => {
      notifyError({ code: 'network' }, 'a')
    })
    fireEvent.click(screen.getAllByRole('button', { name: 'Закрыть' })[0])
    expect(screen.queryByTestId('toast')).toBeNull()
  })
})

describe('task failure toasts', () => {
  const t = (id: string, status: TaskInfo['status']) => makeTask({ id, status })

  it('reports only tasks that just failed', () => {
    const prev = { a: t('a', 'running'), b: t('b', 'failed') }
    const next = { a: t('a', 'failed'), b: t('b', 'failed'), c: t('c', 'failed') }
    expect(newlyFailed(prev, next).map((x) => x.id)).toEqual(['a']) // b failed before, c is an old one from the snapshot
  })
})
