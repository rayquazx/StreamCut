// streamcut-media:// — safe local video playback for the renderer.
// URL: streamcut-media://project/<encoded project id>/video
//      streamcut-media://project/<id>/proxy/<moment id>/<proxy key>   (editor preview)
//      streamcut-media://project/<id>/music/<music asset>              (editor background music)
// The file path is never taken from the URL: main asks the engine for the
// project and serves only that project's source video (with HTTP Range, so
// <video> can seek). Anything else -> 403/404.
import { createReadStream, statSync } from 'node:fs'
import { basename, extname } from 'node:path'
import { Readable } from 'node:stream'
import { SUPPORTED_VIDEO_EXTENSIONS } from '@streamcut/shared'

export const MEDIA_SCHEME = 'streamcut-media'

const MIME: Record<string, string> = {
  '.mp4': 'video/mp4',
  '.mov': 'video/quicktime',
  '.webm': 'video/webm',
  '.mkv': 'video/x-matroska',
  '.ts': 'video/mp2t',
  '.m2ts': 'video/mp2t',
  '.avi': 'video/x-msvideo',
  '.flv': 'video/x-flv',
  '.mp3': 'audio/mpeg',
  '.wav': 'audio/wav',
  '.m4a': 'audio/mp4',
  '.aac': 'audio/aac',
  '.ogg': 'audio/ogg',
  '.opus': 'audio/ogg',
  '.flac': 'audio/flac',
}

export type MediaTarget =
  | { id: string; kind: 'video' }
  | { id: string; kind: 'proxy'; momentId: string; key: string }
  | { id: string; kind: 'music'; name: string }

// moment ids and proxy keys are plain tokens (e.g. "funny-111", 16 hex chars)
const SAFE_PART = /^[A-Za-z0-9_-]{1,80}$/
// music assets the engine created: music-<ms>.<ext>
const MUSIC_NAME = /^music-[A-Za-z0-9_-]{1,80}.(mp3|wav|m4a|aac|ogg|opus|flac)$/

/** Project id from a media URL of the source video, or null if the URL is not an allowed shape. */
export function parseMediaUrl(raw: string): string | null {
  const target = parseMediaTarget(raw)
  return target?.kind === 'video' ? target.id : null
}

/** What a media URL asks for (source video or an editor proxy), or null if it is not an allowed shape. */
export function parseMediaTarget(raw: string): MediaTarget | null {
  let url: URL
  try {
    url = new URL(raw)
  } catch {
    return null
  }
  if (url.protocol !== `${MEDIA_SCHEME}:` || url.hostname !== 'project') return null
  const parts = url.pathname.split('/').filter(Boolean)
  const isVideo = parts.length === 2 && parts[1] === 'video'
  const isProxy = parts.length === 4 && parts[1] === 'proxy' && SAFE_PART.test(parts[2]) && SAFE_PART.test(parts[3])
  const isMusic = parts.length === 3 && parts[1] === 'music' && MUSIC_NAME.test(parts[2])
  if (!isVideo && !isProxy && !isMusic) return null
  let id: string
  try {
    id = decodeURIComponent(parts[0])
  } catch {
    return null
  }
  if (!id || id === '.' || id === '..' || /[\\/]/.test(id)) return null
  if (isMusic) return { id, kind: 'music', name: parts[2] }
  return isVideo ? { id, kind: 'video' } : { id, kind: 'proxy', momentId: parts[2], key: parts[3] }
}

/** "bytes=a-b" -> inclusive [start, end] within size, or null for invalid/unsatisfiable. */
export function parseRange(header: string | null, size: number): [number, number] | null {
  if (!header) return null
  const m = /^bytes=(\d*)-(\d*)$/.exec(header.trim())
  if (!m || (m[1] === '' && m[2] === '')) return null
  let start: number
  let end: number
  if (m[1] === '') {
    const suffix = Number(m[2])
    start = Math.max(0, size - suffix)
    end = size - 1
  } else {
    start = Number(m[1])
    end = m[2] === '' ? size - 1 : Math.min(Number(m[2]), size - 1)
  }
  if (start > end || start >= size) return null
  return [start, end]
}

export function isPlayableVideo(path: string): boolean {
  const ext = extname(path).toLowerCase().slice(1)
  return (SUPPORTED_VIDEO_EXTENSIONS as readonly string[]).includes(ext)
}

export interface EngineAccess {
  url: string | null
  token: string | null
}

/** Absolute path of the requested file, from the project the engine reports (the source of truth). */
async function targetPath(engine: EngineAccess, target: MediaTarget, fetchFn: typeof fetch): Promise<string | null> {
  if (!engine.url || !engine.token) return null
  if (target.kind === 'music') {
    const r = await fetchFn(
      `${engine.url}/projects/${encodeURIComponent(target.id)}/music-file?name=${encodeURIComponent(target.name)}`,
      { headers: { 'X-Engine-Token': engine.token } },
    )
    if (!r.ok) return null
    return ((await r.json()) as { path: string }).path
  }
  if (target.kind === 'proxy') {
    // the cache may live in a shared folder (Settings): ask the engine where the proxy is
    const r = await fetchFn(
      `${engine.url}/projects/${encodeURIComponent(target.id)}/clips/${target.momentId}/proxy-file?key=${target.key}`,
      { headers: { 'X-Engine-Token': engine.token } },
    )
    if (!r.ok) return null
    return ((await r.json()) as { path: string }).path
  }
  const res = await fetchFn(`${engine.url}/projects/${encodeURIComponent(target.id)}`, {
    headers: { 'X-Engine-Token': engine.token },
  })
  if (!res.ok) return null
  const project = (await res.json()) as { dir: string; paths?: { video?: string | null; preview?: string | null } }
  // fast mode: no full video yet, the light <=360p preview plays on the Moments screen
  const video = project.paths?.video || project.paths?.preview
  if (!video) return null
  // Relative paths live inside the project folder.
  return /^([a-zA-Z]:[\\/]|[\\/])/.test(video) ? video : `${project.dir}/${video}`
}

export async function handleMediaRequest(
  request: Request,
  engine: EngineAccess,
  fetchFn: typeof fetch = fetch,
): Promise<Response> {
  const target = parseMediaTarget(request.url)
  if (!target) return new Response('forbidden', { status: 403 })
  const path = await targetPath(engine, target, fetchFn).catch(() => null)
  const playable = target.kind === 'music' ? Boolean(path && MUSIC_NAME.test(basename(path))) : Boolean(path && isPlayableVideo(path))
  if (!path || !playable) return new Response('not found', { status: 404 })
  let size: number
  try {
    size = statSync(path).size
  } catch {
    return new Response('not found', { status: 404 })
  }
  const type = MIME[extname(path).toLowerCase()] ?? 'application/octet-stream'
  const rangeHeader = request.headers.get('range')
  const range = parseRange(rangeHeader, size)
  if (rangeHeader && !range) {
    return new Response(null, { status: 416, headers: { 'Content-Range': `bytes */${size}` } })
  }
  const [start, end] = range ?? [0, size - 1]
  const body = Readable.toWeb(createReadStream(path, { start, end })) as ReadableStream
  return new Response(body, {
    status: range ? 206 : 200,
    headers: {
      'Content-Type': type,
      'Content-Length': String(end - start + 1),
      'Accept-Ranges': 'bytes',
      ...(range ? { 'Content-Range': `bytes ${start}-${end}/${size}` } : {}),
    },
  })
}
