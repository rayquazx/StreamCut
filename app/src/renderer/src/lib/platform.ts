// Instant, offline platform guess for chip highlighting while typing.
// The engine (source/platforms.py) does the authoritative parsing.
import type { Platform } from '@streamcut/shared'

export const PLATFORMS: Platform[] = ['twitch', 'youtube', 'kick']

export function platformOfUrl(raw: string): Platform | null {
  const text = raw.trim()
  if (!text || /\s/.test(text)) return null
  let host: string
  try {
    host = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(text) ? text : `https://${text}`).hostname.toLowerCase()
  } catch {
    return null
  }
  host = host.replace(/^(www|m|music)\./, '')
  if (host === 'youtu.be' || host === 'youtube.com' || host === 'youtube-nocookie.com') return 'youtube'
  if (host === 'twitch.tv' || host.endsWith('.twitch.tv')) return 'twitch'
  if (host === 'kick.com') return 'kick'
  return null
}

/** Something worth sending to the engine for a probe. */
export function looksLikeLink(raw: string): boolean {
  return platformOfUrl(raw) !== null
}

/** Every supported link in pasted text: one per line, separated by spaces, or glued together
 * (an <input type="url"> drops line breaks: "https://a…https://b…"). Duplicates are removed. */
export function extractLinks(text: string): string[] {
  const parts = text.split(/\s+/).flatMap((chunk) => chunk.split(/(?=https?:\/\/)/i))
  return [...new Set(parts.map((p) => p.trim()).filter(looksLikeLink))]
}
