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
    },
    crop: {
      source: 'face', confidence: 0.91, face: { x: 0.1, y: 0.4, w: 0.1, h: 0.15 }, facecam: null,
      points: [{ t: 0, cx: 0.15, cy: 0.475 }], keyframes: 30, frames_with_face: 28,
    },
    source_width: 1280, source_height: 720, warnings: [], zones: [...ZONES], zones_approximate: false,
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

  it('asks to pick moments first when nothing is selected', () => {
    useMomentsStore.setState({ moments: [moment('a', 1, false)] })
    render(<CompositionScreen />)
    expect(screen.getByText(/Пока нет отобранных клипов/)).toBeTruthy()
  })
})
