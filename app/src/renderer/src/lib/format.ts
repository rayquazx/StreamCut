// Number / size / time formatting for the UI (locale-aware decimal separator).

const UNITS: Record<string, string[]> = {
  ru: ['Б', 'КБ', 'МБ', 'ГБ', 'ТБ'],
  en: ['B', 'KB', 'MB', 'GB', 'TB'],
}

/** 1468006400 -> "1,4 ГБ" (ru) / "1.4 GB" (en). */
export function formatBytes(bytes: number | null | undefined, lang = 'ru'): string {
  if (bytes == null || !Number.isFinite(bytes) || bytes < 0) return '—'
  const units = UNITS[lang] ?? UNITS.en
  let value = bytes
  let i = 0
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024
    i++
  }
  const digits = i === 0 ? 0 : value >= 100 ? 0 : 1
  const num = new Intl.NumberFormat(lang, { maximumFractionDigits: digits, minimumFractionDigits: 0 }).format(value)
  return `${num} ${units[i]}`
}

/** 2772 -> "46:12", 3723 -> "1:02:03". */
/** Epoch seconds -> short local date ("3 дек. 2026"); empty when unknown. */
export function formatDate(epochS: number | null | undefined, lang = 'ru'): string {
  if (!epochS) return ''
  return new Intl.DateTimeFormat(lang, { day: 'numeric', month: 'short', year: 'numeric' }).format(new Date(epochS * 1000))
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return '—'
  const total = Math.round(seconds)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`
}

export type EtaParts = { unit: 'seconds' | 'minutes' | 'hours'; count: number }

/** Rounded ETA for "осталось ~3 мин". */
export function etaParts(seconds: number | null | undefined): EtaParts | null {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return null
  if (seconds < 60) return { unit: 'seconds', count: Math.max(1, Math.round(seconds)) }
  if (seconds < 3600) return { unit: 'minutes', count: Math.round(seconds / 60) }
  return { unit: 'hours', count: Math.round((seconds / 3600) * 10) / 10 }
}

/** "1080p60" etc. for a project / probe. */
export function qualityLabel(height?: number | null, fps?: number | null): string | null {
  if (!height) return null
  const f = fps ? Math.round(fps) : 0
  return `${height}p${f >= 50 ? f : ''}`
}
