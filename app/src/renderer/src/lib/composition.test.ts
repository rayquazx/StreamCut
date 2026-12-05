import { describe, expect, it } from 'vitest'
import type { ClipCompositionView, SafeZone } from '@streamcut/shared'
import { align, boxToPx, dragToManual, drawnRegion, faceInFrame, fromMargin, margins, moveBox, wheelZoom, zonesHit } from './composition'

const TIKTOK: SafeZone[] = [
  { side: 'top', px: 240 },
  { side: 'bottom', px: 660 },
  { side: 'right', px: 300 },
]

describe('composition geometry', () => {
  it('keeps relative position when the format changes', () => {
    const box = { enabled: true, x: 30, y: 16, w: 40, h: 0 }
    const a = boxToPx(box, 1080, 1920, 4)
    const b = boxToPx(box, 1080, 1080, 4)
    expect(a.x / 1080).toBeCloseTo(b.x / 1080)
    expect(a.y / 1920).toBeCloseTo(b.y / 1080)
    expect(a).toEqual({ x: 324, y: 307.2, w: 432, h: 108 })
  })

  it('moves a box from px back to %', () => {
    const moved = moveBox({ enabled: true, x: 0, y: 0, w: 40, h: 0 }, 540, 960, 1080, 1920)
    expect([moved.x, moved.y]).toEqual([50, 50])
  })

  it('flags the same zones as the engine', () => {
    expect(zonesHit({ x: 108, y: 1632, w: 432, h: 108 }, TIKTOK, 1080, 1920)).toEqual(['bottom'])
    expect(zonesHit({ x: 864, y: 768, w: 194, h: 97 }, TIKTOK, 1080, 1920)).toEqual(['right'])
    expect(zonesHit({ x: 86, y: 998, w: 691, h: 173 }, TIKTOK, 1080, 1920)).toEqual([])
    expect(zonesHit({ x: 100, y: 100, w: 200, h: 50 }, TIKTOK, 1080, 1920)).toEqual(['top'])
  })

  it('aligns inside the safe area', () => {
    const r = { x: 0, y: 0, w: 400, h: 100 }
    expect(align(r, 'hcenter', 1080, 1920, TIKTOK).x).toBe(190) // (0 + 780 - 400) / 2
    expect(align(r, 'right', 1080, 1920, TIKTOK).x).toBe(380)
    expect(align(r, 'bottom', 1080, 1920, TIKTOK).y).toBe(1160)
    expect(align(r, 'top', 1080, 1920).y).toBe(0)
  })

  it('edits margins in both directions', () => {
    const r = { x: 100, y: 200, w: 400, h: 100 }
    expect(margins(r, 1080, 1920)).toEqual({ top: 200, left: 100, bottom: 1620, right: 580 })
    expect(fromMargin(r, 'bottom', 700, 1080, 1920)).toEqual({ x: 100, y: 1120 })
    expect(fromMargin(r, 'right', 80, 1080, 1920)).toEqual({ x: 600, y: 200 })
  })

  // what the engine returns for 1280x720 -> 1080x1920 (crop window 406x720, clamped at the left edge)
  const GEOMETRY = {
    source_width: 1280, source_height: 720,
    main: { kind: 'crop', box: { x: 0, y: 0, w: 1080, h: 1920 }, fg: { x: 0, y: 0, w: 1080, h: 1920 },
      window_w: 406 / 1280, window_h: 1, points: [{ t: 0, x: 0, y: 0 }], upscale: 2.667 },
  }
  const VIEW = {
    layout: 'clean', frame: { preset: '9:16', width: 1080, height: 1920 }, source_width: 1280, source_height: 720,
    clip: { fill: 'crop', crop_mode: 'manual', manual_x: 0.5, manual_y: 0.5, zoom: 1 },
    crop: { source: 'face', face: { x: 0.1, y: 0.4, w: 0.1, h: 0.15 }, points: [{ t: 0, cx: 0.15, cy: 0.475 }] },
    geometry: GEOMETRY,
  } as unknown as ClipCompositionView

  it('places the followed face with the engine geometry (no own crop math)', () => {
    const f = faceInFrame(VIEW, 3)!
    expect(f.x).toBeCloseTo(0.1 * 1280 * (1080 / 406), 1) // source px -> output px through the 406-px window
    expect(f.w).toBeCloseTo(0.1 * 1280 * (1080 / 406), 1)
    expect(f.y).toBeCloseTo(0.4 * 1920, 1)
    expect(faceInFrame({ ...VIEW, layout: 'pip' } as ClipCompositionView, 3)).toBeNull()
    expect(faceInFrame({ ...VIEW, geometry: null } as unknown as ClipCompositionView, 3)).toBeNull()
  })

  it('turns a drag of the picture into the manual crop centre', () => {
    // dragging the picture 1080 px to the right shows one window-width more of the left side
    expect(dragToManual(VIEW, 1080, 0).manual_x).toBeCloseTo(0.5 - 406 / 1280, 4)
    expect(dragToManual(VIEW, -100000, 0).manual_x).toBe(1) // clamped
    expect(dragToManual(VIEW, 0, 500).manual_y).toBeCloseTo(0.5 - 500 / 1920, 4)
  })

  it('zooms with the wheel within 100-300 %', () => {
    expect(wheelZoom(1, -100)).toBe(1.1)
    expect(wheelZoom(1, 100)).toBe(1)
    expect(wheelZoom(2.9, -100)).toBe(3)
  })

  it('turns a drawn rectangle into a webcam region (any direction, inside, not tiny)', () => {
    expect(drawnRegion(200, 150, 100, 50, 1000, 500)).toEqual({ x: 0.1, y: 0.1, w: expect.closeTo(0.1, 5), h: expect.closeTo(0.2, 5) })
    expect(drawnRegion(950, 450, 1200, 700, 1000, 500)).toEqual({ x: 0.95, y: 0.9, w: expect.closeTo(0.05, 5), h: expect.closeTo(0.1, 5) })
    expect(drawnRegion(10, 10, 15, 15, 1000, 500)).toBeNull()
  })
})
