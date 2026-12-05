import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { drawnRegion, wheelZoom, windowAt, type Rect } from '../../lib/composition'
import { useCompositionStore } from '../../store/composition'
import { useEngineStore } from '../../store/engine'

const MAX_W = 560
const MAX_H = 600

/** The original frame (display proportions) with the engine's crop window on top.
 * crop mode: drag the window / wheel to zoom (switches to manual). webcam mode: draw the webcam rectangle. */
export function SourceFrame() {
  const { t } = useTranslation()
  const { view, projectId, t: time, sourceMode, updateClip } = useCompositionStore()
  const client = useEngineStore((s) => s.client)
  const boxRef = useRef<HTMLDivElement>(null)
  const [drag, setDrag] = useState<{ dx: number; dy: number } | null>(null)
  const [drawing, setDrawing] = useState<{ x0: number; y0: number; x1: number; y1: number } | null>(null)

  const geom = view?.geometry
  const sw = geom?.source_width ?? view?.source_width ?? 1920
  const sh = geom?.source_height ?? view?.source_height ?? 1080
  const scale = Math.min(MAX_W / sw, MAX_H / sh)
  const w = sw * scale
  const h = sh * scale
  const cropMovable = sourceMode === 'crop' && view?.clip.fill !== 'fit'

  // wheel = zoom of the manual crop (native listener: React's onWheel is passive and would scroll the page)
  useEffect(() => {
    const el = boxRef.current
    if (!el || !cropMovable || !view) return
    const onWheel = (e: WheelEvent) => {
      e.preventDefault()
      const zoom = wheelZoom(view.clip.crop_mode === 'manual' ? (view.clip.zoom ?? 1) : 1, e.deltaY)
      const win = geom ? windowAt(geom.main, time) : null
      updateClip({ crop_mode: 'manual', zoom, ...(win && view.clip.crop_mode !== 'manual'
        ? { manual_x: win.x + win.w / 2, manual_y: win.y + win.h / 2 } : {}) })
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [cropMovable, view, geom, time, updateClip])

  if (!view || !projectId || !geom) return null
  const win = windowAt(geom.main, time)
  const px = (r: Rect) => ({ left: r.x * w, top: r.y * h, width: r.w * w, height: r.h * h })
  const shown = drag ? { ...win, x: win.x + drag.dx / w, y: win.y + drag.dy / h } : win
  const face = geom.face ? windowAt(geom.face, time) : null

  function local(e: { clientX: number; clientY: number }) {
    const r = boxRef.current!.getBoundingClientRect()
    return { x: e.clientX - r.left, y: e.clientY - r.top }
  }

  function startMove(e: ReactPointerEvent<HTMLDivElement>) {
    if (!cropMovable) return
    e.preventDefault()
    e.stopPropagation()
    const start = { x: e.clientX, y: e.clientY }
    let last = { dx: 0, dy: 0 }
    const move = (ev: PointerEvent) => {
      // keep the window inside the frame while dragging
      const dx = Math.min(Math.max(ev.clientX - start.x, -win.x * w), (1 - win.x - win.w) * w)
      const dy = Math.min(Math.max(ev.clientY - start.y, -win.y * h), (1 - win.y - win.h) * h)
      last = { dx, dy }
      setDrag(last)
    }
    const up = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      setDrag(null)
      const cx = win.x + last.dx / w + win.w / 2
      const cy = win.y + last.dy / h + win.h / 2
      updateClip({ crop_mode: 'manual', manual_x: Math.min(Math.max(cx, 0), 1), manual_y: Math.min(Math.max(cy, 0), 1),
        ...(view!.clip.crop_mode !== 'manual' ? { zoom: 1 } : {}) })
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }

  function startDraw(e: ReactPointerEvent<HTMLDivElement>) {
    if (sourceMode !== 'webcam') return
    e.preventDefault()
    const p0 = local(e)
    let cur = { x0: p0.x, y0: p0.y, x1: p0.x, y1: p0.y }
    setDrawing(cur)
    const move = (ev: PointerEvent) => {
      const p = local(ev)
      cur = { ...cur, x1: p.x, y1: p.y }
      setDrawing(cur)
    }
    const up = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      setDrawing(null)
      const region = drawnRegion(cur.x0, cur.y0, cur.x1, cur.y1, w, h)
      if (region) updateClip({ second: { ...view!.clip.second, kind: 'facecam', region } })
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }

  return (
    <div className="flex flex-col items-center gap-2">
      <div ref={boxRef} data-testid="source-frame" onPointerDown={startDraw}
        className={'relative select-none overflow-hidden rounded-xl bg-black ' + (sourceMode === 'webcam' ? 'cursor-crosshair' : '')}
        style={{ width: w, height: h }}>
        {client && (
          <img src={client.clipSourceFrameUrl(projectId, view.moment_id, time)} alt="" draggable={false} className="absolute inset-0 size-full" />
        )}
        {/* the area that goes into the frame; everything else dimmed */}
        <div data-testid="source-window" onPointerDown={startMove}
          className={'absolute rounded-sm border-2 border-accent ' + (cropMovable ? 'cursor-move' : '')}
          style={{ ...px(shown), boxShadow: '0 0 0 9999px rgba(0,0,0,0.55)' }}>
          <span className="absolute left-1 top-1 rounded bg-accent px-1 text-[10px] text-white">{t('composition.source.frame')}</span>
        </div>
        {face && (
          <div data-testid="source-webcam" className="pointer-events-none absolute rounded-sm border-2 border-dashed border-funny" style={px(face)}>
            <span className="absolute left-1 top-1 rounded bg-funny px-1 text-[10px] text-bg">{t('composition.webcam.label')}</span>
          </div>
        )}
        {drawing && (
          <div className="pointer-events-none absolute border-2 border-funny bg-funny/10"
            style={{ left: Math.min(drawing.x0, drawing.x1), top: Math.min(drawing.y0, drawing.y1),
              width: Math.abs(drawing.x1 - drawing.x0), height: Math.abs(drawing.y1 - drawing.y0) }} />
        )}
      </div>
      <p className="text-[11px] text-subtle">
        {sourceMode === 'webcam' ? t('composition.webcam.hint') : cropMovable ? t('composition.crop.dragHint') : t('composition.source.fitHint')}
      </p>
    </div>
  )
}
