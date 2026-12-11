import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { Moment } from '@streamcut/shared'
import type { EngineClient } from '../../api/engineClient'
import { parseTimecode, stepStates } from '../../lib/analysis'
import { useEngineStore } from '../../store/engine'
import { categoryCounts, filterAndSort, mergeNeighbors, mergedLength, selectionSummary, useMomentsStore } from '../../store/moments'
import { useNavigation } from '../../store/navigation'
import { useProjectStore } from '../../store/project'
import { makeProject, makeTask } from '../../test/fixtures'
import { MomentsScreen } from './MomentsScreen'

function moment(patch: Partial<Moment>): Moment {
  return {
    id: 'funny-100', start: 90, end: 120, peak: 100, auto_start: 90, auto_end: 120, score: 72,
    category: 'funny', secondary: null, scores: { funny: 72, rage: 10, sad: 5 },
    reasons: [
      { signal: 'burst_funny', label: 'Чат ×4 к среднему, смеются', points: 25 },
      { signal: 'laugh', label: 'Смех — 2 всплеск(а)', points: 18 },
    ],
    tags: ['burst_funny', 'laugh'], title: '«ну ты даёшь!»', hook: true, selected: false, vote: 0, edited: false,
    confidence: 0.8, needs_review: false, flags: [], source: 'rules', reasoning: null, virality: null,
    ...patch,
    auto_category: patch.auto_category ?? patch.category ?? 'funny',
  }
}

const MOMENTS = [
  moment({}),
  moment({ id: 'rage-300', category: 'rage', score: 55, start: 290, end: 350, peak: 300, title: '«да как так»', tags: ['scream', 'profanity'] }),
  moment({ id: 'sad-500', category: 'sad', score: 40, start: 495, end: 515, peak: 500, title: '«жаль»', selected: true }),
]

describe('moment selectors', () => {
  it('filters, sorts and counts', () => {
    expect(filterAndSort(MOMENTS, 'all', 'score').map((m) => m.id)).toEqual(['funny-100', 'rage-300', 'sad-500'])
    expect(filterAndSort(MOMENTS, 'all', 'duration').map((m) => m.id)).toEqual(['rage-300', 'funny-100', 'sad-500'])
    expect(filterAndSort(MOMENTS, 'rage', 'time').map((m) => m.id)).toEqual(['rage-300'])
    expect(categoryCounts(MOMENTS)).toEqual({ all: 3, review: 0, rejected: 0, funny: 1, rage: 1, sad: 1, hype: 0, wholesome: 0 })
    const unsure = [...MOMENTS, moment({ id: 'sad-700', category: 'sad', needs_review: true, confidence: 0.4 })]
    expect(filterAndSort(unsure, 'review', 'score').map((m) => m.id)).toEqual(['sad-700'])
    expect(categoryCounts(unsure).review).toBe(1)
  })

  it('finds neighbours to glue and the glued length', () => {
    const [funny, rage, sad] = MOMENTS
    expect(mergedLength(funny, sad)).toBe(50) // 30 + 20, the gap is cut
    expect(mergedLength(rage, moment({ id: 'x', start: 340, end: 360 }))).toBe(70) // overlap counted once
    expect(mergeNeighbors(MOMENTS, rage)).toEqual({ prev: funny, next: sad })
    expect(mergeNeighbors([...MOMENTS.slice(1), { ...funny, vote: -1 }], rage).prev).toBeNull() // rejected: skipped
  })

  it('parses timecodes', () => {
    expect(parseTimecode('1:02:03')).toBe(3723)
    expect(parseTimecode(' 4:05.5 ')).toBe(245.5)
    expect(parseTimecode('95')).toBe(95)
    expect(parseTimecode('4:75')).toBeNull()
    expect(parseTimecode('abc')).toBeNull()
    expect(parseTimecode('')).toBeNull()
  })

  it('summarises the selection', () => {
    const picked = MOMENTS.map((m) => ({ ...m, selected: m.id !== 'rage-300' }))
    expect(selectionSummary(picked)).toEqual({ count: 2, totalS: 50, avgS: 25, left: 1 })
  })

  it('maps engine stages to the 4 UI steps', () => {
    expect(stepStates(makeTask({ kind: 'analysis', stage: 'text' }))).toEqual({
      transcribe: 'done', audio: 'done', chat: 'active', scoring: 'pending',
    })
    expect(stepStates(makeTask({ kind: 'analysis', stage: 'models' })).transcribe).toBe('active')
    expect(stepStates(makeTask({ kind: 'analysis', stage: 'classify' }))).toEqual({
      transcribe: 'done', audio: 'done', chat: 'done', scoring: 'active',
    })
    expect(Object.values(stepStates(makeTask({ status: 'done' })))).toEqual(['done', 'done', 'done', 'done'])
  })
})

