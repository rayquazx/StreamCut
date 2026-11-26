// Composition geometry for the canvas (mirrors engine/composition: % storage, px display).
import type { ClipCompositionView, OverlayBox, SafeZone } from '@streamcut/shared'

export type OverlayName = 'subtitles' | 'banner'
export type Side = 'top' | 'bottom' | 'right'

export interface Rect {
  x: number
  y: number
  w: number
  h: number
}

/** Overlay box (% of frame) -> px rect. h = 0 means "height from the asset aspect" (w / h). */
export function boxToPx(box: OverlayBox, frameW: number, frameH: number, aspect?: number | null): Rect {
  const w = (box.w / 100) * frameW
  const h = box.h > 0 ? (box.h / 100) * frameH : aspect ? w / aspect : w / 4
  return { x: (box.x / 100) * frameW, y: (box.y / 100) * frameH, w, h }
}

/** Move a box so that its top-left is at px (x, y); stores percentages. */
export function moveBox(box: OverlayBox, x: number, y: number, frameW: number, frameH: number): OverlayBox {
  return { ...box, x: round2((x / frameW) * 100), y: round2((y / frameH) * 100) }
}

const round2 = (v: number) => Math.round(v * 100) / 100

/** Same rules as engine safezones.check: one entry per side the overlay enters. */
export function zonesHit(rect: Rect, zones: SafeZone[], frameW: number, frameH: number): Side[] {
  const size = Object.fromEntries(zones.map((z) => [z.side, z.px])) as Record<Side, number>
  const hits: Side[] = []
  if (rect.y < size.top) hits.push('top')
  if (rect.y + rect.h > frameH - size.bottom) hits.push('bottom')
  if (rect.x + rect.w > frameW - size.right && rect.y + rect.h > size.top && rect.y < frameH - size.bottom) hits.push('right')
  return hits
}

export type Align = 'left' | 'hcenter' | 'right' | 'top' | 'vcenter' | 'bottom'

/** Align inside the frame; with zones, align inside the safe area (where the overlay stays readable). */
export function align(rect: Rect, how: Align, frameW: number, frameH: number, zones?: SafeZone[]): { x: number; y: number } {
  const z = Object.fromEntries((zones ?? []).map((s) => [s.side, s.px])) as Partial<Record<Side, number>>
  const left = 0
  const right = frameW - (z.right ?? 0)
  const top = z.top ?? 0
  const bottom = frameH - (z.bottom ?? 0)
  let { x, y } = rect
  if (how === 'left') x = left
  if (how === 'hcenter') x = (left + right - rect.w) / 2
  if (how === 'right') x = right - rect.w
  if (how === 'top') y = top
  if (how === 'vcenter') y = (top + bottom - rect.h) / 2
  if (how === 'bottom') y = bottom - rect.h
  return { x: Math.round(x), y: Math.round(y) }
}

export interface Margins {
  top: number
  bottom: number
  left: number
  right: number
}

export function margins(rect: Rect, frameW: number, frameH: number): Margins {
  return {
    top: Math.round(rect.y),
    left: Math.round(rect.x),
    bottom: Math.round(frameH - rect.y - rect.h),
    right: Math.round(frameW - rect.x - rect.w),
  }
}

/** New top-left after editing one margin. */
export function fromMargin(rect: Rect, side: keyof Margins, value: number, frameW: number, frameH: number): { x: number; y: number } {
  if (side === 'top') return { x: rect.x, y: value }
  if (side === 'left') return { x: value, y: rect.y }
  if (side === 'bottom') return { x: rect.x, y: frameH - rect.h - value }
  return { x: frameW - rect.w - value, y: rect.y }
}

/** Where the followed face appears in the output frame (clean layout, crop fill), or null. */
export function faceInFrame(view: ClipCompositionView, t: number): Rect | null {
  const face = view.crop?.face
  if (!face || view.crop?.source !== 'face' || view.layout !== 'clean' || view.clip.fill !== 'crop') return null
  const { source_width: sw, source_height: sh } = view
  const W = view.frame.width
  const H = view.frame.height
  const aspect = W / H
  const [cw, ch] = sw / sh > aspect ? [sh * aspect, sh] : [sw, sw / aspect]
  const pts = view.crop!.points
  let cx = pts[0]?.cx ?? 0.5
  let cy = pts[0]?.cy ?? 0.5
  if (view.clip.crop_mode === 'face') {
    for (let i = 0; i < pts.length - 1; i++) {
      if (t >= pts[i].t && t <= pts[i + 1].t) {
        const k = (t - pts[i].t) / Math.max(pts[i + 1].t - pts[i].t, 1e-6)
        cx = pts[i].cx + k * (pts[i + 1].cx - pts[i].cx)
        cy = pts[i].cy + k * (pts[i + 1].cy - pts[i].cy)
      }
    }
    if (pts.length && t > pts[pts.length - 1].t) ({ cx, cy } = pts[pts.length - 1])
  } else if (view.clip.crop_mode === 'manual') {
    cx = view.clip.manual_x
    cy = 0.5
  } else {
    cx = cy = 0.5
  }
  const left = Math.min(Math.max(cx * sw - cw / 2, 0), sw - cw)
  const top = Math.min(Math.max(cy * sh - ch / 2, 0), sh - ch)
  const s = W / cw
  return { x: (face.x * sw - left) * s, y: (face.y * sh - top) * s, w: face.w * sw * s, h: face.h * sh * s }
}
