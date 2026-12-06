import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Loader2, Pause, Play, SkipBack, SkipForward } from 'lucide-react'
import type { OverlayBox } from '@streamcut/shared'
import { proxyUrl } from '../../api/engineClient'
import { AssCanvas } from '../../components/AssCanvas'
import { Button, Card, cn } from '../../components/ui'
import { boxToPx, moveBox, zonesHit, type OverlayName } from '../../lib/composition'
import { watchVideo } from '../../lib/videoDiagnostics'
import { MusicTrack } from './MusicTrack'
import { bannerOut, useEditorStore } from '../../store/editor'
import { useEngineStore } from '../../store/engine'

const MAX_H = 560
const MAX_W = 420

export function fmt(t: number): string {
  const s = Math.max(0, t)
  const m = Math.floor(s / 60)
  return `${m}:${(s % 60).toFixed(2).padStart(5, '0')}`
}

interface Props {
  videoRef: (v: HTMLVideoElement | null) => void
  video: HTMLVideoElement | null
  playing: boolean
  togglePlay: () => void
  seek: (t: number) => void
  bannerAspect: number | null
}

export function Player({ videoRef, video, playing, togglePlay, seek, bannerAspect }: Props) {
  const { t } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const progress = useEngineStore((s) => {
    const id = useEditorStore.getState().view?.proxy.task_id
    return id ? (s.tasks[id]?.progress ?? 0) : null
  })
  const { projectId, view, doc, ass, assBox, t: now, apply } = useEditorStore()
  const [drag, setDrag] = useState<OverlayName | null>(null)
  const frameRef = useRef<HTMLDivElement>(null)

  // reload the proxy when its task finishes
  const taskStatus = useEngineStore((s) => {
    const id = view?.proxy.task_id
    return id ? s.tasks[id]?.status : undefined
  })
  useEffect(() => {
    if (taskStatus === 'done' || taskStatus === 'failed') void useEditorStore.getState().ensureProxy()
  }, [taskStatus])
  useEffect(() => (video ? watchVideo(video, 'editor') : undefined), [video])

  if (!view || !doc || !projectId) return null
  const W = view.frame.width
  const H = view.frame.height
  const scale = Math.min(MAX_H / H, MAX_W / W)
  const px = (v: number) => v * scale
  const duration = view.duration
  const [bStart, bEnd] = bannerOut(doc)
  const showBanner = Boolean(view.banner_url_name && doc.banner?.enabled && now >= bStart && now <= bEnd)
  const subsBox = view.subtitles ? doc.subtitles : null
  const offset =
    subsBox && assBox ? { x: px(((subsBox.x - assBox.x) / 100) * W), y: px(((subsBox.y - assBox.y) / 100) * H) } : undefined

  function startDrag(name: OverlayName, box: OverlayBox) {
    return (e: ReactPointerEvent<HTMLDivElement>) => {
      e.preventDefault()
      e.stopPropagation()
      setDrag(name)
      const rect = boxToPx(box, W, H, name === 'banner' ? bannerAspect : null)
      const sx = e.clientX
      const sy = e.clientY
      const move = (ev: PointerEvent) => {
        const x = Math.min(Math.max(rect.x + (ev.clientX - sx) / scale, 0), W - rect.w)
        const y = Math.min(Math.max(rect.y + (ev.clientY - sy) / scale, 0), H - rect.h)
        apply((d) => ({ ...d, [name]: moveBox(box, x, y, W, H) }), `drag-${name}`)
      }
      const up = () => {
        setDrag(null)
        window.removeEventListener('pointermove', move)
        window.removeEventListener('pointerup', up)
      }
      window.addEventListener('pointermove', move)
      window.addEventListener('pointerup', up)
    }
  }

  const box = (b: OverlayBox, aspect: number | null) => {
    const r = boxToPx(b, W, H, aspect)
    return { left: px(r.x), top: px(r.y), width: px(r.w), height: px(r.h) }
  }
  const warn = (name: OverlayName, b: OverlayBox | null) =>
    b ? zonesHit(boxToPx(b, W, H, name === 'banner' ? bannerAspect : null), view.zones, W, H).length > 0 : false
  const subsWarn = warn('subtitles', subsBox)
  const bannerWarn = showBanner && warn('banner', doc.banner)

  return (
    <Card className="flex flex-col items-center gap-3 p-4">
      <div ref={frameRef} className="relative select-none overflow-hidden rounded-xl bg-black" style={{ width: px(W), height: px(H) }} data-testid="player">
        {view.proxy.ready && client ? (
          <video
            ref={videoRef}
            key={view.proxy.key}
            src={proxyUrl(projectId, view.moment_id, view.proxy.key)}
            className="absolute inset-0 size-full"
            playsInline
            preload="auto"
            onClick={togglePlay}
          />
        ) : (
          <>
            {client && (
              <img src={client.clipPreviewUrl(projectId, view.moment_id, now, view.proxy.key)} alt="" draggable={false}
                className="absolute inset-0 size-full object-cover opacity-70" />
            )}
            <div className="absolute inset-x-0 top-1/2 flex -translate-y-1/2 flex-col items-center gap-2 text-sm text-white">
              <Loader2 className="size-6 animate-spin" aria-hidden />
              <span>{t('editor.player.preparing', { percent: Math.round((progress ?? 0) * 100) })}</span>
            </div>
          </>
        )}
        <MusicTrack projectId={projectId} playing={playing} />
        <AssCanvas ass={ass} frameW={W} frameH={H} video={view.proxy.ready ? video : null} time={now} offset={offset} />
        {client && (view.emoji_events ?? []).filter((e) => now >= e.start && now < e.end).map((e) => {
          const size = px((e.size / 100) * H)
          return (
            <img key={`${e.start}-${e.file}`} data-testid="editor-emoji" src={client.emojiUrl(e.file)} alt={e.emoji} draggable={false}
              className="pointer-events-none absolute"
              style={{ width: size, height: size, left: px((e.x / 100) * W) - size / 2 + (offset?.x ?? 0), top: px((e.y / 100) * H) - size / 2 + (offset?.y ?? 0) }} />
          )
        })}
        {view.watermark_url_name && view.watermark && client && (
          // positioned in Composition; shown here as it will be burned in
          <img data-testid="editor-watermark" src={client.assetUrl(projectId, view.watermark_url_name)} alt="" draggable={false}
            className="pointer-events-none absolute object-contain" style={{ ...box(view.watermark, null), height: 'auto', opacity: view.watermark_opacity }} />
        )}
        {showBanner && doc.banner && client && view.banner_url_name && (
          <div data-testid="editor-banner" onPointerDown={startDrag('banner', doc.banner)}
            className={cn('absolute cursor-move', drag === 'banner' ? 'outline outline-2 outline-accent' : 'hover:outline hover:outline-1 hover:outline-white/50')}
            style={box(doc.banner, bannerAspect)}>
            <img src={client.assetUrl(projectId, view.banner_url_name)} alt="" draggable={false} className="size-full object-contain" />
          </div>
        )}
        {subsBox && (
          <div data-testid="editor-subtitles" onPointerDown={startDrag('subtitles', subsBox)}
            title={t('editor.player.dragSubs')}
            className={cn('absolute cursor-move rounded-md', drag === 'subtitles' ? 'outline outline-2 outline-accent' : 'outline-dashed outline-1 outline-white/25 hover:outline-white/60')}
            style={box(subsBox, null)} />
        )}
      </div>
      {(subsWarn || bannerWarn) && (
        <p className="text-xs text-warning" data-testid="editor-zone-warning">{t('editor.player.zoneWarning')}</p>
      )}
      <div className="flex w-full items-center justify-center gap-2">
        <Button size="sm" variant="ghost" aria-label={t('editor.player.back')} onClick={() => seek(Math.max(0, now - 1))}>
          <SkipBack className="size-4" aria-hidden />
        </Button>
        <Button size="sm" variant="secondary" aria-label={playing ? t('editor.player.pause') : t('editor.player.play')}
          disabled={!view.proxy.ready} onClick={togglePlay}>
          {playing ? <Pause className="size-4" aria-hidden /> : <Play className="size-4" aria-hidden />}
        </Button>
        <Button size="sm" variant="ghost" aria-label={t('editor.player.forward')} onClick={() => seek(Math.min(duration, now + 1))}>
          <SkipForward className="size-4" aria-hidden />
        </Button>
        <span className="num ml-2 text-sm" data-testid="player-time">{fmt(now)} / {fmt(duration)}</span>
      </div>
    </Card>
  )
}
