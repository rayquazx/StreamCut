import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Construction } from 'lucide-react'
import { Badge, Card, HintBar } from '../components/ui'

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
export function StubCard({ text, stage, children }: { text: string; stage: number; children?: ReactNode }) {
  const { t } = useTranslation()
  return (
    <Card className="flex min-h-64 flex-col items-center justify-center gap-4 border-dashed text-center">
      <div className="grid size-12 place-items-center rounded-xl bg-surface-2">
        <Construction className="size-5 text-muted" aria-hidden />
      </div>
      <p className="max-w-md text-sm text-muted">{text}</p>
      <Badge tone="accent">{t('common.comingInStage', { stage })}</Badge>
      {children}
    </Card>
  )
}
