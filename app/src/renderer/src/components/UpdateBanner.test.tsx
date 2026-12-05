import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen } from '@testing-library/react'
import type { StreamcutBridge, UpdateState } from '../../../preload/api'
import { useEngineStore } from '../store/engine'
import { makeTask } from '../test/fixtures'
import { UpdateBanner } from './UpdateBanner'

function bridge(initial: UpdateState) {
  let listener: ((s: UpdateState) => void) | null = null
  const updates = {
    get: vi.fn(async () => initial),
    install: vi.fn(async () => undefined),
    dismiss: vi.fn(async () => undefined),
    onState: (cb: (s: UpdateState) => void) => ((listener = cb), () => (listener = null)),
  }
  window.streamcut = { updates } as unknown as StreamcutBridge
  return { updates, emit: (s: UpdateState) => act(() => listener?.(s)) }
}

afterEach(() => {
  delete window.streamcut
  useEngineStore.setState({ tasks: {} })
})

describe('UpdateBanner', () => {
  it('offers the new version; the user decides', async () => {
    const { updates, emit } = bridge({ state: 'available', version: '2.0.0' })
    render(<UpdateBanner />)
    expect((await screen.findByTestId('update-banner')).textContent).toContain('Доступна новая версия 2.0.0')
    fireEvent.click(screen.getByRole('button', { name: /Обновить и перезапустить/ }))
    expect(updates.install).toHaveBeenCalled()
    emit({ state: 'downloading', version: '2.0.0', percent: 40, bytesPerSecond: 5 * 1024 ** 2, transferred: 200 * 1024 ** 2, total: 500 * 1024 ** 2 })
    expect(screen.getByTestId('update-banner').textContent).toMatch(/Скачиваем версию 2\.0\.0… 40 %[\s\S]*200 МБ \/ 500 МБ · 5 МБ\/с/)
  })

  it('asks before interrupting a running export', async () => {
    const { updates } = bridge({ state: 'available', version: '2.0.0' })
    useEngineStore.setState({ tasks: { e: makeTask({ id: 'e', kind: 'export', status: 'running' }) } })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    render(<UpdateBanner />)
    fireEvent.click(await screen.findByRole('button', { name: /Обновить и перезапустить/ }))
    expect(confirm).toHaveBeenCalled()
    expect(updates.install).not.toHaveBeenCalled()
  })

  it('shows nothing without an update (and without the bridge)', () => {
    render(<UpdateBanner />)
    expect(screen.queryByTestId('update-banner')).toBeNull()
  })
})
