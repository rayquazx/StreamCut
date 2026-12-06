import { useTranslation } from 'react-i18next'
import { Check, Loader2, RotateCw, Sparkles, TriangleAlert, X } from 'lucide-react'
import type { TaskInfo } from '@streamcut/shared'
import { Button, Card, ProgressBar, cn } from '../../components/ui'
import { UI_STEPS, stepStates } from '../../lib/analysis'
import { errorText } from '../../lib/errors'
import { etaParts, formatBytes } from '../../lib/format'
import { useEngineStore } from '../../store/engine'
import { useMomentsStore } from '../../store/moments'
import { useProjectStore } from '../../store/project'
import { GpuBoostHint } from '../AiCards'
import { useSettingsStore } from '../../store/settings'

/** Running analysis: 4 steps with progress, ETA and cancel. */
export function AnalysisProgress({ task }: { task: TaskInfo }) {
  const { t, i18n } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const states = stepStates(task)
  const eta = etaParts(task.eta_s)
  const downloading = task.stage === 'models' && task.transfer
  return (
    <Card className="flex flex-col gap-5" data-testid="analysis-progress">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h3 className="text-base font-semibold">{t('moments.analysis.running')}</h3>
          <p className="mt-1 text-sm text-muted">{t('moments.analysis.background')}</p>
        </div>
        <Button variant="ghost" size="sm" onClick={() => void client?.cancelTask(task.id)}>
          <X className="size-3.5" aria-hidden />
          {t('common.cancel')}
        </Button>
      </div>
      <ol className="grid grid-cols-4 gap-2">
        {UI_STEPS.map((s, i) => {
          const st = states[s.key]
          return (
            <li
              key={s.key}
              data-state={st}
              className={cn(
                'flex items-center gap-2 rounded-xl border px-3 py-2.5 text-sm',
                st === 'active' ? 'border-accent/50 bg-accent/10 text-fg' : st === 'done' ? 'border-border text-success' : 'border-border text-subtle',
              )}
            >
              <span className="grid size-5 shrink-0 place-items-center">
                {st === 'done' ? <Check className="size-4" aria-hidden /> : st === 'active' ? <Loader2 className="size-4 animate-spin text-accent" aria-hidden /> : <span className="num text-xs">{i + 1}</span>}
              </span>
              {t(`moments.analysis.step.${s.key}`)}
            </li>
          )
        })}
      </ol>
      <div>
        <ProgressBar value={task.progress} className="h-2" />
        <div className="num mt-2 flex justify-between text-xs text-muted">
          <span>
            {downloading
              ? t('moments.analysis.downloadingModel', {
                  done: formatBytes(task.transfer!.downloaded_bytes, i18n.language),
                  total: formatBytes(task.transfer!.total_bytes, i18n.language),
                })
              : t(`moments.analysis.stage.${task.stage ?? 'models'}`, { defaultValue: '' })}
          </span>
          <span>
            {Math.round(task.progress * 100)} %{eta ? ` · ${t(`eta.${eta.unit}`, { count: eta.count })}` : ''}
          </span>
        </div>
      </div>
    </Card>
  )
}

/** No analysis yet (or it stopped): start / resume. */
export function AnalysisStart() {
  const { t, i18n } = useTranslation()
  const project = useProjectStore((s) => s.current)
  const { startAnalysis, busy, error } = useMomentsStore()
  const model = useSettingsStore((s) => s.whisperModel)
  const a = project?.analysis
  const stopped = a && (a.status === 'failed' || a.status === 'cancelled' || a.status === 'interrupted')
  return (
    <Card className="flex flex-col items-start gap-4">
      {stopped ? (
        <div className={cn('flex items-start gap-2 text-sm', a.status === 'failed' ? 'text-danger' : 'text-warning')}>
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span>
            {a.status === 'failed' && a.error ? errorText(t, { code: a.error.code }, i18n.language) : t(`moments.analysis.${a.status}`)}
          </span>
        </div>
      ) : (
        <div className="flex items-center gap-3">
          <div className="grid size-11 place-items-center rounded-xl bg-accent-gradient">
            <Sparkles className="size-5 text-white" aria-hidden />
          </div>
          <div>
            <h3 className="text-base font-semibold">{t('moments.analysis.title')}</h3>
            <p className="text-sm text-muted">{t('moments.analysis.description')}</p>
          </div>
        </div>
      )}
      <p className="text-xs text-subtle">{t('moments.analysis.modelNote', { model })}</p>
      <GpuBoostHint />
      <Button variant="primary" size="lg" disabled={busy || !project} onClick={() => void startAnalysis(model)}>
        {stopped ? <RotateCw className="size-4" aria-hidden /> : <Sparkles className="size-4" aria-hidden />}
        {stopped ? t('moments.analysis.resume') : t('moments.analysis.start')}
      </Button>
      {error && <p className="text-sm text-danger">{errorText(t, error, i18n.language)}</p>}
    </Card>
  )
}
