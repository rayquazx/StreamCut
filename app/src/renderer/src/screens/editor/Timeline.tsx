import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Scissors, Trash2, ZoomIn, ZoomOut } from 'lucide-react'
import type { ClipTracks, Cue } from '@streamcut/shared'
import { Button, Card, cn } from '../../components/ui'
import { clamp, cueText, setCueBounds, snapToWord, toOut, toSrc } from '../../lib/editor'
import { useClipTracks } from '../../hooks/useClipTracks'
import { docSegments, piecesOf, useEditorStore } from '../../store/editor'
import { timecode } from '../../lib/analysis'
import { themeColor, withAlpha } from '../../lib/theme'
import { fmt } from './Player'

const LABEL_W = 84
const PAD_S = 8
const MIN_CLIP_S = 1

/** Pointer drag reporting the horizontal shift in seconds. */
function dragSeconds(e: ReactPointerEvent, pxPerSec: number, onMove: (ds: number, ev: PointerEvent) => void): void {
  e.preventDefault()
  e.stopPropagation()
  const sx = e.clientX
  const move = (ev: PointerEvent) => onMove((ev.clientX - sx) / pxPerSec, ev)
  const up = () => {
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', up)
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', up)
}

function useWidth(): [React.RefObject<HTMLDivElement | null>, number] {
  const ref = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(800)
  useEffect(() => {
    const el = ref.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(() => setW(el.clientWidth || 800))
    ro.observe(el)
    setW(el.clientWidth || 800)
    return () => ro.disconnect()
  }, [])
  return [ref, w]
}

function Track({ label, children, testId }: { label: string; children: ReactNode; testId: string }) {
  return (
    <div className="flex h-11 items-stretch border-t border-border/60">
      <div className="flex shrink-0 items-center text-xs text-muted" style={{ width: LABEL_W }}>{label}</div>
      <div className="relative flex-1" data-testid={testId}>{children}</div>
    </div>
  )
}

/** Waveform (bars) or chat heatmap (cells) of the visible window, drawn on a canvas. */
function TrackCanvas({ tracks, kind, viewStart, span, width }: {
  tracks: ClipTracks; kind: 'wave' | 'chat'; viewStart: number; span: number; width: number
}) {
  const ref = useRef<HTMLCanvasElement>(null)
  const height = 44
  useEffect(() => {
    const ctx = ref.current?.getContext('2d')
    if (!ctx) return
    const dpr = window.devicePixelRatio || 1
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, width, height)
    const pps = width / span
    if (kind === 'wave') {
      const per = tracks.wave_per_s
      const step = Math.max(1, Math.floor(per / pps)) // several buckets per pixel when zoomed out
      ctx.fillStyle = withAlpha(themeColor('wave', '#a78bfa'), 0.75)
      const first = Math.max(0, Math.floor((viewStart - tracks.start) * per))
      const last = Math.min(tracks.waveform.length, Math.ceil((viewStart + span - tracks.start) * per))
      for (let i = first; i < last; i += step) {
        let v = 0
        for (let j = i; j < Math.min(i + step, last); j++) v = Math.max(v, tracks.waveform[j])
        const x = (tracks.start + i / per - viewStart) * pps
        const h = Math.max(1, v * (height - 8))
        ctx.fillRect(x, (height - h) / 2, Math.max(1, (step / per) * pps - 0.5), h)
      }
    } else if (tracks.chat) {
      const chat = themeColor('chat', '#ec4899')
      const first = Math.max(0, Math.floor(viewStart - tracks.start))
      const last = Math.min(tracks.chat.length, Math.ceil(viewStart + span - tracks.start))
      for (let i = first; i < last; i++) {
        const heat = clamp((tracks.chat[i] - 1) / 4, 0, 1) // usual speed = empty, x5 = full
        if (heat <= 0) continue
        ctx.fillStyle = withAlpha(chat, 0.15 + 0.85 * heat)
        const x = (tracks.start + i - viewStart) * pps
        ctx.fillRect(x, 6, Math.max(1, pps - 0.5), height - 12)
      }
    }
  }, [tracks, kind, viewStart, span, width])
  const dpr = typeof window === 'undefined' ? 1 : window.devicePixelRatio || 1
  return <canvas ref={ref} width={Math.round(width * dpr)} height={height * dpr} style={{ width, height }}
    className="pointer-events-none absolute inset-0" data-testid={`canvas-${kind}`} />
}

