import { useTranslation } from 'react-i18next'
import { ArrowRight, CheckCircle2, RotateCw, TriangleAlert, X } from 'lucide-react'
import { Button, ProgressBar } from '../../components/ui'
import { TaskActivity } from '../../components/TaskActivity'
import { errorText } from '../../lib/errors'
import { etaParts, formatBytes } from '../../lib/format'
import { isActive, useEngineStore } from '../../store/engine'
import { selectProjectTask, useProjectStore } from '../../store/project'
import { useNavigation } from '../../store/navigation'
import { useSourceStore } from '../../store/source'

/** Cancel a stuck task, wait until the engine has really stopped it, then start the project again. */
async function restart(taskId: string, cancel: (id: string) => Promise<void>, retry: () => Promise<void>) {
  await cancel(taskId)
  const deadline = Date.now() + 15_000
  while (Date.now() < deadline) {
    const task = useEngineStore.getState().tasks[taskId]
    if (!task || !isActive(task)) break
    await new Promise((r) => setTimeout(r, 250))
  }
  await retry()
}

/** Progress / result of the current project's pipeline (download or import). */
export function ProjectTaskPanel() {
  const { t, i18n } = useTranslation()
  const lang = i18n.language
  const project = useProjectStore((s) => s.current)
  const task = useEngineStore((s) => selectProjectTask(s.tasks, project))
  const { cancel, retry, starting } = useSourceStore()
  const go = useNavigation((s) => s.go)
  if (!project) return null

  if (task && isActive(task)) {
    const tr = task.transfer
    const eta = etaParts(tr?.eta_s)
    const stage = task.stage ?? (task.kind === 'download' ? 'download' : 'audio')
    return (
      <div className="flex flex-col gap-3 rounded-xl bg-surface-2 p-4" data-testid="task-panel">
        <div className="flex items-center justify-between gap-3 text-sm">
          <span className="font-medium">{t(`screens.source.task.stage.${stage}`, { defaultValue: stage })}</span>
          <span className="num text-muted">{Math.round(task.progress * 100)} %</span>
        </div>
        <ProgressBar value={task.progress} className="h-2" />
        <div className="flex items-center justify-between gap-3 text-xs text-muted">
          <span className="num flex flex-wrap gap-x-3">
            {tr && (
              <span>
                {formatBytes(tr.downloaded_bytes, lang)}
                {tr.total_bytes ? ` ${t('screens.source.task.of')} ${formatBytes(tr.total_bytes, lang)}` : ''}
              </span>
            )}
            {tr?.speed_bps ? <span>{t('units.perSecond', { size: formatBytes(tr.speed_bps, lang) })}</span> : null}
            {eta && <span>{t(`eta.${eta.unit}`, { count: eta.count })}</span>}
          </span>
          <Button variant="ghost" size="sm" onClick={() => void cancel(task.id)}>
            <X className="size-3.5" aria-hidden />
            {t('common.cancel')}
          </Button>
        </div>
        <TaskActivity
          task={task}
          onCancel={() => void cancel(task.id)}
          onRetry={() => void restart(task.id, cancel, retry)}
        />
      </div>
    )
  }

  if (project.status === 'ready') {
    const chat = project.paths?.chat ? t('screens.source.task.readyChat') : ''
    return (
      <div className="flex items-center justify-between gap-3 rounded-xl border border-success/30 bg-success/10 p-4">
        <div className="flex items-center gap-2 text-sm text-success">
          <CheckCircle2 className="size-4 shrink-0" aria-hidden />
          {t('screens.source.task.ready', { chat })}
        </div>
        <Button variant="primary" size="sm" onClick={() => go('moments')}>
          {t('screens.source.task.toMoments')}
          <ArrowRight className="size-3.5" aria-hidden />
        </Button>
      </div>
    )
  }

  const failed = project.status === 'failed'
  const message = failed
    ? project.error
      ? errorText(t, { code: project.error.code }, lang)
      : t('screens.source.task.failed')
    : project.status === 'cancelled'
      ? t('screens.source.task.cancelled')
      : t('screens.source.task.interrupted')
  return (
    <div
      className={`flex items-center justify-between gap-3 rounded-xl border p-4 ${failed ? 'border-danger/30 bg-danger/10' : 'border-warning/30 bg-warning/10'}`}
    >
      <div className={`flex items-start gap-2 text-sm ${failed ? 'text-danger' : 'text-warning'}`}>
        <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
        <span>{message}</span>
      </div>
      <Button variant="secondary" size="sm" disabled={starting} onClick={() => void retry()}>
        <RotateCw className="size-3.5" aria-hidden />
        {failed ? t('common.retry') : t('screens.source.task.resume')}
      </Button>
    </div>
  )
}
