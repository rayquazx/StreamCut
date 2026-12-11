import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { ClipCompositionView, Moment } from '@streamcut/shared'
import type { EngineClient } from '../../api/engineClient'
import { SAVE_DELAY_MS, selectedClips, useCompositionStore } from '../../store/composition'
import { useEngineStore } from '../../store/engine'
import { useMomentsStore } from '../../store/moments'
import { useNavigation } from '../../store/navigation'
import { useProjectStore } from '../../store/project'
import { makeProject } from '../../test/fixtures'
import { CompositionScreen } from './CompositionScreen'

const ZONES = [
  { side: 'top', px: 240 },
  { side: 'bottom', px: 660 },
  { side: 'right', px: 300 },
] as const

function view(patch: Partial<ClipCompositionView> = {}): ClipCompositionView {
  const batch = {
    format: { preset: '9:16', width: 1080, height: 1920 }, layout: 'clean', background_id: 'blur', banner_asset: 'banner-1.png',
    banner_enabled: true, subtitles_enabled: true, safe_platform: 'tiktok', show_safe_zones: true,
  } as const
  return {
    moment_id: 'funny-100', start: 90, end: 120, batch, frame: batch.format, layout: 'clean',
    clip: {
      layout: null, fill: 'crop', crop_mode: 'face', manual_x: 0.5,
      split: { ratio: 0.5, face_on_top: false }, pip: { corner: 'br', size: 32, margin: 4 },
      second: { kind: 'facecam', file_path: null, region: null },
      subtitles: { enabled: true, x: 8, y: 52, w: 64, h: 9 }, banner: { enabled: true, x: 30, y: 16, w: 40, h: 0 }, banner_asset: null,
      hook: { enabled: true, x: 8, y: 30, w: 84, h: 0 }, watermark: { enabled: true, x: 78, y: 14, w: 16, h: 0 },
    },
    crop: {
      source: 'face', confidence: 0.91, face: { x: 0.1, y: 0.4, w: 0.1, h: 0.15 }, facecam: null,
      points: [{ t: 0, cx: 0.15, cy: 0.475 }], keyframes: 30, frames_with_face: 28,
    },
    source_width: 1280, source_height: 720, warnings: [], zones: [...ZONES], zones_approximate: false, notices: [],
    geometry: {
      source_width: 1280, source_height: 720,
      main: { kind: 'crop', box: { x: 0, y: 0, w: 1080, h: 1920 }, fg: { x: 0, y: 0, w: 1080, h: 1920 },
        window_w: 406 / 1280, window_h: 1, points: [{ t: 0, x: 0, y: 0 }], upscale: 2.667 },
    },
    ...patch,
  } as ClipCompositionView
}

const moment = (id: string, start: number, selected = true) =>
  ({ id, start, end: start + 30, selected, title: `«${id}»`, category: 'funny', score: 50 }) as unknown as Moment

