import type { ReactNode } from 'react'
import { cn } from './cn'

export type BadgeTone = 'neutral' | 'accent' | 'success' | 'warning' | 'danger' | 'funny' | 'rage' | 'sad' | 'hype' | 'wholesome'

const tones: Record<BadgeTone, string> = {
  neutral: 'bg-surface-3 text-muted',
  accent: 'bg-accent/15 text-accent',
  success: 'bg-success/15 text-success',
  warning: 'bg-warning/15 text-warning',
  danger: 'bg-danger/15 text-danger',
  funny: 'bg-funny/15 text-funny',
  rage: 'bg-rage/15 text-rage',
  sad: 'bg-sad/15 text-sad',
  hype: 'bg-hype/15 text-hype',
  wholesome: 'bg-wholesome/15 text-wholesome',
}

export function Badge({ tone = 'neutral', children }: { tone?: BadgeTone; children: ReactNode }) {
  return (
    <span className={cn('inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium', tones[tone])}>
      {children}
    </span>
  )
}
