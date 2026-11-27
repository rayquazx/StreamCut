import type { ReactNode } from 'react'
import { HintBar } from '../components/ui'

interface ScreenLayoutProps {
  title: string
  subtitle: string
  hint: string
  actions?: ReactNode
  children: ReactNode
}

/** Common screen frame: title row, scrollable content, hint plate at the bottom. */
export function ScreenLayout({ title, subtitle, hint, actions, children }: ScreenLayoutProps) {
  return (
    <div className="flex h-full flex-col gap-6 overflow-y-auto p-8">
      <div className="flex items-end justify-between gap-4">
        <div>
          <h2 className="text-2xl font-semibold tracking-tight">{title}</h2>
          <p className="mt-1 text-sm text-muted">{subtitle}</p>
        </div>
        {actions}
      </div>
      <div className="flex-1">{children}</div>
      <HintBar>{hint}</HintBar>
    </div>
  )
}

/** Placeholder block for features scheduled in later stages. */
