import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import type { Moment } from '@streamcut/shared'
import type { EngineClient } from '../../api/engineClient'
import { stepStates } from '../../lib/analysis'
import { useEngineStore } from '../../store/engine'
import { categoryCounts, filterAndSort, selectionSummary, useMomentsStore } from '../../store/moments'
import { useNavigation } from '../../store/navigation'
import { useProjectStore } from '../../store/project'
import { makeProject, makeTask } from '../../test/fixtures'
import { MomentsScreen } from './MomentsScreen'

function moment(patch: Partial<Moment>): Moment {
  return {
    id: 'funny-100', start: 90, end: 120, peak: 100, auto_start: 90, auto_end: 120, score: 72,
    category: 'funny', secondary: null, scores: { funny: 72, rage: 10, sad: 5 },
    reasons: [
      { signal: 'chat_burst', label: 'Чат ×4 к среднему', points: 25 },
      { signal: 'laugh', label: 'Смех — 2 всплеск(а)', points: 18 },
    ],
    tags: ['chat_burst', 'laugh'], title: '«ну ты даёшь!»', hook: true, selected: false, vote: 0, edited: false,
    ...patch,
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
    expect(categoryCounts(MOMENTS)).toEqual({ all: 3, funny: 1, rage: 1, sad: 1 })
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
    expect(Object.values(stepStates(makeTask({ status: 'done' })))).toEqual(['done', 'done', 'done', 'done'])
  })
})

describe('MomentsScreen', () => {
  const project = makeProject({ status: 'ready', analysis: { status: 'done', model: 'small', timings: {} } })
  let updateMoment: ReturnType<typeof vi.fn>

  beforeEach(() => {
    updateMoment = vi.fn(async (_id: string, mid: string, patch: Partial<Moment>) => ({ ...MOMENTS.find((m) => m.id === mid)!, ...patch }))
    useProjectStore.setState({ current: project })
    useNavigation.setState({ screen: 'moments' })
    useEngineStore.setState({
      tasks: {},
      client: { updateMoment, momentThumbUrl: () => 'http://x/thumb', cancelTask: vi.fn() } as unknown as EngineClient,
    })
    useMomentsStore.setState({
      projectId: project.id, moments: MOMENTS, ready: true, hasChat: true, filter: 'all', sort: 'score',
      visible: 20, activeId: 'funny-100', error: null, busy: false,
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

  it('filters by category chips with counts', () => {
    render(<MomentsScreen />)
    fireEvent.click(screen.getByRole('tab', { name: /Рейдж 1/ }))
    expect(screen.getAllByTestId('moment-row')).toHaveLength(1)
    expect(screen.getByRole('tab', { name: /Все 3/ })).toBeTruthy()
    expect(screen.getByTestId('why-panel').textContent).toContain('55/100')
    expect(screen.getByRole('button', { name: /Собрать 1 клип$/ })).toBeTruthy()
  })

  it('explains the active moment and summarises the selection', () => {
    render(<MomentsScreen />)
    const why = screen.getByTestId('why-panel')
    expect(why.textContent).toContain('72/100')
    expect(why.textContent).toContain('Чат ×4 к среднему+25')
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
})
