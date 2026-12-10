import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Check, Clock, FolderOpen, Library, Lock, Radio, Scissors, Settings } from 'lucide-react'
import { useSourceStatus } from '../../hooks/useSourceStatus'
import { isActive, useEngineStore } from '../../store/engine'
import { useExportStore } from '../../store/export'
import { useMomentsStore } from '../../store/moments'
import { STEPS, stepOf, useNavigation, type Screen } from '../../store/navigation'
import { isProjectReady, useProjectStore } from '../../store/project'
import { cn } from '../ui'
import { QueuePanel } from './QueuePanel'
import { EngineStatusPanel } from './EngineStatusPanel'

export function Sidebar() {
  const { t } = useTranslation()
  const { screen, go } = useNavigation()
  const currentStep = stepOf(screen)
  const currentIndex = currentStep ? STEPS.indexOf(currentStep) : -1
  const project = useProjectStore((st) => st.current)
  const ready = isProjectReady(project)
  const sourceStatus = useSourceStatus()
  const momentsCount = useMomentsStore((st) => (st.ready ? st.moments.length : null))
  const selectedCount = useMomentsStore((st) => st.moments.filter((m) => m.selected).length)
  const analysisTask = useEngineStore((st) =>
    Object.values(st.tasks).find((x) => x.kind === 'analysis' && x.ref === project?.id && isActive(x)),
  )
  const momentsSub = analysisTask
    ? t('momentsStep.analysing', { percent: Math.round(analysisTask.progress * 100) })
    : momentsCount != null
      ? t('momentsStep.summary', { count: momentsCount, selected: selectedCount })
      : null
  const exportTask = useEngineStore((st) =>
    Object.values(st.tasks).find((x) => x.kind === 'export' && x.ref === project?.id && isActive(x)),
  )
  const exportJobs = useExportStore((st) => (st.projectId === project?.id ? st.state?.jobs : undefined))
  const exportSub = exportTask
    ? t('exportStep.running', { percent: Math.round(exportTask.progress * 100) })
    : exportJobs?.some((j) => j.status === 'done')
      ? t('exportStep.summary', { done: exportJobs.filter((j) => j.status === 'done').length, total: exportJobs.length })
      : null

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
          <span className="truncate text-sm font-medium" title={project?.name}>
            {project?.name ?? t('project.untitled')}
          </span>
        </div>
        <div className="mt-0.5 text-xs text-subtle">
          {project ? t(`project.status.${project.status}`) : t('project.notSaved')}
        </div>
      </div>

      <nav aria-label={t('nav.steps')}>
        <div className="mb-2 px-1 text-[11px] uppercase tracking-wider text-subtle">{t('nav.steps')}</div>
        <ol className="flex flex-col gap-1">
          {STEPS.map((step, i) => {
            const active = step === currentStep
            const locked = step !== 'source' && !ready
            const done = step === 'source' ? sourceStatus?.state === 'ready' : currentIndex > i
            const sub =
              step === 'source' && sourceStatus
                ? t(`sourceStep.${sourceStatus.state}`, { percent: sourceStatus.percent ?? 0 })
                : step === 'moments' && !locked
                  ? momentsSub
                  : step === 'export' && !locked
                    ? exportSub
                    : null
            return (
              <li key={step}>
                <button
                  type="button"
                  onClick={() => go(step)}
                  disabled={locked}
                  title={locked ? t('nav.lockedHint') : undefined}
                  aria-current={active ? 'step' : undefined}
                  className={cn(
                    'flex w-full items-center gap-3 rounded-ctl px-2.5 py-2 text-left text-sm transition disabled:cursor-not-allowed disabled:opacity-40',
                    active ? 'bg-surface-2 text-fg' : 'text-muted enabled:hover:bg-surface enabled:hover:text-fg',
                  )}
                >
                  <span
                    className={cn(
                      'num grid size-6 shrink-0 place-items-center rounded-full text-xs',
                      active ? 'bg-accent-gradient text-white' : done ? 'bg-success/20 text-success' : 'bg-surface-3',
                    )}
                  >
                    {done && !active ? <Check className="size-3.5" aria-hidden /> : i + 1}
                  </span>
                  <span className="flex min-w-0 flex-col">
                    <span>{t(`nav.${step}`)}</span>
                    {sub && (
                      <span className="num truncate text-[11px] text-subtle" data-testid={`${step}-step-status`}>
                        {sub}
                      </span>
                    )}
                  </span>
                  {locked && <Lock className="ml-auto size-3.5 text-subtle" aria-hidden />}
                </button>
              </li>
            )
          })}
        </ol>
      </nav>

      <QueuePanel />

      <div className="mt-auto flex flex-col gap-1">
        <NavItem screen="library" icon={<Library className="size-4" aria-hidden />} />
        <NavItem screen="channels" icon={<Radio className="size-4" aria-hidden />} />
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
