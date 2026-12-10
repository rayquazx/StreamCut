import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { ClipEdit, ClipEditView, Moment } from '@streamcut/shared'
import type { EngineClient } from '../../api/engineClient'
import { SAVE_DELAY_MS, gainAt, useEditorStore } from '../../store/editor'
import { useEngineStore } from '../../store/engine'
import { useMomentsStore } from '../../store/moments'
import { useNavigation } from '../../store/navigation'
import { useProjectStore } from '../../store/project'
import { makeProject } from '../../test/fixtures'
import { EditorScreen } from './EditorScreen'

vi.mock('jassub', () => ({ default: class { ready = Promise.resolve(); renderer = { setTrack: vi.fn() }; manualRender = vi.fn(async () => {}); destroy = vi.fn(async () => {}) } }))

const STYLE = {
  id: 'classic', name: 'Классика', font: 'Inter ExtraBold', bold: false, size: 5.2, color: '#FFFFFF', accent_color: '#FACC15',
  outline_color: '#000000', outline: 9, shadow: 0, shadow_color: '#000000', box: false, box_color: '#000000', glow: 0,
  uppercase: false, italic: false, animation: 'none', words_per_line: 3,
} as const

function view(edit: Partial<ClipEdit> = {}, patch: Partial<ClipEditView> = {}): ClipEditView {
  return {
    moment_id: 'funny-100', start: 100, end: 120, auto_start: 100, auto_end: 120, duration: 20,
    segments: [{ start: 100, end: 120 }],
    edit: { cues: null, style_id: null, style: {}, cuts: [], banner_range: null, ...edit },
    cues: [
      { id: 'c0', start: 101, end: 102, words: [{ w: 'Привет', s: 101, e: 101.5, accent: false }, { w: 'всем', s: 101.5, e: 102, accent: true }] },
      { id: 'c1', start: 103, end: 104, words: [{ w: 'поехали', s: 103, e: 103.8, accent: false }] },
    ],
    style: STYLE, frame: { preset: '9:16', width: 1080, height: 1920 },
    subtitles: { enabled: true, x: 8, y: 52, w: 64, h: 9 }, banner: null, banner_url_name: null,
    warnings: [], zones: [], proxy: { key: 'k1', ready: true, task_id: null }, has_transcript: true,
    ...patch,
  } as ClipEditView
}

const moment = (id: string, start: number) =>
  ({ id, start, end: start + 20, selected: true, title: `«${id}»`, category: 'funny', score: 50 }) as unknown as Moment