export function Timeline({ seek }: { seek: (t: number) => void }) {
  const { t } = useTranslation()
  const { projectId, view, doc, t: now, selection, select, apply, setCues, splitAtPlayhead, deleteSelection } = useEditorStore()
  const [zoom, setZoom] = useState(1)
  const [ref, width] = useWidth()
  const winStart = view && doc ? Math.max(0, Math.min(view.auto_start, doc.start) - PAD_S) : 0
  const winEnd = view && doc ? Math.max(view.auto_end, doc.end) + PAD_S : 0
  const tracks = useClipTracks(projectId, winStart, winEnd)
  if (!view || !doc) return null

  const segs = docSegments(doc)
  const span = (winEnd - winStart) / zoom
  const trackW = Math.max(200, width - LABEL_W)
  const pps = trackW / span
  // keep the playhead in view when zoomed
  const playSrc = toSrc(segs, now)
  const viewStart = zoom === 1 ? winStart : clamp(playSrc - span / 2, winStart, winEnd - span)
  const x = (s: number) => (s - viewStart) * pps
  const cues: Cue[] = doc.edit.cues ?? view.cues
  const banner = doc.edit.banner_range ?? { start: doc.start, end: doc.end }
  const all = piecesOf(doc)

  const seekSrc = (src: number) => seek(toOut(segs, clamp(src, doc.start, doc.end)))
  const onBgDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect()
    seekSrc(viewStart + (e.clientX - r.left) / pps)
  }

  const trimHandle = (side: 'start' | 'end') => (e: ReactPointerEvent) => {
    const base = side === 'start' ? doc.start : doc.end
    dragSeconds(e, pps, (ds, ev) =>
      apply((d) => {
        const raw = Math.round((base + ds) * 100) / 100
        const v = ev.shiftKey || !tracks ? raw : snapToWord(raw, tracks.words, side)
        return side === 'start'
          ? { ...d, start: clamp(v, 0, d.end - MIN_CLIP_S) }
          : { ...d, end: Math.max(v, d.start + MIN_CLIP_S) }
      }, `trim-${side}`),
    )
  }

  const cueHandle = (cue: Cue, side: 'start' | 'end') => (e: ReactPointerEvent) => {
    const base = side === 'start' ? cue.start : cue.end
    dragSeconds(e, pps, (ds) =>
      setCues((list) => list.map((c) => {
        if (c.id !== cue.id) return c
        const v = base + ds
        return side === 'start' ? setCueBounds(cue, Math.min(v, cue.end - 0.1), cue.end) : setCueBounds(cue, cue.start, Math.max(v, cue.start + 0.1))
      }), `cue-${cue.id}-${side}`),
    )
  }

  const bannerHandle = (side: 'start' | 'end') => (e: ReactPointerEvent) => {
    const base = side === 'start' ? banner.start : banner.end
    dragSeconds(e, pps, (ds) =>
      apply((d) => {
        const r = d.edit.banner_range ?? { start: d.start, end: d.end }
        const v = clamp(base + ds, d.start, d.end)
        const next = side === 'start' ? { start: Math.min(v, r.end - 0.2), end: r.end } : { start: r.start, end: Math.max(v, r.start + 0.2) }
        return { ...d, edit: { ...d.edit, banner_range: next } }
      }, `banner-${side}`),
    )
  }

  const handle = 'absolute top-0 z-10 h-full w-2 cursor-ew-resize rounded-sm bg-white/80 hover:bg-white'

  return (
    <Card className="p-4">
      <div className="mb-2 flex items-center gap-2">
        <Button size="sm" variant="secondary" onClick={splitAtPlayhead} title="S">
          <Scissors className="size-4" aria-hidden />
          {t('editor.timeline.split')}
        </Button>
        <Button size="sm" variant="ghost" disabled={!selection} onClick={deleteSelection} title="Delete">
          <Trash2 className="size-4" aria-hidden />
          {t('editor.timeline.delete')}
        </Button>
        <span className="num ml-auto text-xs text-subtle">
          {t('editor.timeline.bounds', { start: fmt(doc.start), end: fmt(doc.end), duration: fmt(view.duration) })}
        </span>
        <Button size="sm" variant="ghost" aria-label={t('editor.timeline.zoomOut')} disabled={zoom <= 1} onClick={() => setZoom((z) => Math.max(1, z / 2))}>
          <ZoomOut className="size-4" aria-hidden />
        </Button>
        <Button size="sm" variant="ghost" aria-label={t('editor.timeline.zoomIn')} disabled={zoom >= 16} onClick={() => setZoom((z) => z * 2)}>
          <ZoomIn className="size-4" aria-hidden />
        </Button>
      </div>
      <div ref={ref} className="relative overflow-hidden select-none" data-testid="timeline">
        {/* ruler */}
        <div className="flex h-6 items-stretch">
          <div style={{ width: LABEL_W }} />
          <div className="relative flex-1 cursor-pointer" onPointerDown={onBgDown} data-testid="ruler">
            {Array.from({ length: Math.floor(span / 5) + 2 }, (_, i) => Math.ceil(viewStart / 5) * 5 + i * 5).map((s) => (
              <span key={s} className="num absolute top-0 -translate-x-1/2 text-[10px] text-subtle" style={{ left: x(s) }}>{timecode(s)}</span>
            ))}
          </div>
        </div>

        <Track label={t('editor.timeline.video')} testId="track-video">
          <div className="absolute inset-0" onPointerDown={onBgDown} />
          <div className="pointer-events-none absolute inset-y-1 bg-[repeating-linear-gradient(45deg,transparent_0_6px,var(--color-hatch)_6px_12px)]"
            style={{ left: x(doc.start), width: x(doc.end) - x(doc.start) }} />
          {all.map(([a, b], i) => (
            <button key={`${a}-${b}`} type="button" data-testid="piece"
              onPointerDown={(e) => { e.stopPropagation(); select({ kind: 'piece', index: i }) }}
              className={cn('absolute inset-y-1 rounded-md border bg-accent-from/40 text-left text-[10px] text-white/80',
                selection?.kind === 'piece' && selection.index === i ? 'border-white' : 'border-accent-from/60')}
              style={{ left: x(a), width: Math.max(2, x(b) - x(a)) }}>
              <span className="num px-1">{fmt(b - a)}</span>
            </button>
          ))}
          <div className={handle} style={{ left: x(doc.start) - 4 }} onPointerDown={trimHandle('start')} title={t('editor.timeline.snapHint')} aria-label={t('editor.timeline.trimStart')} role="slider" aria-valuenow={doc.start} />
          <div className={handle} style={{ left: x(doc.end) - 4 }} onPointerDown={trimHandle('end')} title={t('editor.timeline.snapHint')} aria-label={t('editor.timeline.trimEnd')} role="slider" aria-valuenow={doc.end} />
        </Track>

        <Track label={t('editor.timeline.audio')} testId="track-audio">
          <div className="absolute inset-0" onPointerDown={onBgDown} />
          {tracks && <TrackCanvas tracks={tracks} kind="wave" viewStart={viewStart} span={span} width={trackW} />}
        </Track>

        <Track label={t('editor.timeline.chat')} testId="track-chat">
          <div className="absolute inset-0" onPointerDown={onBgDown} />
          {tracks?.chat
            ? <TrackCanvas tracks={tracks} kind="chat" viewStart={viewStart} span={span} width={trackW} />
            : tracks && <span className="absolute inset-y-0 left-2 flex items-center text-2xs text-subtle">{t('editor.timeline.noChat')}</span>}
        </Track>

        <Track label={t('editor.timeline.subtitles')} testId="track-subtitles">
          <div className="absolute inset-0" onPointerDown={onBgDown} />
          {cues.map((cue) => {
            const active = selection?.kind === 'cue' && selection.id === cue.id
            return (
              <div key={cue.id} data-testid="cue-block"
                onPointerDown={(e) => { e.stopPropagation(); select({ kind: 'cue', id: cue.id }); seekSrc(cue.start) }}
                className={cn('group absolute inset-y-1 overflow-hidden rounded-md border px-1 text-[10px] leading-8 whitespace-nowrap text-white',
                  active ? 'border-white bg-accent-to/60' : 'border-accent-to/50 bg-accent-to/30')}
                style={{ left: x(cue.start), width: Math.max(4, x(cue.end) - x(cue.start)) }}>
                {cueText(cue)}
                <span className="absolute inset-y-0 left-0 w-1.5 cursor-ew-resize bg-white/0 group-hover:bg-white/60" onPointerDown={cueHandle(cue, 'start')} />
                <span className="absolute inset-y-0 right-0 w-1.5 cursor-ew-resize bg-white/0 group-hover:bg-white/60" onPointerDown={cueHandle(cue, 'end')} />
              </div>
            )
          })}
        </Track>

        <Track label={t('editor.timeline.banner')} testId="track-banner">
          <div className="absolute inset-0" onPointerDown={onBgDown} />
          {view.banner_url_name ? (
            <div className="absolute inset-y-2 rounded-md border border-warning/50 bg-warning/25" style={{ left: x(banner.start), width: x(banner.end) - x(banner.start) }}>
              <div className={handle} style={{ left: -4 }} onPointerDown={bannerHandle('start')} aria-label={t('editor.timeline.bannerStart')} role="slider" aria-valuenow={banner.start} />
              <div className={handle} style={{ right: -4 }} onPointerDown={bannerHandle('end')} aria-label={t('editor.timeline.bannerEnd')} role="slider" aria-valuenow={banner.end} />
            </div>
          ) : (
            <span className="absolute inset-y-0 left-2 flex items-center text-2xs text-subtle">{t('editor.timeline.noBanner')}</span>
          )}
        </Track>

        {/* playhead */}
        <div className="pointer-events-none absolute top-0 bottom-0 w-px bg-white" style={{ left: LABEL_W + x(playSrc) }} data-testid="playhead" />
      </div>
    </Card>
  )
}
