// Canvas helpers. Overlays: % of the frame. Crop / fit geometry comes from the engine (view.geometry,
// engine/composition/geometry.py) — never re-computed here, so the canvas matches the export.
import type { BatchComposition, ClipCompositionView, OverlayBox, ProgressBar, SafeZone, ViewGeometryPart } from '@streamcut/shared'

export type OverlayName = 'subtitles' | 'banner' | 'hook' | 'watermark'

/** Assumed aspect of the hook title box (a line or two of large text): outlines and alignment only. */
export const HOOK_ASPECT = 5

/** The batch progress bar with the engine's defaults filled in (mirror of schemas.ProgressBar). */
export function progressOf(batch: BatchComposition): ProgressBar {
  return { enabled: false, color: '#EC4899', height: 0.8, position: 'bottom', ...batch.progress }
}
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
/** Where a source region is at time t (relative source coords), from the engine's geometry. */
export function windowAt(part: ViewGeometryPart, t: number): Rect {
  const pts = part.points
  let x = pts[0]?.x ?? 0
  let y = pts[0]?.y ?? 0
  for (let i = 0; i < pts.length - 1; i++) {
    if (t >= pts[i].t && t <= pts[i + 1].t) {
      const k = (t - pts[i].t) / Math.max(pts[i + 1].t - pts[i].t, 1e-6)
      x = pts[i].x + k * (pts[i + 1].x - pts[i].x)
      y = pts[i].y + k * (pts[i + 1].y - pts[i].y)
    }
  }
  if (pts.length && t > pts[pts.length - 1].t) ({ x, y } = pts[pts.length - 1])
  return { x, y, w: part.window_w, h: part.window_h }
}

/** A relative source rect -> output px through a view (window -> fg). Uses the engine's geometry only. */
export function sourceToFrame(part: ViewGeometryPart, rect: Rect, t: number): Rect {
  const win = windowAt(part, t)
  const sx = part.fg.w / win.w
  const sy = part.fg.h / win.h
  return { x: part.fg.x + (rect.x - win.x) * sx, y: part.fg.y + (rect.y - win.y) * sy, w: rect.w * sx, h: rect.h * sy }
}

/** The followed face in output px (main view, clean layout), or null. */
export function faceInFrame(view: ClipCompositionView, t: number): Rect | null {
  const face = view.crop?.face
  const main = view.geometry?.main
  if (!face || !main || view.crop?.source !== 'face' || view.layout !== 'clean') return null
  return sourceToFrame(main, face, t)
}

/** Dragging the video by (dx, dy) output px in manual crop: the new crop centre (relative, clamped). */
export function dragToManual(view: ClipCompositionView, dx: number, dy: number): { manual_x: number; manual_y: number } {
  const main = view.geometry?.main
  const clamp = (v: number) => Math.min(Math.max(v, 0), 1)
  if (!main) return { manual_x: view.clip.manual_x, manual_y: view.clip.manual_y ?? 0.5 }
  // moving the picture right shows what was left of it: the window moves the other way
  return {
    manual_x: clamp(view.clip.manual_x - (dx / main.fg.w) * main.window_w),
    manual_y: clamp((view.clip.manual_y ?? 0.5) - (dy / main.fg.h) * main.window_h),
  }
}

/** Mouse wheel over the preview: manual zoom 1..3 (wheel up = closer). */
export function wheelZoom(zoom: number, deltaY: number): number {
  return Math.round(Math.min(Math.max(zoom * (deltaY < 0 ? 1.1 : 1 / 1.1), 1), 3) * 100) / 100
}

/** Webcam rectangle drawn on the source frame (px of the shown image) -> relative region, min size, inside. */
export function drawnRegion(x0: number, y0: number, x1: number, y1: number, w: number, h: number): Rect | null {
  const left = Math.max(0, Math.min(x0, x1)) / w
  const top = Math.max(0, Math.min(y0, y1)) / h
  const right = Math.min(w, Math.max(x0, x1)) / w
  const bottom = Math.min(h, Math.max(y0, y1)) / h
  if (right - left < 0.03 || bottom - top < 0.03) return null
  return { x: left, y: top, w: right - left, h: bottom - top }
}

/** The banner file this clip really shows (removed for the clip -> none; own -> batch). Mirrors CompositionService.banner_name. */
export function bannerAssetOf(view: ClipCompositionView): string | null {
  if (view.clip.banner_off) return null
  return view.clip.banner_asset ?? view.batch.banner_asset ?? null
}

/** The clip's banner comes from the batch, i.e. it is in every clip: removing asks «only this clip / all clips». */
export function bannerIsShared(view: ClipCompositionView): boolean {
  return !view.clip.banner_off && !view.clip.banner_asset && Boolean(view.batch.banner_asset)
}