describe('EditorScreen', () => {
  let putEdit: ReturnType<typeof vi.fn>
  let getAss: ReturnType<typeof vi.fn>
  let getTracks: ReturnType<typeof vi.fn>

  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    putEdit = vi.fn(async (_p: string, _m: string, body: { edit: ClipEdit; start: number; end: number }) =>
      view(body.edit, { start: body.start, end: body.end }))
    getAss = vi.fn(async () => '[Script Info]')
    getTracks = vi.fn(async (_p: string, start: number, end: number) => ({
      start, end, wave_per_s: 50, waveform: Array.from({ length: Math.round((end - start) * 50) }, (_, i) => (i % 50) / 50),
      chat: Array.from({ length: Math.ceil(end - start) }, () => 3), words: [{ start: 100.6, end: 101.3 }],
    }))
    useProjectStore.setState({ current: makeProject({ status: 'ready' }) })
    useMomentsStore.setState({ moments: [moment('funny-100', 100)], load: vi.fn(async () => {}) } as never)
    useNavigation.setState({ screen: 'editor' })
    useEditorStore.setState({ projectId: null, momentId: null, view: null, doc: null, past: [], future: [], styles: [], error: null, t: 0, selection: null })
    useEngineStore.setState({
      tasks: {},
      client: {
        ensureClipProxy: vi.fn(async () => view()),
        getClipPosts: vi.fn(async () => { throw new Error('not in these tests') }),
        getClipComposition: vi.fn(async () => ({ clip: { subtitles: { enabled: true, x: 8, y: 52, w: 64, h: 9 }, banner: null } })),
        putClipComposition: vi.fn(async () => ({})),
        listSubtitleStyles: vi.fn(async () => [STYLE, { ...STYLE, id: 'karaoke', name: 'Караоке', animation: 'karaoke' }]),
        listFonts: vi.fn(async () => []),
        getTracks,
        fontUrl: () => 'http://x/font.ttf',
        putClipEdit: putEdit,
        getClipSubtitles: getAss,
        clipPreviewUrl: () => 'http://x/preview',
        assetUrl: () => 'http://x/banner.png',
      } as unknown as EngineClient,
    })
  })
  afterEach(() => vi.useRealTimers())

  const ready = async () => {
    render(<EditorScreen />)
    await waitFor(() => expect(screen.getByTestId('timeline')).toBeTruthy())
  }
  const save = async () => {
    await act(async () => void vi.advanceTimersByTime(SAVE_DELAY_MS + 10))
  }

  it('shows phrases, styles and three timeline tracks', async () => {
    await ready()
    expect(screen.getAllByTestId('cue-block')).toHaveLength(2)
    expect(screen.getByTestId('track-video')).toBeTruthy()
    expect(screen.getByTestId('track-banner').textContent).toContain('Баннер не загружен')
    expect(screen.getByRole('radio', { name: /Караоке/ })).toBeTruthy()
    expect(screen.getByTestId('player-time').textContent).toBe('0:00.00 / 0:20.00')
    expect(getAss).toHaveBeenCalled() // the exact export ASS feeds the JASSUB canvas
  })

  it('edits phrase text keeping word timings, one save and one undo step for the typing', async () => {
    await ready()
    const input = screen.getByLabelText('Текст реплики 1')
    fireEvent.focus(input)
    fireEvent.change(input, { target: { value: 'Привет всем!' } })
    fireEvent.change(input, { target: { value: 'Привет всем!!' } })
    await save()
    await waitFor(() => expect(putEdit).toHaveBeenCalledTimes(1))
    const cues = putEdit.mock.calls[0][2].edit.cues
    expect(cues[0].words.map((w: { w: string; s: number }) => [w.w, w.s])).toEqual([['Привет', 101], ['всем!!', 101.5]])
    expect(useEditorStore.getState().past).toHaveLength(1) // typing gesture coalesced
    act(() => useEditorStore.getState().undo())
    expect(useEditorStore.getState().doc!.edit.cues).toBeNull()
    act(() => useEditorStore.getState().redo())
    expect(useEditorStore.getState().doc!.edit.cues![0].words[1].w).toBe('всем!!')
  })

  it('splits at the playhead with S and deletes the piece with Delete (a cut)', async () => {
    await ready()
    act(() => useEditorStore.getState().setT(5))
    fireEvent.keyDown(window, { code: 'KeyS', key: 's' })
    expect(screen.getAllByTestId('piece')).toHaveLength(2)
    fireEvent.pointerDown(screen.getAllByTestId('piece')[0])
    fireEvent.keyDown(window, { code: 'Delete', key: 'Delete' })
    await save()
    await waitFor(() => expect(putEdit).toHaveBeenCalled())
    expect(putEdit.mock.calls.at(-1)![2].edit.cuts).toEqual([{ start: 100, end: 105 }])
    // Ctrl+Z restores the piece (works in the Russian layout: physical key code)
    fireEvent.keyDown(window, { code: 'KeyZ', key: 'я', ctrlKey: true })
    expect(useEditorStore.getState().doc!.edit.cuts).toEqual([])
  })

  it('does not steal keys while typing in a field', async () => {
    await ready()
    const input = screen.getByLabelText('Текст реплики 2')
    fireEvent.keyDown(input, { code: 'KeyS', key: 's' })
    expect(screen.getAllByTestId('piece')).toHaveLength(1)
  })

  it('I / O set the clip bounds at the playhead; style pick resets overrides', async () => {
    await ready()
    act(() => useEditorStore.getState().setT(2))
    fireEvent.keyDown(window, { code: 'KeyI', key: 'i' })
    expect(useEditorStore.getState().doc!.start).toBe(102)
    act(() => useEditorStore.getState().setT(10))
    fireEvent.keyDown(window, { code: 'KeyO', key: 'o' })
    expect(useEditorStore.getState().doc!.end).toBe(112) // output 10 s after the new start (102)
    fireEvent.click(screen.getByRole('radio', { name: /Караоке/ }))
    await save()
    await waitFor(() => expect(putEdit).toHaveBeenCalled())
    const body = putEdit.mock.calls.at(-1)![2]
    expect(body).toMatchObject({ start: 102, end: 112, edit: { style_id: 'karaoke', style: {} } })
  })

  it('toggles the accent word and splits a phrase from the word chips', async () => {
    await ready()
    fireEvent.click(screen.getByRole('button', { name: 'Привет' }))
    expect(useEditorStore.getState().doc!.edit.cues![0].words.map((w) => w.accent)).toEqual([true, false])
    fireEvent.click(screen.getByRole('button', { name: 'Разбить после «Привет»' }))
    expect(useEditorStore.getState().doc!.edit.cues!.map((c) => c.words.length)).toEqual([1, 1, 1])
  })

  it('draws audio and chat tracks and snaps the clip start to a word boundary (Shift = free)', async () => {
    await ready()
    await waitFor(() => expect(getTracks).toHaveBeenCalled())
    const [, from, to] = getTracks.mock.calls[0]
    expect(from).toBeLessThanOrEqual(92) // the visible window (clip ± 8 s) plus a margin
    expect(to).toBeGreaterThanOrEqual(128)
    await waitFor(() => expect(screen.getByTestId('canvas-wave')).toBeTruthy())
    expect(screen.getByTestId('canvas-chat')).toBeTruthy()

    const handle = screen.getByRole('slider', { name: 'Начало клипа' })
    const pps = (800 - 84) / 36 // default width, window 92..128 s
    const dragTo = (seconds: number, shiftKey: boolean) => {
      fireEvent.pointerDown(handle, { clientX: 0 })
      window.dispatchEvent(new MouseEvent('pointermove', { clientX: seconds * pps, shiftKey }))
      window.dispatchEvent(new MouseEvent('pointerup'))
    }
    dragTo(0.9, false) // 100.9 s is inside the word 100.6-101.3
    await waitFor(() => expect(useEditorStore.getState().doc?.start).toBe(100.6))
    dragTo(0.3, true)
    await waitFor(() => expect(useEditorStore.getState().doc?.start).toBeCloseTo(100.9, 1))
  })

  it('gainAt follows the engine envelope linearly', () => {
    const env = [{ t: 0, g: 1 }, { t: 1, g: 0.2 }, { t: 3, g: 0.2 }, { t: 4, g: 1 }]
    expect(gainAt([], 5)).toBe(1)
    expect(gainAt(env, 0.5)).toBeCloseTo(0.6)
    expect(gainAt(env, 2)).toBeCloseTo(0.2)
    expect(gainAt(env, 3.5)).toBeCloseTo(0.6)
    expect(gainAt(env, 9)).toBe(1)
  })

  it('adds background music, ducks the preview by the engine envelope, applies it to all clips', async () => {
    const env = [{ t: 0, g: 1 }, { t: 0.85, g: 1 }, { t: 1, g: 0.25 }, { t: 4, g: 0.25 }, { t: 4.4, g: 1 }, { t: 20, g: 1 }]
    putEdit.mockImplementation(async (_p: string, _m: string, body: { edit: ClipEdit; start: number; end: number }) =>
      view(body.edit, { start: body.start, end: body.end, music_envelope: body.edit.music ? env : [], music_length: 180 }))
    const client = useEngineStore.getState().client as unknown as Record<string, ReturnType<typeof vi.fn>>
    client.uploadMusic = vi.fn(async () => ({ asset: 'music-1.mp3', duration: 180 }))
    client.applyClipMusicToAll = vi.fn(async () => view())
    ;(window as unknown as { streamcut: unknown }).streamcut = { pickAssetFile: vi.fn(async () => 'C:/song.mp3'), log: vi.fn() }
    await ready()
    fireEvent.click(screen.getByRole('button', { name: 'Добавить трек' }))
    await waitFor(() => expect(client.uploadMusic).toHaveBeenCalledWith(expect.any(String), 'C:/song.mp3'))
    await save()
    await waitFor(() => expect(putEdit).toHaveBeenCalled())
    expect(putEdit.mock.calls.at(-1)![2].edit.music).toEqual({ asset: 'music-1.mp3', volume: 0.25, duck_db: -12, offset: 0 })
    const audio = (await screen.findByTestId('editor-music')) as HTMLAudioElement
    expect(audio.getAttribute('src')).toMatch(/^streamcut-media:\/\/project\/.+\/music\/music-1\.mp3$/)
    await waitFor(() => expect(screen.getByTestId('music-track').textContent).toContain('3:00'))
    act(() => useEditorStore.getState().setT(2))
    expect(audio.volume).toBeCloseTo(0.25 * 0.25) // ducked under speech, as in the export
    act(() => useEditorStore.getState().setT(10))
    expect(audio.volume).toBeCloseTo(0.25)
    fireEvent.change(screen.getByLabelText('Громкость'), { target: { value: '0.5' } })
    expect(audio.volume).toBeCloseTo(0.5) // live, before the save
    fireEvent.click(screen.getByRole('button', { name: 'Применить ко всем клипам' }))
    await waitFor(() => expect(screen.getByTestId('music-applied')).toBeTruthy())
    expect(client.applyClipMusicToAll).toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Убрать' }))
    expect(screen.queryByTestId('editor-music')).toBeNull()
  })

  it('full style overrides, two lines, save and delete a preset of my own', async () => {
    const client = useEngineStore.getState().client as unknown as Record<string, ReturnType<typeof vi.fn>>
    client.listFonts = vi.fn(async () => [{ name: 'Inter ExtraBold', file: 'Inter-ExtraBold.ttf' }, { name: 'Rubik Bold', file: 'Rubik-Bold.ttf' }])
    const mine = { ...STYLE, id: 'user-1', name: 'Мой', font: 'Rubik Bold', user: true }
    client.createSubtitlePreset = vi.fn(async () => mine)
    client.deleteSubtitlePreset = vi.fn(async () => [STYLE])
    await ready()
    await waitFor(() => expect(screen.getByRole('option', { name: 'Rubik Bold' })).toBeTruthy())
    fireEvent.change(screen.getByLabelText('Шрифт'), { target: { value: 'Rubik Bold' } })
    fireEvent.change(screen.getByLabelText('Обводка'), { target: { value: '4' } })
    fireEvent.change(screen.getByLabelText('Анимация'), { target: { value: 'bounce' } })
    fireEvent.click(screen.getByRole('radio', { name: '5' }))
    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Строк' })).getByRole('radio', { name: '2' }))
    await save()
    await waitFor(() => expect(putEdit).toHaveBeenCalled())
    expect(putEdit.mock.calls.at(-1)![2].edit.style).toEqual({
      font: 'Rubik Bold', bold: false, outline: 4, animation: 'bounce', words_per_line: 5, max_lines: 2,
    })

    fireEvent.click(screen.getByRole('button', { name: 'Сохранить как пресет' }))
    fireEvent.change(screen.getByLabelText('Название пресета'), { target: { value: 'Мой' } })
    fireEvent.click(screen.getByRole('button', { name: 'Сохранить' }))
    await waitFor(() => expect(screen.getByTestId('my-presets')).toBeTruthy())
    expect(client.createSubtitlePreset).toHaveBeenCalledWith(expect.objectContaining({ name: 'Мой', base: 'classic' }))
    expect(useEditorStore.getState().doc!.edit.style_id).toBe('user-1') // the clip switches to the new preset
    expect(useEditorStore.getState().doc!.edit.style).toEqual({})

    fireEvent.click(screen.getByRole('button', { name: 'Удалить пресет «Мой»' }))
    await waitFor(() => expect(screen.queryByTestId('my-presets')).toBeNull())
    expect(useEditorStore.getState().doc!.edit.style_id).toBeNull()
  })

  it('emoji by meaning: toggle, per-line choice and the preview layer from the engine', async () => {
    const ev = { start: 1, end: 2, emoji: '😂', file: '1f602.png', x: 50, y: 40, size: 7.5 }
    putEdit.mockImplementation(async (_p: string, _m: string, body: { edit: ClipEdit; start: number; end: number }) =>
      view(body.edit, { start: body.start, end: body.end, emoji_events: body.edit.emoji_auto ? [ev] : [] }))
    const client = useEngineStore.getState().client as unknown as Record<string, unknown>
    client.listEmoji = vi.fn(async () => [{ emoji: '😂', file: '1f602.png' }, { emoji: '🔥', file: '1f525.png' }])
    client.emojiUrl = (file: string) => `http://x/emoji/${file}`
    await ready()
    expect(screen.queryByLabelText('Эмодзи реплики 1')).toBeNull()
    fireEvent.click(screen.getByTestId('emoji-auto'))
    await save()
    await waitFor(() => expect(putEdit).toHaveBeenCalled())
    expect(putEdit.mock.calls.at(-1)![2].edit.emoji_auto).toBe(true)
    act(() => useEditorStore.getState().setT(1.5))
    const img = (await screen.findByTestId('editor-emoji')) as HTMLImageElement
    expect(img.getAttribute('src')).toBe('http://x/emoji/1f602.png')
    act(() => useEditorStore.getState().setT(5))
    expect(screen.queryByTestId('editor-emoji')).toBeNull()

    await waitFor(() => expect(screen.getAllByRole('option', { name: '🔥' }).length).toBeGreaterThan(0))
    fireEvent.change(screen.getByLabelText('Эмодзи реплики 2'), { target: { value: '🔥' } })
    fireEvent.change(screen.getByLabelText('Эмодзи реплики 1'), { target: { value: '' } })
    await save()
    await waitFor(() => expect(putEdit.mock.calls.at(-1)![2].edit.cues).toBeTruthy())
    const cues = putEdit.mock.calls.at(-1)![2].edit.cues as { emoji: string | null }[]
    expect(cues.map((c) => c.emoji)).toEqual(['', '🔥']) // "" = no emoji even with the auto mode on
  })
})
