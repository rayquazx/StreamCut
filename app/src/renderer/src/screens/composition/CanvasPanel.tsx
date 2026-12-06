import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Trash2 } from 'lucide-react'
import type { OverlayBox, SafePlatform } from '@streamcut/shared'
import { AssCanvas } from '../../components/AssCanvas'
import { Card, cn } from '../../components/ui'
import { timecode } from '../../lib/analysis'
import { HOOK_ASPECT, progressOf, bannerAssetOf, boxToPx, dragToManual, faceInFrame, moveBox, wheelZoom, zonesHit, type OverlayName } from '../../lib/composition'
import { useCompositionStore } from '../../store/composition'
import { useEngineStore } from '../../store/engine'
import { SourceFrame } from './SourceFrame'

const MAX_H = 600
const MAX_W = 560
const PLATFORMS: SafePlatform[] = ['tiktok', 'reels', 'shorts']

/** Canvas of the chosen format: engine preview frame + draggable HTML overlays + safe zones. */
export function CanvasPanel({ bannerAspect, watermarkAspect = null }: { bannerAspect: number | null; watermarkAspect?: number | null }) {
  const { t } = useTranslation()
  const { view, savedPreview, projectId, t: time, setT, overlay, setOverlay, setOverlayBox, updateBatch, updateClip, ass, assBox, sourceMode } =
    useCompositionStore()
  const client = useEngineStore((s) => s.client)
  const [scrub, setScrub] = useState<number | null>(null)
  // manual crop: the picture follows the mouse while dragging; the engine frame replaces it after saving
  const [pan, setPan] = useState<{ dx: number; dy: number } | null>(null)
  // right-click menu on the banner («Удалить баннер»)
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null)
  const setBannerConfirm = useCompositionStore((s) => s.setBannerConfirm)
  useEffect(() => {
    if (!menu) return
    const close = () => setMenu(null)
    window.addEventListener('pointerdown', close)
    window.addEventListener('blur', close)
    return () => {
      window.removeEventListener('pointerdown', close)
      window.removeEventListener('blur', close)
    }
  }, [menu])
  const canvasRef = useRef<HTMLDivElement>(null)
  const manual = Boolean(view && view.clip.fill === 'crop' && view.clip.crop_mode === 'manual')
  const frameScale = view ? Math.min(MAX_H / view.frame.height, MAX_W / view.frame.width) : 1
  useEffect(() => setPan(null), [savedPreview])
  useEffect(() => {
    const el = canvasRef.current
    if (!el || !manual || !view) return
    const onWheel = (e: WheelEvent) => {
      e.preventDefault() // native, non-passive: zoom instead of scrolling the page
      updateClip({ zoom: wheelZoom(view.clip.zoom ?? 1, e.deltaY) })
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [manual, view, updateClip, sourceMode])
  if (!view || !projectId) return null
  const W = view.frame.width
  const H = view.frame.height
  const scale = Math.min(MAX_H / H, MAX_W / W)
  const duration = Math.max(0.1, view.end - view.start)
  const zones = Object.fromEntries(view.zones.map((z) => [z.side, z.px])) as Record<'top' | 'bottom' | 'right', number>
  const face = faceInFrame(view, time)
  const bannerAsset = bannerAssetOf(view)
  const showBanner = Boolean(bannerAsset) && view.batch.banner_enabled && view.clip.banner?.enabled
  const showSubs = view.batch.subtitles_enabled && view.clip.subtitles?.enabled
  const showHook = view.batch.hook_enabled && view.clip.hook?.enabled !== false
  const watermarkAsset = view.batch.watermark_asset
  const showWatermark = Boolean(watermarkAsset) && view.clip.watermark?.enabled !== false
  // the ASS carries the subtitles, the hook title and the progress bar
  const showAss = showSubs || showHook || progressOf(view.batch).enabled
  const aspectOf = (name: OverlayName) =>
    name === 'banner' ? bannerAspect : name === 'watermark' ? watermarkAspect : name === 'hook' ? HOOK_ASPECT : null
  const activeBox = view.clip[overlay]
  const subsBox = view.clip.subtitles
  // the ASS was built for the saved box: shift the canvas while dragging, re-fetched after saving
  const assOffset = subsBox && assBox
    ? { x: ((subsBox.x - assBox.x) / 100) * W * scale, y: ((subsBox.y - assBox.y) / 100) * H * scale }
    : undefined
  const activeRect = activeBox ? boxToPx(activeBox, W, H, aspectOf(overlay)) : null

  function startPan(e: ReactPointerEvent<HTMLDivElement>) {
    if (!manual) return
    e.preventDefault()
    const start = { x: e.clientX, y: e.clientY }
    let last = { dx: 0, dy: 0 }
    const move = (ev: PointerEvent) => {
      last = { dx: ev.clientX - start.x, dy: ev.clientY - start.y }
      setPan(last)
    }
    const up = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      if (Math.abs(last.dx) + Math.abs(last.dy) < 2) return setPan(null)
      updateClip(dragToManual(view!, last.dx / frameScale, last.dy / frameScale))
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }

  function startDrag(name: OverlayName, box: OverlayBox) {
    return (e: ReactPointerEvent<HTMLDivElement>) => {
      if (e.button !== 0) return // right button: context menu, not a drag
      e.preventDefault()
      e.stopPropagation() // an overlay drag never pans the video
      setOverlay(name)
      const rect = boxToPx(box, W, H, aspectOf(name))
      const sx = e.clientX
      const sy = e.clientY
      const move = (ev: PointerEvent) => {
        const x = Math.min(Math.max(rect.x + (ev.clientX - sx) / scale, 0), W - rect.w)
        const y = Math.min(Math.max(rect.y + (ev.clientY - sy) / scale, 0), H - rect.h)
        setOverlayBox(name, moveBox(box, x, y, W, H))
      }
      const up = () => {
        window.removeEventListener('pointermove', move)
        window.removeEventListener('pointerup', up)
      }
      window.addEventListener('pointermove', move)
      window.addEventListener('pointerup', up)
    }
  }

  const px = (v: number) => v * scale
  const overlayStyle = (box: OverlayBox, aspect: number | null) => {
    const r = boxToPx(box, W, H, aspect)
    return { left: px(r.x), top: px(r.y), width: px(r.w), height: px(r.h) }
  }

  return (
    <Card className="flex flex-col items-center gap-3 p-4">
      <div className="flex w-full items-center justify-between gap-2">
        <div role="radiogroup" aria-label={t('composition.canvas.platform')} className="flex gap-1 rounded-ctl border border-border bg-bg p-1">
          {PLATFORMS.map((p) => (
            <button key={p} type="button" role="radio" aria-checked={view.batch.safe_platform === p}
              onClick={() => updateBatch({ safe_platform: p })}
              className={cn('rounded-lg px-2.5 py-1 text-xs', view.batch.safe_platform === p ? 'bg-surface-3 text-fg' : 'text-muted hover:text-fg')}>
              {t(`composition.platform.${p}`)}
            </button>
          ))}
        </div>
        <span className="num text-xs text-subtle">{W}×{H}</span>
      </div>

      {sourceMode !== 'off' ? <SourceFrame /> : (
      <div
        ref={canvasRef}
        className={cn('relative select-none overflow-hidden rounded-xl bg-black', manual && 'cursor-grab active:cursor-grabbing')}
        style={{ width: px(W), height: px(H) }}
        data-testid="canvas"
        onPointerDown={startPan}
      >
        {client && (
          <img
            key={savedPreview + time.toFixed(1)}
            src={client.clipPreviewUrl(projectId, view.moment_id, time, hash(savedPreview))}
            alt=""
            draggable={false}
            className="absolute inset-0 size-full object-cover"
            style={pan ? { transform: `translate(${pan.dx}px, ${pan.dy}px)` } : undefined}
          />
        )}
        {face && (
          <div className="pointer-events-none absolute rounded-md border-2 border-success" style={{ left: px(face.x), top: px(face.y), width: px(face.w), height: px(face.h) }}>
            <span className="num absolute -top-5 left-0 whitespace-nowrap rounded bg-success px-1 text-[10px] text-bg">
              {t('composition.canvas.face', { score: view.crop?.confidence?.toFixed(2).replace('.', ',') })}
            </span>
          </div>
        )}
        {view.batch.show_safe_zones && (
          <div className="pointer-events-none absolute inset-0" data-testid="safe-zones">
            <div className="absolute inset-x-0 top-0 border-b border-dashed border-warning/70 bg-warning/5" style={{ height: px(zones.top) }} />
            <div className="absolute inset-x-0 bottom-0 border-t border-dashed border-warning/70 bg-warning/5" style={{ height: px(zones.bottom) }} />
            <div className="absolute right-0 border-l border-dashed border-warning/70 bg-warning/5"
              style={{ top: px(zones.top), bottom: px(zones.bottom), width: px(zones.right) }} />
          </div>
        )}
        {showAss && <AssCanvas ass={ass} frameW={W} frameH={H} time={time} offset={assOffset} />}
        {showSubs && view.clip.subtitles && (
          <>
            <div
              data-testid="overlay-subtitles"
              title={t('composition.canvas.sampleSubs')}
              onPointerDown={startDrag('subtitles', view.clip.subtitles)}
              className={cn('absolute cursor-move rounded-md',
                overlay === 'subtitles' ? 'outline outline-2 outline-accent' : 'outline-dashed outline-1 outline-white/40')}
              style={overlayStyle(view.clip.subtitles, null)}
            />
          </>
        )}
        {showHook && view.clip.hook && (
          <div
            data-testid="overlay-hook"
            title={t('composition.hook.text')}
            onPointerDown={startDrag('hook', view.clip.hook)}
            className={cn('absolute cursor-move rounded-md',
              overlay === 'hook' ? 'outline outline-2 outline-accent' : 'outline-dashed outline-1 outline-white/40')}
            style={overlayStyle(view.clip.hook, HOOK_ASPECT)}
          />
        )}
        {showWatermark && view.clip.watermark && client && watermarkAsset && (
          <div
            data-testid="overlay-watermark"
            onPointerDown={startDrag('watermark', view.clip.watermark)}
            className={cn('absolute cursor-move', overlay === 'watermark' ? 'outline outline-2 outline-accent' : 'outline outline-1 outline-white/20')}
            style={overlayStyle(view.clip.watermark, watermarkAspect)}
          >
            <img src={client.assetUrl(projectId, watermarkAsset)} alt="" draggable={false} className="size-full object-contain"
              style={{ opacity: view.batch.watermark_opacity ?? 0.7 }} />
          </div>
        )}
        {showBanner && view.clip.banner && client && bannerAsset && (
          <div
            data-testid="overlay-banner"
            onPointerDown={startDrag('banner', view.clip.banner)}
            onContextMenu={(e) => {
              e.preventDefault()
              setOverlay('banner')
              setMenu({ x: e.clientX, y: e.clientY })
            }}
            className={cn('absolute cursor-move', overlay === 'banner' ? 'outline outline-2 outline-accent' : 'outline outline-1 outline-white/40')}
            style={overlayStyle(view.clip.banner, bannerAspect)}
          >
            <img src={client.assetUrl(projectId, bannerAsset)} alt="" draggable={false} className="size-full object-contain" />
          </div>
        )}
      </div>
      )}
      {menu && (
        <div role="menu" data-testid="banner-menu" className="fixed z-50 min-w-40 rounded-xl border border-border bg-surface p-1 shadow-xl"
          style={{ left: menu.x, top: menu.y }} onPointerDown={(e) => e.stopPropagation()}>
          <button type="button" role="menuitem" className="flex w-full items-center gap-2 rounded-lg px-3 py-1.5 text-left text-sm text-danger hover:bg-surface-2"
            onClick={() => {
              setMenu(null)
              setBannerConfirm(true)
            }}>
            <Trash2 className="size-3.5" aria-hidden />
            {t('composition.bannerRemove.button')}
          </button>
        </div>
      )}

      <div className="num text-xs text-muted" data-testid="coords">
        {activeRect
          ? t('composition.canvas.coords', { name: t(`composition.overlay.${overlay}`), x: Math.round(activeRect.x), y: Math.round(activeRect.y) })
          : '—'}
        {activeRect && zonesHit(activeRect, view.zones, W, H).length > 0 && <span className="ml-2 text-warning">⚠</span>}
      </div>

      <div className="flex w-full items-center gap-3">
        <input
          type="range"
          min={0}
          max={duration}
          step={0.1}
          value={scrub ?? time}
          aria-label={t('composition.canvas.time')}
          onChange={(e) => setScrub(Number(e.target.value))}
          onPointerUp={() => {
            if (scrub != null) setT(scrub)
            setScrub(null)
          }}
          onKeyUp={() => {
            if (scrub != null) setT(scrub)
            setScrub(null)
          }}
          className="flex-1"
        />
        <span className="num text-xs text-muted">{timecode(scrub ?? time)} / {timecode(duration)}</span>
      </div>
      {view.zones_approximate && view.batch.show_safe_zones && <p className="text-[11px] text-subtle">{t('composition.canvas.approxZones')}</p>}
    </Card>
  )
}

/** Short stable hash for cache-busting preview URLs. */
function hash(s: string): string {
  let h = 0
  for (let i = 0; i < s.length; i++) h = (Math.imul(31, h) + s.charCodeAt(i)) | 0
  return (h >>> 0).toString(36)
}
