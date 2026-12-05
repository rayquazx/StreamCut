import { useTranslation } from 'react-i18next'
import { useShallow } from 'zustand/react/shallow'
import { selectActiveTasks, useEngineStore } from '../../store/engine'
import { ProgressBar } from '../ui'

export function BatchProgress() {
  const { t } = useTranslation()
  const active = useEngineStore(useShallow(selectActiveTasks))
  const overall = active.length ? active.reduce((sum, task) => sum + task.progress, 0) / active.length : 0

  return (
    <section className="rounded-xl border border-border bg-surface px-3 py-3" aria-label={t('batch.title')}>
      <div className="flex items-center justify-between text-xs">
        <span className="font-medium text-fg">{t('batch.title')}</span>
        {active.length > 0 && <span className="num text-muted">{Math.round(overall * 100)}%</span>}
      </div>
      {active.length > 0 ? (
        <>
          <ProgressBar value={overall} className="mt-2" />
          <div className="mt-2 text-xs text-muted">{t('batch.running', { count: active.length })}</div>
        </>
      ) : (
        <div className="mt-1.5 text-xs text-subtle">{t('batch.idle')}</div>
      )}
    </section>
  )
}
