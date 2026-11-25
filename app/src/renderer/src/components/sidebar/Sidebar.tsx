import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Check, Clock, FolderOpen, Scissors, Settings } from 'lucide-react'
import { STEPS, stepOf, useNavigation, type Screen } from '../../store/navigation'
import { cn } from '../ui'
import { BatchProgress } from './BatchProgress'
import { EngineStatusPanel } from './EngineStatusPanel'

export function Sidebar() {
  const { t } = useTranslation()
  const { screen, go } = useNavigation()
  const currentStep = stepOf(screen)
  const currentIndex = currentStep ? STEPS.indexOf(currentStep) : -1

  return (
    <aside className="flex w-64 shrink-0 flex-col gap-4 border-r border-border bg-bg px-4 pb-4">
      {/* Logo row doubles as a window drag area (frameless window). */}
      <div className="app-drag flex h-14 items-center gap-2.5 pl-1 [.platform-darwin_&]:pl-[72px]">
        <div className="grid size-8 place-items-center rounded-ctl bg-accent-gradient">
          <Scissors className="size-4 text-white" aria-hidden />
        </div>
        <span className="text-base font-bold tracking-tight">{t('app.name')}</span>
      </div>

      <div className="rounded-xl border border-border bg-surface px-3 py-2.5">
        <div className="text-[11px] uppercase tracking-wider text-subtle">{t('project.label')}</div>
        <div className="mt-0.5 flex items-center gap-2">
          <FolderOpen className="size-4 text-muted" aria-hidden />
          <span className="truncate text-sm font-medium">{t('project.untitled')}</span>
        </div>
        <div className="mt-0.5 text-xs text-subtle">{t('project.notSaved')}</div>
      </div>

      <nav aria-label={t('nav.steps')}>
        <div className="mb-2 px-1 text-[11px] uppercase tracking-wider text-subtle">{t('nav.steps')}</div>
        <ol className="flex flex-col gap-1">
          {STEPS.map((step, i) => {
            const active = step === currentStep
            const done = currentIndex > i
            return (
              <li key={step}>
                <button
                  type="button"
                  onClick={() => go(step)}
                  aria-current={active ? 'step' : undefined}
                  className={cn(
                    'flex w-full items-center gap-3 rounded-ctl px-2.5 py-2 text-left text-sm transition',
                    active ? 'bg-surface-2 text-fg' : 'text-muted hover:bg-surface hover:text-fg',
                  )}
                >
                  <span
                    className={cn(
                      'num grid size-6 shrink-0 place-items-center rounded-full text-xs',
                      active ? 'bg-accent-gradient text-white' : done ? 'bg-success/20 text-success' : 'bg-surface-3',
                    )}
                  >
                    {done ? <Check className="size-3.5" aria-hidden /> : i + 1}
                  </span>
                  {t(`nav.${step}`)}
                </button>
              </li>
            )
          })}
        </ol>
      </nav>

      <BatchProgress />

      <div className="mt-auto flex flex-col gap-1">
        <NavItem screen="history" icon={<Clock className="size-4" aria-hidden />} />
        <NavItem screen="settings" icon={<Settings className="size-4" aria-hidden />} />
        <EngineStatusPanel />
      </div>
    </aside>
  )
}

function NavItem({ screen, icon }: { screen: Screen; icon: ReactNode }) {
  const { t } = useTranslation()
  const { screen: current, go } = useNavigation()
  const active = current === screen
  return (
    <button
      type="button"
      onClick={() => go(screen)}
      aria-current={active ? 'page' : undefined}
      className={cn(
        'flex items-center gap-3 rounded-ctl px-2.5 py-2 text-sm transition',
        active ? 'bg-surface-2 text-fg' : 'text-muted hover:bg-surface hover:text-fg',
      )}
    >
      {icon}
      {t(`nav.${screen}`)}
    </button>
  )
}
