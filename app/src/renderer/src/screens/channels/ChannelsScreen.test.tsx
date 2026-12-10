import { act } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { WatchedChannel, WatchView } from '@streamcut/shared'
import type { EngineClient } from '../../api/engineClient'
import { renderHook } from '@testing-library/react'
import { useWatchNotifications } from '../../hooks/useWatchNotifications'
import { useChannelsStore } from '../../store/channels'
import { useEngineStore } from '../../store/engine'
import { useNotifications } from '../../store/notifications'
import { useProjectStore } from '../../store/project'
import { makeTask } from '../../test/fixtures'
import { ChannelsScreen } from './ChannelsScreen'

const channel = (over: Partial<WatchedChannel> = {}): WatchedChannel => ({
  id: 'twitch-streamer', url: 'https://twitch.tv/streamer', platform: 'twitch', channel: 'streamer', enabled: true,
  added_at: 1, seeded: true, last_checked: 1_800_000_000, last_error: null, last_queued: 1, total_queued: 3,
  min_duration_min: 10, auto_analyze: true, fast_mode: null, template_id: null, seen: [], ...over,
})

const view = (channels: WatchedChannel[]): WatchView => ({ channels, interval_min: 60, running: true, next_check_at: 1_800_003_600 })

describe('ChannelsScreen', () => {
  beforeEach(() => {
    useChannelsStore.setState({ view: null, loading: false, adding: false, addError: null, checking: [] })
    useEngineStore.setState({ tasks: {}, client: null, lastWatch: null })
    useProjectStore.setState({ current: null, recent: [] })
    useNotifications.setState({ toasts: [], details: null })
    ;(window as unknown as { streamcut: unknown }).streamcut = { log: vi.fn(), notify: vi.fn(async () => undefined) }
  })

  it('lists watched channels and adds one, queueing the latest VODs it was asked for', async () => {
    let channels = [channel()]
    const addWatchedChannel = vi.fn(async () => {
      channels = [...channels, channel({ id: 'kick-other', channel: 'other', platform: 'kick', total_queued: 0 })]
      return { channel_id: 'kick-other', items: [{ url: 'u', status: 'queued' as const, task: makeTask({ id: 't1', status: 'queued' }) }] }
    })
    const client = {
      listWatchedChannels: vi.fn(async () => view(channels)),
      addWatchedChannel,
      listProjects: vi.fn(async () => []),
    } as unknown as EngineClient
    useEngineStore.setState({ client })
    render(<ChannelsScreen />)
    expect(await screen.findByText('streamer')).toBeTruthy()
    expect(screen.getByTestId('watch-schedule').textContent).toContain('60 мин')

    fireEvent.change(screen.getByLabelText('Добавить канал'), { target: { value: 'kick.com/other' } })
    fireEvent.change(screen.getByLabelText(/Сразу взять/), { target: { value: '3' } })
    fireEvent.click(screen.getByRole('button', { name: 'Следить' }))
    await screen.findByText('other')
    expect(addWatchedChannel).toHaveBeenCalledWith({ url: 'kick.com/other', import_latest: 3 })
    expect(useEngineStore.getState().tasks.t1).toBeTruthy()
  })

  it('checks a channel, toggles it and shows the last error', async () => {
    const checkChannel = vi.fn(async () => ({ channel_id: 'twitch-streamer', items: [] }))
    const patchWatchedChannel = vi.fn(async (_id: string, p: Partial<WatchedChannel>) => channel({ ...p, last_error: 'no_internet' }))
    const client = {
      listWatchedChannels: vi.fn(async () => view([channel()])),
      checkChannel,
      patchWatchedChannel,
    } as unknown as EngineClient
    useEngineStore.setState({ client })
    render(<ChannelsScreen />)
    const row = await screen.findByTestId('channel-twitch-streamer')
    fireEvent.click(within(row).getByRole('button', { name: /Проверить/ }))
    await waitFor(() => expect(checkChannel).toHaveBeenCalledWith('twitch-streamer'))
    fireEvent.click(within(row).getByLabelText('Следить'))
    await waitFor(() => expect(patchWatchedChannel).toHaveBeenCalledWith('twitch-streamer', { enabled: false }))
    expect(await within(row).findByText(/Последняя проверка не удалась/)).toBeTruthy()
  })

  it('a watch event becomes a toast and a system notification', () => {
    renderHook(() => useWatchNotifications())
    act(() => {
      useEngineStore.getState().applyMessage({
        type: 'watch', channel_id: 'twitch-streamer', channel: 'streamer', platform: 'twitch',
        queued: [{ url: 'u', status: 'queued', project_id: 'p9', error_code: null, error_message: null, task: makeTask({ id: 't9', status: 'queued' }) }],
      })
    })
    expect(useNotifications.getState().toasts[0].text).toBe('streamer: 1 новая запись добавлена в очередь')
    expect(window.streamcut?.notify).toHaveBeenCalledWith('StreamCut', 'streamer: 1 новая запись добавлена в очередь')
    expect(useEngineStore.getState().tasks.t9).toBeTruthy()
  })
})