describe('CompositionScreen', () => {
  let putClip: ReturnType<typeof vi.fn>
  let putBatch: ReturnType<typeof vi.fn>
  let getClip: ReturnType<typeof vi.fn>

  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    putClip = vi.fn(async (_p: string, mid: string, clip: ClipCompositionView['clip']) => view({ moment_id: mid, clip }))
    putBatch = vi.fn(async (_p: string, b: ClipCompositionView['batch']) => b)
    getClip = vi.fn(async (_p: string, mid: string) => view({ moment_id: mid }))
    useProjectStore.setState({ current: makeProject({ status: 'ready' }) })
    useMomentsStore.setState({ moments: [moment('rage-300', 300), moment('funny-100', 100), moment('sad-500', 500, false)] })
    useNavigation.setState({ screen: 'composition' })
    useCompositionStore.setState({ projectId: null, momentId: null, view: null, error: null, overlay: 'subtitles', t: 0 })
    useEngineStore.setState({
      client: {
        getClipComposition: getClip, putClipComposition: putClip, putComposition: putBatch, listBackgrounds: async () => [
          { id: 'blur', name: 'Размытый клип', category: 'blur', kind: 'blur', builtin: true },
          { id: 'grad-purple', name: 'Фиолетовый градиент', category: 'abstract', kind: 'lavfi', builtin: true },
        ],
        clipPreviewUrl: () => 'http://x/preview', assetUrl: () => 'http://x/banner.png', backgroundThumbUrl: () => 'http://x/bg.jpg',
        listFonts: async () => [], getClipSubtitles: async () => '[Script Info]', fontUrl: () => 'http://x/font.ttf',
      } as unknown as EngineClient,
    })
  })
  afterEach(() => vi.useRealTimers())

  it('works on selected moments in timeline order', async () => {
    expect(selectedClips(useMomentsStore.getState().moments).map((m) => m.id)).toEqual(['funny-100', 'rage-300'])
    render(<CompositionScreen />)
    await waitFor(() => expect(screen.getByTestId('canvas')).toBeTruthy())
    expect(getClip).toHaveBeenCalledWith(expect.any(String), 'funny-100')
    expect(screen.getByTestId('clip-switcher').textContent).toContain('Клип 1 из 2')
    expect(screen.getByRole('button', { name: /К монтажу 2 клипов/ })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Следующий клип' }))
    await waitFor(() => expect(getClip).toHaveBeenLastCalledWith(expect.any(String), 'rage-300'))
  })

  it('shows the face box with detector confidence and dashed safe zones', async () => {
    render(<CompositionScreen />)
    await waitFor(() => expect(screen.getByTestId('canvas')).toBeTruthy())
    expect(screen.getByTestId('canvas').textContent).toContain('лицо 0,91')
    expect(screen.getByTestId('safe-zones')).toBeTruthy()
  })

  it('syncs X/Y fields with dragging, both ways', async () => {
    render(<CompositionScreen />)
    await waitFor(() => expect(screen.getByTestId('overlay-subtitles')).toBeTruthy())
    const x = screen.getByLabelText('X, px') as HTMLInputElement
    expect(x.value).toBe('86') // 8 % of 1080
    // field -> canvas
    fireEvent.change(x, { target: { value: '200' } })
    expect(useCompositionStore.getState().view!.clip.subtitles!.x).toBeCloseTo((200 / 1080) * 100, 1)
    // canvas -> field: drag by 31.25 screen px = 100 frame px at scale 600/1920
    const box = screen.getByTestId('overlay-subtitles')
    fireEvent.pointerDown(box, { clientX: 100, clientY: 100 })
    act(() => {
      window.dispatchEvent(new MouseEvent('pointermove', { clientX: 131.25, clientY: 100 }))
      window.dispatchEvent(new MouseEvent('pointerup'))
    })
    expect((screen.getByLabelText('X, px') as HTMLInputElement).value).toBe('300')
    expect(screen.getByTestId('coords').textContent).toContain('X 300')
    await act(async () => void vi.advanceTimersByTime(SAVE_DELAY_MS + 10))
    await waitFor(() => expect(putClip).toHaveBeenCalledTimes(1)) // debounced: one save for the whole gesture
  })

  it('warns in yellow when the banner enters the button zone', async () => {
    render(<CompositionScreen />)
    await waitFor(() => expect(screen.getByTestId('canvas')).toBeTruthy())
    expect(screen.queryByTestId('banner-warning')).toBeNull()
    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Что двигаем' })).getByRole('radio', { name: 'Баннер' }))
    fireEvent.click(screen.getByRole('button', { name: 'Вниз' })) // align to the bottom of the safe area: still OK
    expect(screen.queryByTestId('banner-warning')).toBeNull()
    fireEvent.change(screen.getByLabelText('Снизу'), { target: { value: '100' } }) // 100 px from the bottom
    expect(screen.getByTestId('banner-warning').textContent).toContain('TikTok')
    expect(screen.getByTestId('banner-warning').textContent).toContain('низ')
  })

  it('switches format and layout for the batch', async () => {
    render(<CompositionScreen />)
    await waitFor(() => expect(screen.getByTestId('canvas')).toBeTruthy())
    const canvas = screen.getByTestId('canvas')
    expect(canvas.style.height).toBe('600px')
    fireEvent.click(screen.getByRole('radio', { name: /1:1/ }))
    expect(screen.getByTestId('canvas').style.height).toBe('560px') // width-bound square
    fireEvent.click(screen.getByRole('radio', { name: /Два видео/ }))
    expect(screen.getByText(/Верх 50 % \/ низ 50 %/)).toBeTruthy()
    // position stays relative: subtitles X is still 8 % of the width
    expect((screen.getByLabelText('X, px') as HTMLInputElement).value).toBe('86')
    await act(async () => void vi.advanceTimersByTime(SAVE_DELAY_MS + 10))
    await waitFor(() => expect(putBatch).toHaveBeenCalledTimes(1))
    expect(putBatch.mock.calls[0][1]).toMatchObject({ format: { preset: '1:1', width: 1080, height: 1080 }, layout: 'split' })
  })

  it('requests a new preview frame only after the engine saved the change', async () => {
    const client = useEngineStore.getState().client!
    useEngineStore.setState({ client: { ...client, clipPreviewUrl: (_p: string, _m: string, _t: number, v: string) => `http://x/preview?v=${v}` } as EngineClient })
    render(<CompositionScreen />)
    await waitFor(() => expect(screen.getByTestId('canvas')).toBeTruthy())
    const src = () => screen.getByTestId('canvas').querySelector('img')!.getAttribute('src')
    const before = src()
    fireEvent.click(screen.getByRole('radio', { name: 'Центр' }))
    expect(useCompositionStore.getState().view!.clip.crop_mode).toBe('center') // the UI reacts at once…
    expect(src()).toBe(before) // …but the frame would still be rendered from the old settings
    await act(async () => void vi.advanceTimersByTime(SAVE_DELAY_MS + 10))
    await waitFor(() => expect(putClip).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(src()).not.toBe(before))
  })

  describe('«Весь экран»', () => {
    const fitView = (mid = 'funny-100') => view({
      moment_id: mid, auto_overlays: ['subtitles', 'hook'], fill_from_batch: true,
      batch: { ...view().batch, fill: 'fit', bg_blur: 50, bg_dim: 15, background_color: '#000000' },
      clip: { ...view().clip, fill: 'fit', fit_y: 0.5, fit_zoom: 1, subtitles: { enabled: true, x: 8, y: 68, w: 64, h: 9 } },
    } as Partial<ClipCompositionView>)

    beforeEach(() => {
      getClip.mockImplementation(async (_p: string, mid: string) => fitView(mid))
      // like the engine: null overlays are placed automatically, a null fill is the batch one
      putClip.mockImplementation(async (_p: string, mid: string, clip: ClipCompositionView['clip']) => {
        const base = fitView(mid)
        return {
          ...base,
          clip: { ...clip, fill: clip.fill ?? 'fit', subtitles: clip.subtitles ?? base.clip.subtitles, hook: clip.hook ?? base.clip.hook },
          auto_overlays: (['subtitles', 'hook'] as const).filter((n) => clip[n] == null),
          fill_from_batch: clip.fill == null,
        }
      })
    })

    it('is the selected layout; moving the video keeps the automatic overlays and the batch fill', async () => {
      render(<CompositionScreen />)
      await waitFor(() => expect(screen.getByTestId('fit-controls')).toBeTruthy())
      expect(screen.getByRole('radio', { name: 'Весь экран' }).getAttribute('aria-checked')).toBe('true')
      fireEvent.click(screen.getByRole('radio', { name: 'Чуть выше' }))
      await act(async () => void vi.advanceTimersByTime(SAVE_DELAY_MS + 10))
      await waitFor(() => expect(putClip).toHaveBeenCalledTimes(1))
      const sent = putClip.mock.calls[0][2]
      expect(sent.fit_y).toBe(0.35)
      expect(sent.subtitles).toBeNull() // the engine places them in the new band
      expect(sent.hook).toBeNull()
      expect(sent.fill).toBeNull()
    })

    it('an overlay moved by hand is kept; «Вернуть авто» gives it back to the engine', async () => {
      render(<CompositionScreen />)
      await waitFor(() => expect(screen.getByTestId('auto-place')).toBeTruthy())
      expect(screen.getByTestId('auto-place').textContent).toMatch(/автоматически/)
      act(() => useCompositionStore.getState().setOverlayBox('subtitles', { enabled: true, x: 8, y: 40, w: 64, h: 9 }))
      await act(async () => void vi.advanceTimersByTime(SAVE_DELAY_MS + 10))
      await waitFor(() => expect(putClip).toHaveBeenCalledTimes(1))
      expect(putClip.mock.calls[0][2].subtitles.y).toBe(40)
      expect(putClip.mock.calls[0][2].hook).toBeNull()
      await waitFor(() => expect(screen.getByRole('button', { name: 'Вернуть авто' })).toBeTruthy())
      fireEvent.click(screen.getByRole('button', { name: 'Вернуть авто' }))
      await waitFor(() => expect(putClip).toHaveBeenCalledTimes(2))
      expect(putClip.mock.calls[1][2].subtitles).toBeNull()
    })

    it('blur strength and darkening change the batch', async () => {
      render(<CompositionScreen />)
      await waitFor(() => expect(screen.getByTestId('blur-controls')).toBeTruthy())
      fireEvent.change(screen.getByLabelText('Сила размытия фона'), { target: { value: '80' } })
      fireEvent.change(screen.getByLabelText('Затемнение фона'), { target: { value: '30' } })
      await act(async () => void vi.advanceTimersByTime(SAVE_DELAY_MS + 10))
      await waitFor(() => expect(putBatch).toHaveBeenCalled())
      const batch = putBatch.mock.calls[putBatch.mock.calls.length - 1][1]
      expect([batch.bg_blur, batch.bg_dim]).toEqual([80, 30])
    })
  })

  describe('removing the banner', () => {
    let remove: ReturnType<typeof vi.fn>
    let restore: ReturnType<typeof vi.fn>
    let deleteLib: ReturnType<typeof vi.fn>
    let libraryList: Array<{ asset: string; width: number; height: number; has_alpha: boolean; uses: number }>
    const snapshot = { batch_asset: 'banner-1.png', clips: {}, trashed: [] }

    beforeEach(() => {
      remove = vi.fn(async (_p: string, mid: string, scope: string) => {
        const v = view({ moment_id: mid })
        if (scope === 'all') v.batch = { ...v.batch, banner_asset: null }
        else v.clip = { ...v.clip, banner_off: true }
        return { view: v, undo: snapshot, unused_files: scope === 'all' ? ['banner-1.png'] : [] }
      })
      restore = vi.fn(async (_p: string, mid: string) => view({ moment_id: mid }))
      libraryList = [{ asset: 'banner-1.png', width: 400, height: 100, has_alpha: true, uses: 1 }]
      deleteLib = vi.fn(async () => [])
      const client = useEngineStore.getState().client!
      useEngineStore.setState({ client: { ...client, removeClipBanner: remove, restoreClipBanner: restore,
        listBanners: vi.fn(async () => libraryList), deleteLibraryBanner: deleteLib, useLibraryBanner: vi.fn(async () => ({})) } as unknown as EngineClient })
      useCompositionStore.setState({ bannerConfirm: false, bannerHistory: { undo: [], redo: [] }, library: [] })
    })

    it('Delete on the selected banner asks «only this clip / all clips», then shows the empty state; Ctrl+Z restores', async () => {
      render(<CompositionScreen />)
      await waitFor(() => expect(screen.getByTestId('overlay-banner')).toBeTruthy())
      fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Что двигаем' })).getByRole('radio', { name: 'Баннер' }))
      fireEvent.keyDown(window, { code: 'Delete', key: 'Delete' })
      const dialog = await screen.findByTestId('banner-confirm')
      expect(dialog.textContent).toContain('Удалить баннер?')
      fireEvent.click(within(dialog).getByRole('button', { name: 'Только из этого клипа' }))
      await waitFor(() => expect(remove).toHaveBeenCalledWith(expect.any(String), 'funny-100', 'clip'))
      await waitFor(() => expect(screen.getByTestId('banner-empty')).toBeTruthy())
      expect(screen.queryByTestId('overlay-banner')).toBeNull() // gone from the preview too
      expect(screen.getByTestId('banner-undo').textContent).toContain('Баннер удалён')
      fireEvent.keyDown(window, { code: 'KeyZ', key: 'z', ctrlKey: true })
      await waitFor(() => expect(restore).toHaveBeenCalledWith(expect.any(String), 'funny-100', snapshot))
      await waitFor(() => expect(screen.getByTestId('overlay-banner')).toBeTruthy())
      // Ctrl+Y removes it again (same scope), Ctrl+Shift+Z after another undo too
      fireEvent.keyDown(window, { code: 'KeyY', key: 'y', ctrlKey: true })
      await waitFor(() => expect(remove).toHaveBeenCalledTimes(2))
      expect(remove).toHaveBeenLastCalledWith(expect.any(String), 'funny-100', 'clip')
      await waitFor(() => expect(screen.getByTestId('banner-empty')).toBeTruthy())
      expect(screen.getByTestId('banner-empty').textContent).toContain('Баннер не добавлен')
      expect(screen.getByRole('switch', { name: 'Баннер' })).toHaveProperty('disabled', true) // nothing to switch on
      fireEvent.keyDown(window, { code: 'KeyZ', key: 'z', ctrlKey: true })
      await waitFor(() => expect(restore).toHaveBeenCalledTimes(2))
      fireEvent.keyDown(window, { code: 'KeyZ', key: 'Z', ctrlKey: true, shiftKey: true })
      await waitFor(() => expect(remove).toHaveBeenCalledTimes(3))
    })

    it('Delete does nothing while typing in a field', async () => {
      render(<CompositionScreen />)
      await waitFor(() => expect(screen.getByTestId('overlay-banner')).toBeTruthy())
      fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Что двигаем' })).getByRole('radio', { name: 'Баннер' }))
      const field = screen.getByLabelText('X, px')
      field.focus()
      fireEvent.keyDown(field, { code: 'Delete', key: 'Delete' })
      expect(screen.queryByTestId('banner-confirm')).toBeNull()
    })

    it('the library deletes only unused files', async () => {
      libraryList = [
        { asset: 'banner-1.png', width: 400, height: 100, has_alpha: true, uses: 1 },
        { asset: 'old.png', width: 400, height: 100, has_alpha: true, uses: 0 },
      ]
      render(<CompositionScreen />)
      const items = await screen.findAllByTestId('library-item')
      expect(items).toHaveLength(2)
      expect(items[0].textContent).toContain('Используется: 1')
      const [usedDelete, unusedDelete] = screen.getAllByTestId('library-delete')
      expect(usedDelete).toHaveProperty('disabled', true)
      fireEvent.click(unusedDelete) // arms it
      expect(deleteLib).not.toHaveBeenCalled()
      expect(unusedDelete.textContent).toContain('Удалить?')
      fireEvent.click(unusedDelete) // confirms
      await waitFor(() => expect(deleteLib).toHaveBeenCalledWith(expect.any(String), 'old.png'))
      expect(deleteLib).toHaveBeenCalledTimes(1)
    })

    it('the trash button and the right-click menu open the same question; Escape cancels', async () => {
      render(<CompositionScreen />)
      await waitFor(() => expect(screen.getByTestId('overlay-banner')).toBeTruthy())
      fireEvent.contextMenu(screen.getByTestId('overlay-banner'), { clientX: 10, clientY: 10 })
      fireEvent.click(within(screen.getByTestId('banner-menu')).getByRole('menuitem', { name: /Удалить баннер/ }))
      expect(screen.getByTestId('banner-confirm')).toBeTruthy()
      fireEvent.keyDown(window, { key: 'Escape' })
      expect(screen.queryByTestId('banner-confirm')).toBeNull()
      expect(remove).not.toHaveBeenCalled()
      fireEvent.click(screen.getByTestId('banner-delete'))
      fireEvent.click(within(screen.getByTestId('banner-confirm')).getByRole('button', { name: 'Из всех клипов' }))
      await waitFor(() => expect(remove).toHaveBeenCalledWith(expect.any(String), 'funny-100', 'all'))
    })

    it('a clip-only banner is removed without the scope question', async () => {
      getClip.mockImplementation(async (_p: string, mid: string) => {
        const v = view({ moment_id: mid })
        return { ...v, batch: { ...v.batch, banner_asset: null }, clip: { ...v.clip, banner_asset: 'own.png' } }
      })
      render(<CompositionScreen />)
      await waitFor(() => expect(screen.getByTestId('overlay-banner')).toBeTruthy())
      fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Что двигаем' })).getByRole('radio', { name: 'Баннер' }))
      fireEvent.click(screen.getByTestId('banner-delete'))
      const dialog = screen.getByTestId('banner-confirm')
      expect(within(dialog).queryByRole('button', { name: 'Из всех клипов' })).toBeNull()
      fireEvent.click(within(dialog).getByRole('button', { name: 'Удалить' }))
      await waitFor(() => expect(remove).toHaveBeenCalledWith(expect.any(String), 'funny-100', 'clip'))
    })
  })

  it('asks to pick moments first when nothing is selected', () => {
    useMomentsStore.setState({ moments: [moment('a', 1, false)] })
    render(<CompositionScreen />)
    expect(screen.getByText(/Пока нет отобранных клипов/)).toBeTruthy()
  })

  it('hook title and progress bar: batch toggles, settings and the hook outline on the canvas', async () => {
    render(<CompositionScreen />)
    await waitFor(() => expect(screen.getByTestId('canvas')).toBeTruthy())
    expect(screen.queryByTestId('overlay-hook')).toBeNull()
    fireEvent.click(screen.getByRole('switch', { name: 'Хук' }))
    expect(screen.getByTestId('overlay-hook')).toBeTruthy()
    fireEvent.click(screen.getByRole('switch', { name: 'Прогресс-бар' }))
    fireEvent.click(within(screen.getByTestId('progress-settings')).getByRole('radio', { name: 'Сверху' }))
    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Что двигаем' })).getByRole('radio', { name: 'Хук' }))
    expect(screen.getByTestId('hook-settings').textContent).toContain('3 с')
    await act(async () => void vi.advanceTimersByTime(SAVE_DELAY_MS + 10))
    await waitFor(() => expect(putBatch).toHaveBeenCalled())
    expect(putBatch.mock.calls.at(-1)![1]).toMatchObject({ hook_enabled: true, progress: { enabled: true, position: 'top' } })
  })

  it('adds a watermark from the empty state', async () => {
    const uploadWatermark = vi.fn(async () => ({ asset: 'watermark-1.png', width: 200, height: 80, has_alpha: true }))
    const c = useEngineStore.getState().client as unknown as Record<string, unknown>
    useEngineStore.setState({ client: { ...c, uploadWatermark } as unknown as EngineClient })
    ;(window as unknown as { streamcut: unknown }).streamcut = { pickAssetFile: vi.fn(async () => 'C:/logo.png'), log: vi.fn() }
    render(<CompositionScreen />)
    await waitFor(() => expect(screen.getByTestId('canvas')).toBeTruthy())
    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Что двигаем' })).getByRole('radio', { name: 'Логотип' }))
    await act(async () => fireEvent.click(within(screen.getByTestId('watermark-empty')).getByRole('button', { name: 'Добавить логотип' })))
    await waitFor(() => expect(uploadWatermark).toHaveBeenCalledWith(expect.any(String), 'C:/logo.png'))
    delete (window as unknown as { streamcut?: unknown }).streamcut
  })
})
