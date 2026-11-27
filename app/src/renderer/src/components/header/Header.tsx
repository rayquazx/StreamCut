import { useTranslation } from 'react-i18next'
import { useSourceStatus } from '../../hooks/useSourceStatus'
import { statusTone } from '../../lib/sourceStatus'
import { useNavigation } from '../../store/navigation'
import { useProjectStore } from '../../store/project'
import { useEngineStore } from '../../store/engine'
import { Badge } from '../ui'
import { SystemWidget } from './SystemWidget'

export function Header() {
  const { t } = useTranslation()
  const screen = useNavigation((s) => s.screen)
  const project = useProjectStore((s) => s.current)
  const status = useSourceStatus()
  // "done/total" as a string: a primitive selector re-renders only when the counts change
  const renderCounts = useEngineStore((s) => {
    const task = Object.values(s.tasks).find((x) => x.kind === 'export' && (x.status === 'running' || x.status === 'queued'))
    return task?.items ? task.items.filter((i) => i.status === 'done').length + '/' + task.items.length : null
  })
  const render = renderCounts ? { done: Number(renderCounts.split('/')[0]), total: Number(renderCounts.split('/')[1]) } : null

  return (
    // Right padding leaves room for the Windows caption buttons (titleBarOverlay).
    <header className="app-drag flex h-14 shrink-0 items-center justify-between gap-4 border-b border-border px-6 [.platform-win32_&]:pr-[150px]">
      <div className="flex min-w-0 items-center gap-3">
        <h1 className="truncate text-sm font-semibold text-fg" title={project?.name}>
          {project?.name ?? t('project.untitled')}
        </h1>
        {project && status && (
          <Badge tone={statusTone[status.state]}>
            {t(`sourceStep.${status.state}`, { percent: status.percent ?? 0 })}
          </Badge>
        )}
        <span className="truncate text-sm text-subtle">· {t(`nav.${screen}`)}</span>
        {render && (
          <span data-testid="render-status"><Badge tone="accent">{t('export.rendering', { done: render.done, total: render.total })}</Badge></span>
        )}
      </div>
      <SystemWidget />
    </header>
  )
}
