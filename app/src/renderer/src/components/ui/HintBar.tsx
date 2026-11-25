import type { ReactNode } from 'react'
import { Lightbulb } from 'lucide-react'

/** Hint plate shown at the bottom of every screen. */
export function HintBar({ children }: { children: ReactNode }) {
  return (
    <div className="flex items-center gap-3 rounded-xl border border-border bg-surface/60 px-4 py-3 text-sm text-muted">
      <Lightbulb className="size-4 shrink-0 text-accent" aria-hidden />
      <span>{children}</span>
    </div>
  )
}
