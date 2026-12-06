// Background music in the editor preview: an <audio> element that follows the player.
// The proxy video has no music (volume changes need no new proxy); the ducking envelope
// comes from the engine, the same one the export's ffmpeg volume expression is built from.
import { useEffect, useRef } from 'react'
import { musicUrl } from '../../api/engineClient'
import { logWarn } from '../../lib/notify'
import { gainAt, useEditorStore } from '../../store/editor'

/** Resync when the music drifts this far from the player (seconds). */
const DRIFT_PLAYING_S = 0.25
const DRIFT_PAUSED_S = 0.05

export function MusicTrack({ projectId, playing }: { projectId: string; playing: boolean }) {
  const music = useEditorStore((s) => s.doc?.edit.music ?? null)
  const envelope = useEditorStore((s) => s.view?.music_envelope)
  const length = useEditorStore((s) => s.view?.music_length ?? null)
  const now = useEditorStore((s) => s.t)
  const ref = useRef<HTMLAudioElement>(null)

  useEffect(() => {
    const a = ref.current
    if (!a || !music) return
    a.volume = Math.min(1, Math.max(0, music.volume * gainAt(envelope ?? [], now)))
    const pos = music.offset + now
    const expected = length ? pos % length : pos
    if (Math.abs(a.currentTime - expected) > (playing ? DRIFT_PLAYING_S : DRIFT_PAUSED_S)) a.currentTime = expected
  }, [now, music, envelope, length, playing])

  const asset = music?.asset
  useEffect(() => {
    const a = ref.current
    if (!a || !asset) return
    if (!playing) {
      a.pause()
      return
    }
    const started = a.play() as Promise<void> | undefined
    started?.catch((err: unknown) => logWarn('editor.music', 'music playback did not start', err))
  }, [playing, asset])

  if (!music) return null
  return <audio ref={ref} data-testid="editor-music" src={musicUrl(projectId, music.asset)} loop preload="auto" />
}
