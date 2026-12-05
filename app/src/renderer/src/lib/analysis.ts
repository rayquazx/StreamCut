// Engine analysis stages -> the 4 steps shown in the UI.
import type { MomentCategory, TaskInfo } from '@streamcut/shared'
import type { BadgeTone } from '../components/ui'

export const ENGINE_STAGES = ['models', 'transcribe', 'audio', 'text', 'chat', 'timeline', 'classify', 'scoring'] as const

export const UI_STEPS = [
  { key: 'transcribe', stages: ['models', 'transcribe'] },
  { key: 'audio', stages: ['audio'] },
  { key: 'chat', stages: ['text', 'chat'] },
  { key: 'scoring', stages: ['timeline', 'classify', 'scoring'] },
] as const

export type UiStepKey = (typeof UI_STEPS)[number]['key']
export type StepState = 'done' | 'active' | 'pending'

export function stepStates(task: TaskInfo | undefined): Record<UiStepKey, StepState> {
  const out = {} as Record<UiStepKey, StepState>
  if (task?.status === 'done') {
    for (const s of UI_STEPS) out[s.key] = 'done'
    return out
  }
  const current = ENGINE_STAGES.indexOf((task?.stage ?? 'models') as (typeof ENGINE_STAGES)[number])
  for (const s of UI_STEPS) {
    const idx = s.stages.map((st) => ENGINE_STAGES.indexOf(st))
    out[s.key] = current > Math.max(...idx) ? 'done' : idx.includes(current) ? 'active' : 'pending'
  }
  return out
}

export const CATEGORY_EMOJI: Record<MomentCategory, string> = { funny: '😂', rage: '😡', sad: '😢', hype: '🔥', wholesome: '🥰' }
export const CATEGORY_TONE: Record<MomentCategory, BadgeTone> = { funny: 'funny', rage: 'rage', sad: 'sad', hype: 'hype', wholesome: 'wholesome' }
export const CATEGORY_BAR: Record<MomentCategory, string> = { funny: 'bg-funny', rage: 'bg-rage', sad: 'bg-sad', hype: 'bg-hype', wholesome: 'bg-wholesome' }

/** "1:02:03" / "4:05" for timecodes. */
export function timecode(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const pad = (n: number) => String(n).padStart(2, '0')
  return h ? `${h}:${pad(m)}:${pad(s % 60)}` : `${m}:${pad(s % 60)}`
}

/** "1:02:03", "4:05", "95" or "4:05.5" -> seconds; null when it is not a timecode. */
export function parseTimecode(text: string): number | null {
  const parts = text.trim().replace(',', '.').split(':')
  if (!parts[0] || parts.length > 3 || parts.some((p) => !/^\d+(\.\d+)?$/.test(p))) return null
  const nums = parts.map(Number)
  if (nums.slice(1).some((n) => n >= 60)) return null
  return nums.reduce((acc, n) => acc * 60 + n, 0)
}
