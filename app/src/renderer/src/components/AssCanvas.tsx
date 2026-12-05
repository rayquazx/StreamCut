// Draws an ASS script with JASSUB (libass in WebAssembly) — the same renderer the export
// uses through ffmpeg, so the preview matches the file. Time comes from a <video>
// (frame-accurate via requestVideoFrameCallback) or from the `time` prop (still frame).
import { useEffect, useRef } from 'react'
import type JASSUBType from 'jassub'
// our worker entry: the stock JASSUB worker with non-desynchronized canvases (black layer on Windows otherwise)
import jassubWorkerUrl from '../lib/jassubWorker?worker&url'
import { useEngineStore } from '../store/engine'
import { notifyError } from '../lib/notify'

interface Props {
  ass: string | null
  frameW: number
  frameH: number
  /** Output seconds for a still frame (ignored when `video` is set). */
  time?: number
  video?: HTMLVideoElement | null
  /** Live drag offset in screen px (the script is re-fetched after saving). */
  offset?: { x: number; y: number }
  className?: string
}

const EMPTY_ASS = '[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'

let fontUrls: Promise<string[]> | null = null

/** Bundled font URLs (loaded once): the editor uses exactly the files libass gets in the export. */
function loadFonts(): Promise<string[]> {
  const client = useEngineStore.getState().client
  if (!client) return Promise.resolve([])
  fontUrls ??= client
    .listFonts()
    .then((fonts) => fonts.map((f) => client.fontUrl(f.file)))
    .catch(() => {
      fontUrls = null
      return []
    })
  return fontUrls
}

export function AssCanvas({ ass, frameW, frameH, time = 0, video, offset, className }: Props) {
  const box = useRef<HTMLDivElement>(null)
  const inst = useRef<JASSUBType | null>(null)
  const ready = useRef<Promise<void> | null>(null)
  const state = useRef({ ass, frameW, frameH, time, video })
  state.current = { ass, frameW, frameH, time, video }

  const draw = (t: number, repaint = true) => {
    const i = inst.current
    if (!i || !ready.current) return
    const { frameW: width, frameH: height } = state.current
    void ready.current
      .then(() => i.manualRender({ mediaTime: t, width, height, expectedDisplayTime: performance.now() }, repaint))
      .catch((err: unknown) => notifyError(err, 'subtitles.render', { once: 'subtitles.render' }))
  }

  // create once per mount (a canvas can be transferred to the worker only once)
  useEffect(() => {
    const host = box.current
    if (!host) return
    let disposed = false
    const canvas = document.createElement('canvas')
    canvas.style.width = '100%'
    canvas.style.height = '100%'
    canvas.style.display = 'block'
    host.appendChild(canvas)
    void (async () => {
      try {
        const [{ default: JASSUB }, fonts] = await Promise.all([import('jassub'), loadFonts()])
        if (disposed) return
        const i = new JASSUB({ canvas, subContent: state.current.ass || EMPTY_ASS, fonts, queryFonts: false, workerUrl: jassubWorkerUrl })
        inst.current = i
        ready.current = i.ready
        const v = state.current.video
        draw(v ? v.currentTime : state.current.time)
      } catch (err) {
        console.warn('JASSUB unavailable', err) // jsdom / no WebAssembly: overlays still work, text is not drawn
      }
    })()
    return () => {
      disposed = true
      const i = inst.current
      inst.current = null
      ready.current = null
      if (i) void i.destroy().catch(() => undefined) // unmounting: a failed worker teardown has no consequences
      canvas.remove()
    }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // new script
  useEffect(() => {
    const i = inst.current
    if (!i || !ready.current) return
    void ready.current
      .then(async () => {
        await i.renderer.setTrack(ass || EMPTY_ASS)
        draw(state.current.video ? state.current.video.currentTime : state.current.time)
      })
      .catch((err: unknown) => notifyError(err, 'subtitles.track', { once: 'subtitles.track' }))
  }, [ass]) // eslint-disable-line react-hooks/exhaustive-deps

  // still frame time / frame size
  useEffect(() => {
    if (!video) draw(time)
  }, [time, frameW, frameH, video]) // eslint-disable-line react-hooks/exhaustive-deps

  // follow the video frame by frame
  useEffect(() => {
    if (!video) return
    let handle = 0
    let alive = true
    const onFrame = (_now: number, meta: VideoFrameCallbackMetadata) => {
      if (!alive) return
      draw(meta.mediaTime, false)
      handle = video.requestVideoFrameCallback(onFrame)
    }
    handle = video.requestVideoFrameCallback?.(onFrame) ?? 0
    const onSeek = () => draw(video.currentTime)
    video.addEventListener('seeked', onSeek)
    video.addEventListener('pause', onSeek)
    video.addEventListener('loadeddata', onSeek)
    return () => {
      alive = false
      if (handle) video.cancelVideoFrameCallback?.(handle)
      video.removeEventListener('seeked', onSeek)
      video.removeEventListener('pause', onSeek)
      video.removeEventListener('loadeddata', onSeek)
    }
  }, [video]) // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div
      ref={box}
      data-testid="ass-canvas"
      className={'pointer-events-none absolute inset-0 ' + (className ?? '')}
      style={offset ? { transform: `translate(${offset.x}px, ${offset.y}px)` } : undefined}
    />
  )
}
