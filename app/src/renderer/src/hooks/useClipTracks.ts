// Editor timeline tracks (waveform, chat activity, word boundaries) for a source range.
// Loads the range with a margin and refetches only when the visible window leaves it.
import { useEffect, useState } from 'react'
import type { ClipTracks } from '@streamcut/shared'
import { logWarn } from '../lib/notify'
import { useEngineStore } from '../store/engine'

export const TRACKS_MARGIN_S = 30

export function covers(tr: ClipTracks | null, start: number, end: number): boolean {
  return !!tr && tr.start <= Math.max(0, start) + 1e-6 && tr.end >= end - 1e-6
}

export function useClipTracks(projectId: string | null, start: number, end: number): ClipTracks | null {
  const client = useEngineStore((s) => s.client)
  const [tracks, setTracks] = useState<ClipTracks | null>(null)
  const need = !covers(tracks, start, end)

  useEffect(() => {
    setTracks(null) // another project: drop the old tracks
  }, [projectId])

  useEffect(() => {
    if (!client || !projectId || !need || end <= start) return
    let alive = true
    const from = Math.max(0, start - TRACKS_MARGIN_S)
    client.getTracks(projectId, from, end + TRACKS_MARGIN_S).then(
      (tr) => alive && setTracks(tr),
      // the timeline still works without the tracks (no audio file, old project)
      (err) => logWarn('editor.tracks', 'timeline tracks unavailable', err),
    )
    return () => {
      alive = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- refetch only when the window leaves the loaded range
  }, [client, projectId, need])

  return tracks
}
