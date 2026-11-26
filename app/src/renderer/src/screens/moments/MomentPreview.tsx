import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Pause, Play, RotateCcw } from 'lucide-react'
import type { Moment } from '@streamcut/shared'
import { Button, Card, CardTitle } from '../../components/ui'
import { timecode } from '../../lib/analysis'
import { formatDuration } from '../../lib/format'
import { duration, useMomentsStore } from '../../store/moments'
import { useProjectStore } from '../../store/project'

const CONTEXT_S = 20 // trim track shows this much around the detected window
const MIN_LEN = 3

export function mediaUrl(projectId: string): string {
  return `streamcut-media://project/${encodeURIComponent(projectId)}/video`
}

/** Player for the active moment with draggable start/end handles. */
export function MomentPreview({ moment }: { moment: Moment }) {
  const { t } = useTranslation()
  const project = useProjectStore((s) => s.current)
  const patch = useMomentsStore((s) => s.patch)
  const video = useRef<HTMLVideoElement>(null)
  const [playing, setPlaying] = useState(false)
  const [now, setNow] = useState(moment.start)
  const [draft, setDraft] = useState<[number, number]>([moment.start, moment.end])
  const total = project?.metadata.duration_s ?? moment.end + CONTEXT_S

  useEffect(() => setDraft([moment.start, moment.end]), [moment.id, moment.start, moment.end])
  useEffect(() => {
    const v = video.current
    if (v && Number.isFinite(moment.start)) v.currentTime = moment.start
    setPlaying(false)
  }, [moment.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const lo = Math.max(0, Math.min(moment.auto_start, draft[0]) - CONTEXT_S)
  const hi = Math.min(total, Math.max(moment.auto_end, draft[1]) + CONTEXT_S)
  const pct = (x: number) => `${((x - lo) / (hi - lo)) * 100}%`

  function onTime() {
    const v = video.current
    if (!v) return
    setNow(v.currentTime)
    if (v.currentTime >= draft[1]) {
      v.pause()
      v.currentTime = draft[0]
    }
  }

  function toggle() {
    const v = video.current
    if (!v) return
    if (v.paused) {
      if (v.currentTime < draft[0] || v.currentTime >= draft[1]) v.currentTime = draft[0]
      void v.play()
    } else v.pause()
  }

  function drag(which: 0 | 1) {
    return (e: ReactPointerEvent<HTMLButtonElement>) => {
      const track = (e.currentTarget.parentElement as HTMLElement).getBoundingClientRect()
      e.currentTarget.setPointerCapture(e.pointerId)
      let value = draft[which]
      const move = (ev: PointerEvent) => {
        const x = lo + ((ev.clientX - track.left) / track.width) * (hi - lo)
        value = Math.round(Math.min(hi, Math.max(lo, x)) * 10) / 10
        setDraft((d) => (which === 0 ? [Math.min(value, d[1] - MIN_LEN), d[1]] : [d[0], Math.max(value, d[0] + MIN_LEN)]))
        if (video.current) video.current.currentTime = value
      }
      const up = () => {
        window.removeEventListener('pointermove', move)
        window.removeEventListener('pointerup', up)
        setDraft((d) => {
          void patch(moment.id, { start: d[0], end: d[1] })
          return d
        })
      }
      window.addEventListener('pointermove', move)
      window.addEventListener('pointerup', up)
    }
  }

  return (
    <Card className="flex flex-col gap-3 p-4">
      <CardTitle aside={<span className="num text-xs text-subtle">{formatDuration(draft[1] - draft[0])}</span>}>
        {t('moments.preview.title')}
      </CardTitle>
      <div className="relative aspect-video overflow-hidden rounded-xl bg-black">
        {project && (
          <video
            ref={video}
            src={`${mediaUrl(project.id)}#t=${moment.start}`}
            preload="metadata"
            onTimeUpdate={onTime}
            onPlay={() => setPlaying(true)}
            onPause={() => setPlaying(false)}
            onClick={toggle}
            className="size-full"
            data-testid="moment-video"
          />
        )}
      </div>
      <div className="flex items-center gap-3">
        <Button size="sm" variant="secondary" onClick={toggle} aria-label={playing ? t('moments.preview.pause') : t('moments.preview.play')}>
          {playing ? <Pause className="size-3.5" aria-hidden /> : <Play className="size-3.5" aria-hidden />}
        </Button>
        <span className="num text-xs text-muted">
          {timecode(now)} / {timecode(draft[0])}–{timecode(draft[1])}
        </span>
        {moment.edited && (
          <Button size="sm" variant="ghost" className="ml-auto" onClick={() => void patch(moment.id, { reset_bounds: true })}>
            <RotateCcw className="size-3.5" aria-hidden />
            {t('moments.preview.reset')}
          </Button>
        )}
      </div>
      {/* Trim track: grey = context, gradient = clip, ticks = detected bounds */}
      <div className="relative h-9 select-none rounded-lg bg-surface-3" data-testid="trim-track">
        <div className="absolute inset-y-0 rounded-lg bg-accent/35" style={{ left: pct(draft[0]), right: `calc(100% - ${pct(draft[1])})` }} />
        <div className="absolute inset-y-1 w-px bg-white/30" style={{ left: pct(moment.auto_start) }} aria-hidden />
        <div className="absolute inset-y-1 w-px bg-white/30" style={{ left: pct(moment.auto_end) }} aria-hidden />
        <div className="absolute inset-y-0 w-0.5 bg-white" style={{ left: pct(Math.min(Math.max(now, lo), hi)) }} aria-hidden />
        {([0, 1] as const).map((which) => (
          <button
            key={which}
            type="button"
            aria-label={which === 0 ? t('moments.preview.start') : t('moments.preview.end')}
            onPointerDown={drag(which)}
            className="absolute inset-y-0 w-3 -translate-x-1/2 cursor-ew-resize rounded bg-white shadow"
            style={{ left: pct(draft[which]) }}
          />
        ))}
      </div>
      <p className="text-xs text-subtle">{t('moments.preview.trimHint', { len: formatDuration(duration(moment)) })}</p>
    </Card>
  )
}
