import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { Compilation, LibraryClip, LibraryPage, TaskInfo } from '@streamcut/shared'
import type { EngineClient } from '../../api/engineClient'
import { chapterTime, chaptersText, DEFAULT_OPTIONS, useCompilationsStore } from '../../store/compilations'
import { useEngineStore } from '../../store/engine'
import { DEFAULT_FILTERS, useLibraryStore } from '../../store/library'
import { LibraryScreen } from './LibraryScreen'

const clip = (over: Partial<LibraryClip> = {}): LibraryClip => ({
  project_id: 'p1', moment_id: 'm1', title: 'Упал с крыши', category: 'funny', score: 72, start: 10, end: 40,
  selected: true, exported_file: null, streamer: 'streamer', platform: 'twitch', project_name: 'VOD', game: null,
  published_at: 1_800_000_000, created_at: 1_800_000_000, language: 'ru', snippet: null, ...over,
})

const page = (items: LibraryClip[]): LibraryPage => ({ items, total: items.length, streamers: [], categories: [] })

const record = (over: Partial<Compilation> = {}): Compilation => ({
  id: 'c1', title: 'Лучшее', created_at: 1, status: 'running', task_id: 't1',
  settings: { title: 'Лучшее', clips: [], ...DEFAULT_OPTIONS },
  clips: [
    { project_id: 'p1', moment_id: 'm1', title: 'Первый', category: 'funny', duration: 30, at: 2, status: 'done', progress: 1 },
    { project_id: 'p1', moment_id: 'm2', title: 'Второй', category: 'funny', duration: 30, at: 32, status: 'queued', progress: 0 },
  ],
  file: null, chapters_file: null, caption_file: null, duration: null, size_bytes: null, reencoded: null, seconds: null,
  error: null, error_code: null, ...over,
})

const task = (over: Partial<TaskInfo> = {}): TaskInfo =>
  ({ id: 't1', kind: 'compilation', status: 'running', progress: 0.4, created_at: 1, stage: 'Второй', ...over }) as TaskInfo

describe('compilation helpers', () => {
  it('writes the same chapters as the engine: the first at 0:00', () => {
    expect(chapterTime(0)).toBe('0:00')
    expect(chapterTime(62.4)).toBe('1:02')
    expect(chapterTime(3725)).toBe('1:02:05')
    expect(chaptersText(record().clips)).toBe('0:00 Первый\n0:32 Второй')
  })
})

