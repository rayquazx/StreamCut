import { cn } from './cn'

export type DotTone = 'success' | 'warning' | 'danger' | 'neutral'

const tones: Record<DotTone, string> = {
  success: 'bg-success',
  warning: 'bg-warning animate-pulse',
  danger: 'bg-danger',
  neutral: 'bg-subtle',
}

export function StatusDot({ tone }: { tone: DotTone }) {
  return <span className={cn('inline-block size-2 shrink-0 rounded-full', tones[tone])} aria-hidden />
}