describe('MomentsScreen', () => {
  const project = makeProject({ status: 'ready', analysis: { status: 'done', model: 'small', timings: {} } })
  let updateMoment: ReturnType<typeof vi.fn>
  let startAnalysis: ReturnType<typeof vi.fn>
  let addManualMoment: ReturnType<typeof vi.fn>
  let exportLabels: ReturnType<typeof vi.fn>
  let mergeMoments: ReturnType<typeof vi.fn>
  let updateStreamerProfile: ReturnType<typeof vi.fn>
  const PROFILE = { id: 'twitch-buster', name: 'buster', custom_emotes: {}, baseline_lufs: -22.5, baseline_chat_rate: 2, vods: 3, feedback: 2 }

  beforeEach(() => {
    startAnalysis = vi.fn(async () => makeTask({ kind: 'analysis' }))
    addManualMoment = vi.fn(async (_id: string, b: { start: number; end: number; category: Moment['category'] }) =>
      moment({ id: 'manual-750', ...b, peak: (b.start + b.end) / 2, score: 0, source: 'manual', title: '«вот это да»' }))
    mergeMoments = vi.fn(async (_id: string, ids: string[]) =>
      moment({ id: 'merged-90', start: 90, end: 350, source: 'manual', merged_from: ids, selected: true, title: '«склейка»' }))
    exportLabels = vi.fn(async () => ({ path: 'C:/p/labels.json', positives: 2, rejected: 1, reviewed_until: 600 }))
    updateStreamerProfile = vi.fn(async (_id: string, body: { custom_emotes: Record<string, string[]> }) => ({ ...PROFILE, ...body }))
    updateMoment = vi.fn(async (_id: string, mid: string, patch: Partial<Moment>) => ({ ...MOMENTS.find((m) => m.id === mid)!, ...patch }))
    useProjectStore.setState({ current: project })
    useNavigation.setState({ screen: 'moments' })
    useEngineStore.setState({
      tasks: {},
      client: {
        updateMoment, startAnalysis, updateStreamerProfile, momentThumbUrl: () => 'http://x/thumb', cancelTask: vi.fn(),
        getStreamerProfile: vi.fn(async () => PROFILE),
        getAiDevice: vi.fn(async () => ({ supported: true, cuda_devices: 0, runtime_installed: false, runtime_bytes: 553162896 })),
        downloadModel: vi.fn(async () => ({ id: 'dl-1' })),
        addManualMoment, exportLabels, mergeMoments,
        getTracks: vi.fn(async (_p: string, start: number, end: number) => ({ start, end, wave_per_s: 50, waveform: [], chat: null, words: [] })),
      } as unknown as EngineClient,
    })
    useMomentsStore.setState({
      projectId: project.id, moments: MOMENTS, ready: true, hasChat: true, filter: 'all', sort: 'score',
      visible: 20, activeId: 'funny-100', error: null, busy: false, classifier: null,
    })
  })

  it('shows rows with score, timecode, title and tags; selected rows are marked', () => {
    render(<MomentsScreen />)
    const rows = screen.getAllByTestId('moment-row')
    expect(rows).toHaveLength(3)
    expect(rows[0].textContent).toContain('72')
    expect(rows[0].textContent).toContain('1:30–2:00')
    expect(rows[0].textContent).toContain('«ну ты даёшь!»')
    expect(rows[0].textContent).toContain('чат')
    expect(rows[2].getAttribute('data-selected')).toBe('true')
    expect(within(rows[2]).getByRole('button', { name: /В композиции/ })).toBeTruthy()
  })

  it('moves through the list with ↑/↓ and selects with Enter; I/O set the bounds at the playhead', async () => {
    render(<MomentsScreen />)
    const active = () => screen.getAllByTestId('moment-row').findIndex((r) => r.getAttribute('data-active'))
    expect(active()).toBe(0)
    fireEvent.keyDown(window, { code: 'ArrowDown' })
    expect(active()).toBe(1)
    fireEvent.keyDown(window, { code: 'ArrowDown' })
    fireEvent.keyDown(window, { code: 'ArrowDown' }) // the end of the list stays
    expect(active()).toBe(2)
    fireEvent.keyDown(window, { code: 'ArrowUp' })
    expect(active()).toBe(1)
    fireEvent.keyDown(window, { code: 'Enter' })
    await waitFor(() => expect(updateMoment).toHaveBeenCalledWith(project.id, 'rage-300', { selected: true }))
    // typing in a field is text, not shortcuts
    const sort = screen.getAllByRole('combobox')[0]
    fireEvent.keyDown(sort, { code: 'ArrowDown' })
    expect(active()).toBe(1)
    // I/O: the active moment (290–350) gets its bounds at the player position
    const video = document.querySelector('video') as HTMLVideoElement
    video.currentTime = 300
    fireEvent.keyDown(window, { code: 'KeyI' })
    await waitFor(() => expect(updateMoment).toHaveBeenCalledWith(project.id, 'rage-300', { start: 300, end: 350 }))
    video.currentTime = 330
    fireEvent.keyDown(window, { code: 'KeyO' })
    await waitFor(() => expect(updateMoment).toHaveBeenCalledWith(project.id, 'rage-300', { start: 300, end: 330 }))
  })

  it('filters by category chips with counts', () => {
    render(<MomentsScreen />)
    fireEvent.click(screen.getByRole('tab', { name: /Рейдж 1/ }))
    expect(screen.getAllByTestId('moment-row')).toHaveLength(1)
    expect(screen.getByRole('tab', { name: /Все 3/ })).toBeTruthy()
    expect(screen.getByTestId('why-panel').textContent).toContain('55/100')
    expect(screen.getByRole('button', { name: /Собрать 1 клип$/ })).toBeTruthy()
  })

  it('shows the review chip only when the engine is unsure, with confidence on each row', () => {
    render(<MomentsScreen />)
    expect(screen.queryByRole('tab', { name: /Нужна проверка/ })).toBeNull()
    expect(screen.getAllByTestId('confidence')[0].textContent).toBe('80%')
    act(() => {
      useMomentsStore.setState({ moments: [...MOMENTS, moment({ id: 'sad-700', category: 'sad', start: 700, end: 730, peak: 710, needs_review: true, confidence: 0.42 })] })
    })
    fireEvent.click(screen.getByRole('tab', { name: /Нужна проверка 1/ }))
    const rows = screen.getAllByTestId('moment-row')
    expect(rows).toHaveLength(1)
    expect(within(rows[0]).getByTestId('needs-review')).toBeTruthy()
  })

  it('shows the AI opinion and the sanity-check note in the why panel', () => {
    useMomentsStore.setState({
      classifier: 'qwen2.5:7b-instruct',
      moments: [moment({ category: 'sad', source: 'llm', reasoning: 'Чат пишет F, стример вздыхает', flags: ['sanity_downgrade'], needs_review: true })],
    })
    render(<MomentsScreen />)
    const verdict = screen.getByTestId('verdict')
    expect(verdict.textContent).toContain('Мнение ИИ (qwen2.5:7b-instruct)')
    expect(screen.getByTestId('ai-reasoning').textContent).toBe('Чат пишет F, стример вздыхает')
    expect(verdict.textContent).toContain('переведено в «Грустные»')
  })

  it('hides rejected moments behind their own chip', () => {
    useMomentsStore.setState({ moments: [...MOMENTS, moment({ id: 'rage-900', category: 'rage', start: 900, end: 930, peak: 910, vote: -1 })] })
    render(<MomentsScreen />)
    expect(screen.getAllByTestId('moment-row')).toHaveLength(3)
    expect(screen.getByRole('tab', { name: /Рейдж 1/ })).toBeTruthy()
    fireEvent.click(screen.getByRole('tab', { name: /Отклонённые 1/ }))
    expect(screen.getAllByTestId('moment-row')).toHaveLength(1)
  })

  it('shows the streamer profile, saves custom emotes and reclassifies with the AI', async () => {
    useMomentsStore.setState({ classifier: 'qwen2.5:7b-instruct' })
    render(<MomentsScreen />)
    const panel = await screen.findByTestId('profile-panel')
    expect(panel.textContent).toContain('buster')
    expect(panel.textContent).toContain('3 VOD · 2 исправления')
    const input = within(panel).getByLabelText('Эмоуты: Смешное')
    fireEvent.change(input, { target: { value: 'busterLol, ахах  busterLol2' } })
    await act(async () => {
      fireEvent.blur(input)
    })
    expect(updateStreamerProfile).toHaveBeenCalledWith(project.id, { custom_emotes: { funny: ['busterLol', 'ахах', 'busterLol2'] } })
    await act(async () => {
      fireEvent.click(within(panel).getByRole('button', { name: /Переклассифицировать/ }))
    })
    expect(startAnalysis).toHaveBeenCalledWith(project.id, undefined, true)
  })

  it('adds a missed moment by timecode and exports the labels', async () => {
    render(<MomentsScreen />)
    const panel = screen.getByTestId('labeling-panel')
    fireEvent.change(within(panel).getByLabelText('Начало, 1:23:45'), { target: { value: '12:30' } })
    fireEvent.change(within(panel).getByLabelText('Конец'), { target: { value: '12:00' } })
    fireEvent.click(within(panel).getByRole('button', { name: /Добавить пропущенный/ }))
    expect(addManualMoment).not.toHaveBeenCalled()
    expect(panel.textContent).toContain('не короче 1 с')
    fireEvent.change(within(panel).getByLabelText('Конец'), { target: { value: '12:55' } })
    fireEvent.change(within(panel).getByLabelText('Категория'), { target: { value: 'hype' } })
    await act(async () => {
      fireEvent.click(within(panel).getByRole('button', { name: /Добавить пропущенный/ }))
    })
    expect(addManualMoment).toHaveBeenCalledWith(project.id, { start: 750, end: 775, category: 'hype' })
    expect(screen.getAllByTestId('moment-row')).toHaveLength(4)
    expect(screen.getByTestId('verdict').textContent).toContain('Отмечен вручную')

    fireEvent.change(within(panel).getByLabelText('Просмотрено до'), { target: { value: '10:00' } })
    await act(async () => {
      fireEvent.click(within(panel).getByRole('button', { name: /Экспорт разметки/ }))
    })
    expect(exportLabels).toHaveBeenCalledWith(project.id, 600)
    expect(screen.getByTestId('labels-saved').textContent).toContain('2 меток, 1 отклонённых, до 10:00')
  })

  it('explains the active moment and summarises the selection', () => {
    render(<MomentsScreen />)
    const why = screen.getByTestId('why-panel')
    expect(why.textContent).toContain('72/100')
    expect(why.textContent).toContain('Чат ×4 к среднему, смеются+25')
    const sel = screen.getByTestId('selection-panel')
    expect(sel.textContent).toContain('Клипов1')
    expect(sel.textContent).toContain('Не вошли2')
    fireEvent.click(within(sel).getByRole('button', { name: /Собрать 1 клип$/ }))
    expect(useNavigation.getState().screen).toBe('composition')
  })

  it('adds to composition and votes (saved via PATCH)', async () => {
    render(<MomentsScreen />)
    const row = screen.getAllByTestId('moment-row')[0]
    fireEvent.click(within(row).getByRole('button', { name: /В композицию/ }))
    expect(updateMoment).toHaveBeenCalledWith(project.id, 'funny-100', { selected: true })
    fireEvent.click(within(row).getByRole('button', { name: 'Хороший момент' }))
    expect(updateMoment).toHaveBeenLastCalledWith(project.id, 'funny-100', { vote: 1 })
  })

  it('corrects the category from the why panel and shows the detected one', async () => {
    render(<MomentsScreen />)
    const why = screen.getByTestId('why-panel')
    expect(within(why).getByRole('radio', { name: /Смешное/ }).getAttribute('aria-checked')).toBe('true')
    await act(async () => {
      fireEvent.click(within(why).getByRole('radio', { name: /Рейдж/ }))
    })
    expect(updateMoment).toHaveBeenLastCalledWith(project.id, 'funny-100', { category: 'rage' })
    expect(within(why).getByRole('radio', { name: /Рейдж/ }).getAttribute('aria-checked')).toBe('true')
    expect(within(why).getByTestId('category-overridden').textContent).toContain('Смешное')
  })

  it('rolls back a failed selection without undoing a saved selection on another row', async () => {
    let rejectSelection!: (error: Error) => void
    updateMoment.mockImplementationOnce(() => new Promise<Moment>((_resolve, reject) => {
      rejectSelection = reject
    }))
    const first = useMomentsStore.getState().toggleSelected('funny-100')
    await useMomentsStore.getState().toggleSelected('rage-300')
    rejectSelection(new Error('request failed'))
    await first

    render(<MomentsScreen />)
    expect(screen.getByRole('button', { name: /Собрать 2 клипа$/ })).toBeTruthy()
    expect(useMomentsStore.getState().moments.filter((m) => m.selected).map((m) => m.id))
      .toEqual(['rage-300', 'sad-500'])
  })

  it('plays the moment from the local media protocol', () => {
    render(<MomentsScreen />)
    const video = screen.getByTestId('moment-video') as HTMLVideoElement
    expect(video.getAttribute('src')).toBe(`streamcut-media://project/${encodeURIComponent(project.id)}/video#t=90`)
    expect(screen.getByRole('button', { name: 'Начало клипа' })).toBeTruthy()
  })

  it('scrubs the playhead by click and drag, clamped to the trim handles', () => {
    render(<MomentsScreen />)
    const video = screen.getByTestId('moment-video') as HTMLVideoElement
    let current = 90
    Object.defineProperty(video, 'currentTime', { get: () => current, set: (v: number) => { current = v } })
    let paused = false
    Object.defineProperty(video, 'paused', { get: () => paused })
    video.pause = vi.fn(() => { paused = true })
    video.play = vi.fn(async () => { paused = false })
    const track = screen.getByTestId('trim-track')
    // Track shows 70..140 s (20 s context around 90..120) over 700 px -> 10 px per second
    track.getBoundingClientRect = () => ({ left: 0, width: 700, top: 0, height: 36, right: 700, bottom: 36, x: 0, y: 0, toJSON: () => ({}) })
    track.setPointerCapture = vi.fn()
    const fire = (type: string, x: number) =>
      act(() => { track.dispatchEvent(new MouseEvent(type, { clientX: x, button: 0, bubbles: true })) })
    const caption = () => screen.getByText(/\/ 1:30–2:00/).textContent

    fire('pointerdown', 350) // 105 s
    expect(current).toBe(105)
    expect(video.pause).toHaveBeenCalled()
    expect(caption()).toContain('1:45 /')
    fire('pointermove', 600) // 130 s -> clamped to the end handle
    expect(current).toBe(120)
    fire('pointermove', 0) // 70 s -> clamped to the start handle
    expect(current).toBe(90)
    fire('pointermove', 400)
    fire('pointerup', 400)
    expect(current).toBe(110)
    expect(caption()).toContain('1:50 /')
    expect(video.play).toHaveBeenCalledTimes(1) // was playing -> resumes
    expect(screen.getByTestId('playhead').getAttribute('aria-valuenow')).toBe('110')

    // Paused video stays paused after a click
    paused = true
    fire('pointerdown', 300)
    fire('pointerup', 300)
    expect(current).toBe(100)
    expect(video.play).toHaveBeenCalledTimes(1)
    // Handle drags do not start a scrub
    const handle = screen.getByRole('button', { name: 'Начало клипа' })
    handle.setPointerCapture = vi.fn()
    fireEvent.pointerDown(handle, { clientX: 350 })
    expect(current).toBe(100)
  })

  it('shows analysis steps with progress, ETA and cancel while running', () => {
    useMomentsStore.setState({ ready: false, moments: [] })
    useProjectStore.setState({ current: { ...project, analysis: { status: 'running', model: 'small', timings: {} } } })
    useEngineStore.setState((s) => ({
      tasks: { a1: makeTask({ id: 'a1', kind: 'analysis', ref: project.id, stage: 'audio', progress: 0.62, eta_s: 170 }) },
      client: s.client,
    }))
    render(<MomentsScreen />)
    const panel = screen.getByTestId('analysis-progress')
    expect(panel.textContent).toContain('62 %')
    expect(panel.textContent).toContain('осталось ~3 мин')
    const steps = panel.querySelectorAll('li')
    expect([...steps].map((li) => li.getAttribute('data-state'))).toEqual(['done', 'active', 'pending', 'pending'])
    fireEvent.click(within(panel).getByRole('button', { name: /Отменить/ }))
    expect((useEngineStore.getState().client as unknown as { cancelTask: ReturnType<typeof vi.fn> }).cancelTask).toHaveBeenCalledWith('a1')
  })

  it('offers to start the analysis when there is none', () => {
    useMomentsStore.setState({ ready: false, moments: [] })
    useProjectStore.setState({ current: { ...project, analysis: null } })
    render(<MomentsScreen />)
    expect(screen.getAllByRole('button', { name: /Найти моменты/ }).length).toBeGreaterThan(0)
    expect(screen.getByText('Оценка — эвристика, не приговор. Проверьте хук в первых секундах.')).toBeTruthy()
  })

  it('offers the CUDA download on the analysis card when an NVIDIA GPU has no runtime yet', async () => {
    useMomentsStore.setState({ ready: false, moments: [] })
    useProjectStore.setState({ current: { ...project, analysis: null } })
    const client = useEngineStore.getState().client as unknown as Record<string, ReturnType<typeof vi.fn>>
    client.getAiDevice.mockResolvedValue({ supported: true, cuda_devices: 1, runtime_installed: false, runtime_bytes: 553162896 })
    render(<MomentsScreen />)
    const hint = await screen.findByTestId('gpu-boost')
    expect(hint.textContent).toContain('NVIDIA')
    await act(async () => fireEvent.click(within(hint).getByRole('button', { name: /Ускорить анализ/ })))
    expect(client.downloadModel).toHaveBeenCalledWith('cuda-runtime')
  })

  it('no CUDA hint without an NVIDIA GPU', async () => {
    useMomentsStore.setState({ ready: false, moments: [] })
    useProjectStore.setState({ current: { ...project, analysis: null } })
    render(<MomentsScreen />)
    await act(async () => {})
    expect(screen.queryByTestId('gpu-boost')).toBeNull()
  })

  it('glues the active moment with the next one; the parts leave the selection', async () => {
    useMomentsStore.setState({ moments: MOMENTS.map((m) => ({ ...m, selected: true })) })
    render(<MomentsScreen />)
    const panel = screen.getByTestId('merge-buttons')
    expect(within(panel).queryByRole('button', { name: /предыдущим/ })).toBeNull() // funny-100 is the first
    await act(async () => fireEvent.click(within(panel).getByRole('button', { name: 'Склеить со следующим' })))
    expect(mergeMoments).toHaveBeenCalledWith(project.id, ['funny-100', 'rage-300'])
    const st = useMomentsStore.getState()
    expect(st.activeId).toBe('merged-90')
    expect(st.moments.filter((m) => m.selected).map((m) => m.id)).toEqual(['sad-500', 'merged-90'])
    expect(screen.getByTestId('merged').textContent).toContain('Расклеить')
  })

  it('disables gluing that would exceed 90 s', () => {
    useMomentsStore.setState({ moments: [MOMENTS[0], moment({ id: 'long', start: 200, end: 270 })] })
    render(<MomentsScreen />)
    const next = within(screen.getByTestId('merge-buttons')).getByRole('button', { name: 'Склеить со следующим' })
    expect((next as HTMLButtonElement).disabled).toBe(true)
    expect(next.getAttribute('title')).toContain('100 с')
  })
})