describe('CompilationPanel', () => {
  beforeEach(() => {
    useLibraryStore.setState({ filters: DEFAULT_FILTERS, items: [], total: 0, streamers: [], categories: [], loading: false, error: null, loaded: false })
    useCompilationsStore.setState({ basket: [], title: '', options: { ...DEFAULT_OPTIONS }, items: [], loaded: false, busy: false })
    useEngineStore.setState({ tasks: {}, client: null })
    ;(window as unknown as { streamcut: unknown }).streamcut = {
      log: vi.fn(), showInFolder: vi.fn(async () => undefined), writeClipboardText: vi.fn(async () => true),
    }
  })

  it('picks clips from the library cards, reorders them and builds the video', async () => {
    const startCompilation = vi.fn(async () => record({ status: 'queued' }))
    const client = {
      searchLibrary: vi.fn(async () => page([clip(), clip({ moment_id: 'm2', title: 'Рейдж', category: 'rage', end: 25 })])),
      momentThumbUrl: () => 'thumb',
      listCompilations: vi.fn(async () => []),
      startCompilation,
    } as unknown as EngineClient
    useEngineStore.setState({ client })
    render(<LibraryScreen />)
    const cards = await screen.findAllByTestId('library-clip')
    fireEvent.click(within(cards[0]).getByRole('button', { name: 'В компиляцию' }))
    fireEvent.click(within(cards[1]).getByRole('button', { name: 'В компиляцию' }))
    expect(within(cards[0]).getByRole('button', { name: 'В компиляции' }).getAttribute('aria-pressed')).toBe('true')
    expect(screen.getAllByTestId('compilation-item').map((x) => x.textContent)).toEqual([
      expect.stringContaining('Упал с крыши'), expect.stringContaining('Рейдж'),
    ])
    expect(screen.getByText('2 клипа · 0:45')).toBeTruthy()

    fireEvent.click(screen.getAllByRole('button', { name: 'Выше' })[1])
    fireEvent.change(screen.getByLabelText('Название'), { target: { value: 'Неделя' } })
    fireEvent.change(screen.getByLabelText('Переход'), { target: { value: 'fade' } })
    fireEvent.click(screen.getByRole('button', { name: 'Собрать видео' }))
    await waitFor(() => expect(startCompilation).toHaveBeenCalledWith({
      title: 'Неделя',
      clips: [{ project_id: 'p1', moment_id: 'm2' }, { project_id: 'p1', moment_id: 'm1' }],
      ...DEFAULT_OPTIONS, transition: 'fade',
    }))
    // the picked list is emptied, the compilation is listed
    expect(await screen.findByTestId('compilation-row')).toBeTruthy()
    expect(screen.queryAllByTestId('compilation-item')).toHaveLength(0)
  })

  it('«Build the best» uses the library filters', async () => {
    const pickCompilation = vi.fn(async () => ({ clips: [clip({ moment_id: 'best' })], total_s: 30 }))
    useEngineStore.setState({
      client: { searchLibrary: vi.fn(async () => page([])), listCompilations: vi.fn(async () => []), pickCompilation } as unknown as EngineClient,
    })
    useLibraryStore.setState({ filters: { ...DEFAULT_FILTERS, category: 'rage', streamer: 'streamer', period: 'week' } })
    render(<LibraryScreen />)
    fireEvent.click(await screen.findByRole('button', { name: 'Собрать лучшее' }))
    await waitFor(() => expect(screen.getAllByTestId('compilation-item')).toHaveLength(1))
    expect(pickCompilation).toHaveBeenCalledWith(expect.objectContaining({
      category: 'rage', streamer: 'streamer', top_n: 10, max_total_s: 600, date_from: expect.any(Number),
    }))
  })

  it('shows the live progress and reloads the record when the task ends', async () => {
    const listCompilations = vi.fn(async () => [record()])
    const cancelTask = vi.fn(async () => task({ status: 'cancelled' }))
    useEngineStore.setState({
      tasks: { t1: task() },
      client: { searchLibrary: vi.fn(async () => page([])), listCompilations, cancelTask } as unknown as EngineClient,
    })
    render(<LibraryScreen />)
    const row = await screen.findByTestId('compilation-row')
    expect(within(row).getByText('собирается')).toBeTruthy()
    expect(within(row).getByRole('progressbar').getAttribute('aria-valuenow')).toBe('40')
    fireEvent.click(within(row).getByRole('button', { name: 'Отменить' }))
    expect(cancelTask).toHaveBeenCalledWith('t1')

    listCompilations.mockResolvedValue([record({ status: 'done', file: 'C:/out/Лучшее.mp4', duration: 60 })])
    act(() => useEngineStore.setState({ tasks: { t1: task({ status: 'done', progress: 1 }) } }))
    expect(await screen.findByText('готово')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Показать файл' }))
    expect((window as unknown as { streamcut: { showInFolder: ReturnType<typeof vi.fn> } }).streamcut.showInFolder)
      .toHaveBeenCalledWith('C:/out/Лучшее.mp4')
    fireEvent.click(screen.getByRole('button', { name: 'Скопировать главы' }))
    await waitFor(() => expect((window as unknown as { streamcut: { writeClipboardText: ReturnType<typeof vi.fn> } })
      .streamcut.writeClipboardText).toHaveBeenCalledWith('0:00 Первый\n0:32 Второй'))
  })
})
