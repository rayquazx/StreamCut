// Design tokens for code that cannot use Tailwind classes (canvas drawing): read the CSS variables of
// styles/index.css (@theme), so the timeline and the rest of the UI share one palette.

/** The value of --color-<name>, or the fallback (tests, no stylesheet). */
export function themeColor(name: string, fallback: string): string {
  if (typeof document === 'undefined') return fallback
  const v = getComputedStyle(document.documentElement).getPropertyValue(`--color-${name}`).trim()
  return v || fallback
}

/** '#a78bfa' + 0.75 -> 'rgba(167, 139, 250, 0.750)'; other CSS colours are mixed with transparent. */
export function withAlpha(color: string, alpha: number): string {
  const a = Math.min(Math.max(alpha, 0), 1)
  const m = /^#([0-9a-f]{6})$/i.exec(color.trim())
  if (m) {
    const n = parseInt(m[1], 16)
    return `rgba(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255}, ${a.toFixed(3)})`
  }
  return `color-mix(in srgb, ${color} ${Math.round(a * 100)}%, transparent)`
}
