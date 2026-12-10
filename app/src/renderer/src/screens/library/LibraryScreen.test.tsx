import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { LibraryClip, LibraryPage } from '@streamcut/shared'
import type { EngineClient } from '../../api/engineClient'
import { useEngineStore } from '../../store/engine'
import { DEFAULT_FILTERS, snippetParts, toQuery, useLibraryStore } from '../../store/library'
import { useMomentsStore } from '../../store/moments'
import { useNavigation } from '../../store/navigation'
import { useProjectStore } from '../../store/project'
import { LibraryScreen } from './LibraryScreen'

const clip = (over: Partial<LibraryClip> = {}): LibraryClip => ({
  project_id: 'p1', moment_id: 'm1', title: 'Он упал с крыши', category: 'funny', score: 72, start: 10, end: 40,
  selected: false, exported_file: null, streamer: 'streamer', platform: 'twitch', project_name: 'VOD', game: 'Minecraft',
  published_at: 1_800_000_000, created_at: 1_800_000_000, language: 'ru', snippet: null, ...over,
})

const page = (items: LibraryClip[], over: Partial<LibraryPage> = {}): LibraryPage => ({
  items, total: items.length,
  streamers: [{ value: 'streamer', count: 2 }, { value: 'other', count: 1 }],
  categories: [{ value: 'funny', count: 2 }, { value: 'rage', count: 1 }],
  ...over,
})

describe('library helpers', () => {
  it('builds the engine query from the filters', () => {
    expect(toQuery(DEFAULT_FILTERS, 0)).toMatchObject({ sort: 'score', offset: 0, limit: 40 })
    const q = toQuery({ ...DEFAULT_FILTERS, q: ' крыша ', period: 'week', selected: true }, 40, 1_000_000)
    expect(q).toMatchObject({ q: 'крыша', sort: 'relevance', selected: true, offset: 40, date_from: 1_000_000 - 7 * 86400 })
    expect(q.exported).toBeUndefined()
  })

  it('splits a snippet into plain and highlighted parts', () => {
    expect(snippetParts('ну [[ты]] и [[крыша]]!')).toEqual([
      { text: 'ну ', hit: false }, { text: 'ты', hit: true }, { text: ' и ', hit: false }, { text: 'крыша', hit: true }, { text: '!', hit: false },
    ])
  })
})

describe('LibraryScreen', () => {
  beforeEach(() => {
    useLibraryStore.setState({ filters: DEFAULT_FILTERS, items: [], total: 0, streamers: [], categories: [], loading: false, error: null, loaded: false })
    useEngineStore.setState({ tasks: {}, client: null })
    useProjectStore.setState({ current: null, recent: [] })
    useNavigation.setState({ screen: 'library' })
    ;(window as unknown as { streamcut: unknown }).streamcut = { log: vi.fn(), showInFolder: vi.fn(async () => undefined) }
  })

  it('searches by phrase and filters by streamer, highlighting the words found', async () => {
    const searchLibrary = vi.fn(async (q: { q?: string }) =>
      q.q ? page([clip({ snippet: 'да он [[упал]] прямо' })]) : page([clip(), clip({ moment_id: 'm2', title: 'Рейдж', category: 'rage' })]))
    const client = { searchLibrary, momentThumbUrl: () => 'thumb' } as unknown as EngineClient
    useEngineStore.setState({ client })
    render(<LibraryScreen />)
    expect(await screen.findAllByTestId('library-clip')).toHaveLength(2)

    fireEvent.change(screen.getByLabelText('Поиск по клипам'), { target: { value: 'упал' } })
    await waitFor(() => expect(searchLibrary).toHaveBeenLastCalledWith(expect.objectContaining({ q: 'упал', sort: 'relevance' })))
    expect(await screen.findByTestId('library-snippet')).toBeTruthy()
    expect(screen.getByText('упал', { selector: 'mark' })).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: /other/ }))
    await waitFor(() => expect(searchLibrary).toHaveBeenLastCalledWith(expect.objectContaining({ streamer: 'other' })))
  })

  it('shows an empty state and opens a clip on Moments, switching project', async () => {
    const client = {
      searchLibrary: vi.fn(async () => page([clip({ exported_file: 'C:/out/1_clip.mp4' })])),
      momentThumbUrl: () => 'thumb',
      getProject: vi.fn(async () => ({ id: 'p1' })),
    } as unknown as EngineClient
    useEngineStore.setState({ client })
    const load = vi.fn(async () => undefined)
    useMomentsStore.setState({ load })
    render(<LibraryScreen />)
    fireEvent.click(await screen.findByRole('button', { name: 'Показать файл' }))
    expect((window as unknown as { streamcut: { showInFolder: ReturnType<typeof vi.fn> } }).streamcut.showInFolder).toHaveBeenCalledWith('C:/out/1_clip.mp4')

    fireEvent.click(screen.getAllByRole('button', { name: 'Открыть в «Моментах»' })[0])
    await waitFor(() => expect(useNavigation.getState().screen).toBe('moments'))
    expect(useProjectStore.getState().current?.id).toBe('p1')
    expect(useMomentsStore.getState().activeId).toBe('m1')
  })

  it('says when nothing is indexed yet', async () => {
    const client = { searchLibrary: vi.fn(async () => page([], { streamers: [], categories: [] })) } as unknown as EngineClient
    useEngineStore.setState({ client })
    render(<LibraryScreen />)
    expect(await screen.findByText(/Клипов пока нет/)).toBeTruthy()
    expect(screen.getByTestId('library-total').textContent).toBe('0 клипов')
  })
})
