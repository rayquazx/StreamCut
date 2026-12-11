import { useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type PointerEvent as ReactPointerEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Pause, Play, RotateCcw } from 'lucide-react'
import type { Moment } from '@streamcut/shared'
import { Button, Card, CardTitle } from '../../components/ui'
import { timecode } from '../../lib/analysis'
import { formatDuration } from '../../lib/format'
import { watchVideo } from '../../lib/videoDiagnostics'
import { snapToWord } from '../../lib/editor'
import { useClipTracks } from '../../hooks/useClipTracks'
import { useHotkeys } from '../../hooks/useHotkeys'
import { Shuttle } from '../../lib/hotkeys'
import { duration, useMomentsStore } from '../../store/moments'
import { useProjectStore } from '../../store/project'

const CONTEXT_S = 20 // trim track shows this much around the detected window
const MIN_LEN = 3
const FRAME_S = 1 / 30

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
  const projectId = project?.id
  useEffect(() => (video.current ? watchVideo(video.current, 'moments') : undefined), [projectId])
  useEffect(() => {
    const v = video.current
    if (v && Number.isFinite(moment.start)) v.currentTime = moment.start
    setPlaying(false)
  }, [moment.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const lo = Math.max(0, Math.min(moment.auto_start, draft[0]) - CONTEXT_S)
  const hi = Math.min(total, Math.max(moment.auto_end, draft[1]) + CONTEXT_S)
  // One mapping time <-> track width for handles, ticks and playhead
  const tracks = useClipTracks(project?.id ?? null, lo, hi) // word boundaries for snapping
  const pct = (x: number) => `${((x - lo) / (hi - lo)) * 100}%`
  const timeAt = (clientX: number, track: DOMRect) => lo + ((clientX - track.left) / track.width) * (hi - lo)
  const scrubbing = useRef(false)
  const [scrub, setScrub] = useState(false)

  // Smooth playhead while playing: timeupdate fires only ~4 times a second
  useEffect(() => {
    if (!playing) return
    let id = 0
    const tick = () => {
      const v = video.current
      if (v && !scrubbing.current) setNow(v.currentTime)
      id = requestAnimationFrame(tick)
    }
    id = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(id)
  }, [playing])

  function onTime() {
    const v = video.current
    if (!v || scrubbing.current) return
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

  function seekTo(t: number) {
    const clamped = Math.min(Math.max(t, draft[0]), draft[1])
    setNow(clamped)
    if (video.current) video.current.currentTime = clamped
  }

  // keyboard: Space, J/K/L shuttle, arrows, I/O set the bounds at the playhead (table: lib/hotkeys)
  const draftRef = useRef(draft)
  draftRef.current = draft
  const nowRef = useRef(now)
  nowRef.current = now
  const shuttle = useMemo(() => new Shuttle({
    video: () => video.current,
    time: () => video.current?.currentTime ?? nowRef.current,
    seek: (t) => {
      const [a, b] = draftRef.current
      const clamped = Math.min(Math.max(t, a), b)
      setNow(clamped)
      if (video.current) video.current.currentTime = clamped
    },
    min: () => draftRef.current[0],
  }, FRAME_S), [])
  useEffect(() => () => shuttle.stop(), [shuttle, moment.id])

  function setBound(which: 0 | 1) {
    const t = Math.round((video.current?.currentTime ?? now) * 10) / 10
    const d = draftRef.current
    const next: [number, number] = which === 0 ? [Math.min(Math.max(lo, t), d[1] - MIN_LEN), d[1]] : [d[0], Math.max(Math.min(hi, t), d[0] + MIN_LEN)]
    setDraft(next)
    void patch(moment.id, { start: next[0], end: next[1] })
  }

  useHotkeys({
    Space: () => (shuttle.active ? shuttle.stop() : toggle()),
    KeyJ: () => shuttle.keyDown('KeyJ'),
    KeyK: () => shuttle.keyDown('KeyK'),
    KeyL: () => shuttle.keyDown('KeyL'),
    'up:KeyK': () => shuttle.keyUp('KeyK'),
    ArrowLeft: (e) => seekTo(now - (e.shiftKey ? 1 : FRAME_S)),
    ArrowRight: (e) => seekTo(now + (e.shiftKey ? 1 : FRAME_S)),
    KeyI: () => setBound(0),
    KeyO: () => setBound(1),
  })

  /** Click or drag anywhere on the track moves the playhead (handles stop propagation). */
  function scrubStart(e: ReactPointerEvent<HTMLDivElement>) {
    if (e.button !== 0) return
    const el = e.currentTarget
    const track = el.getBoundingClientRect()
    const v = video.current
    const wasPlaying = !!v && !v.paused
    if (wasPlaying) v.pause()
    el.setPointerCapture(e.pointerId)
    scrubbing.current = true
    setScrub(true)
    seekTo(timeAt(e.clientX, track))
    const move = (ev: PointerEvent) => seekTo(timeAt(ev.clientX, track))
    const end = () => {
      el.removeEventListener('pointermove', move)
      el.removeEventListener('pointerup', end)
      el.removeEventListener('pointercancel', end)
      scrubbing.current = false
      setScrub(false)
      const cur = video.current
      if (wasPlaying && cur) {
        if (cur.currentTime >= draft[1] - 0.05) cur.currentTime = draft[0]
        void cur.play()
      }
    }
    el.addEventListener('pointermove', move)
    el.addEventListener('pointerup', end)
    el.addEventListener('pointercancel', end)
  }

  function onHeadKey(e: ReactKeyboardEvent) {
    const step = e.shiftKey ? 5 : 1
    if (e.key === 'ArrowLeft') seekTo(now - step)
    else if (e.key === 'ArrowRight') seekTo(now + step)
    else return
    e.preventDefault()
    e.stopPropagation() // the window-wide arrows would move it a second time
  }

  function drag(which: 0 | 1) {
    return (e: ReactPointerEvent<HTMLButtonElement>) => {
      e.stopPropagation() // handles win over the playhead / track scrub
      const track = (e.currentTarget.parentElement as HTMLElement).getBoundingClientRect()
      e.currentTarget.setPointerCapture(e.pointerId)
      let value = draft[which]
      const move = (ev: PointerEvent) => {
        const x = timeAt(ev.clientX, track)
        value = Math.round(Math.min(hi, Math.max(lo, x)) * 10) / 10
        if (tracks && !ev.shiftKey) value = snapToWord(value, tracks.words, which === 0 ? 'start' : 'end')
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
      <div className="relative h-9 cursor-pointer touch-none select-none rounded-lg bg-surface-3" onPointerDown={scrubStart} data-testid="trim-track">
        <div className="absolute inset-y-0 rounded-lg bg-accent/35" style={{ left: pct(draft[0]), right: `calc(100% - ${pct(draft[1])})` }} />
        <div className="absolute inset-y-1 w-px bg-white/30" style={{ left: pct(moment.auto_start) }} aria-hidden />
        <div className="absolute inset-y-1 w-px bg-white/30" style={{ left: pct(moment.auto_end) }} aria-hidden />
        {/* Playhead: thin line inside a ~14 px invisible grab zone; drag is handled by the track */}
        <div
          role="slider"
          tabIndex={0}
          aria-label={t('moments.preview.playhead')}
          aria-valuemin={draft[0]}
          aria-valuemax={draft[1]}
          aria-valuenow={Math.min(Math.max(now, draft[0]), draft[1])}
          aria-valuetext={timecode(now)}
          onKeyDown={onHeadKey}
          className="group absolute inset-y-0 z-10 flex w-3.5 -translate-x-1/2 cursor-ew-resize justify-center outline-none"
          style={{ left: pct(Math.min(Math.max(now, draft[0]), draft[1])) }}
          data-testid="playhead"
        >
          <div
            className={`h-full rounded-full bg-white transition-[width,box-shadow] duration-100 group-hover:w-1 group-hover:shadow-[0_0_6px_var(--color-glow)] group-focus-visible:w-1 ${
              scrub ? 'w-1 shadow-[0_0_6px_var(--color-glow)]' : 'w-0.5'
            }`}
          />
        </div>
        {([0, 1] as const).map((which) => (
          <button
            key={which}
            type="button"
            aria-label={which === 0 ? t('moments.preview.start') : t('moments.preview.end')}
            onPointerDown={drag(which)}
            className="absolute inset-y-0 z-20 w-3 -translate-x-1/2 cursor-ew-resize rounded bg-white shadow"
            style={{ left: pct(draft[which]) }}
          />
        ))}
      </div>
      <p className="text-xs text-subtle">{t('moments.preview.trimHint', { len: formatDuration(duration(moment)) })}</p>
    </Card>
  )
}
