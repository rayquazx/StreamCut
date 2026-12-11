import { useTranslation } from 'react-i18next'
import { CheckCircle2, Circle, Loader2, WifiOff } from 'lucide-react'
import { ProgressBar } from '../../components/ui'
import { errorText } from '../../lib/errors'
import { etaParts, formatBytes } from '../../lib/format'
import { useEngineStore } from '../../store/engine'
import { setupProgress, useSetupStore } from '../../store/setup'

/** Model download queue with total progress, speed, time left and the error (shared by the
 *  first-run wizard and the «missing models» screen). */
export function DownloadProgress() {
  const { t, i18n } = useTranslation()
  const lang = i18n.language
  const { phase, queue, current, taskId, error } = useSetupStore()
  const task = useEngineStore((s) => (taskId ? s.tasks[taskId] : undefined))
  const p = setupProgress(queue, current, task)
  const eta = etaParts(p.eta)
  const failed = phase === 'failed'
  const offline = failed && error?.code === 'model_download_failed'
  const modelName = (id: string) => t(`setup.models.${id}`, { defaultValue: id })

  return (
    <>
      <ul className="flex flex-col gap-2" aria-label={t('setup.listLabel')}>
        {queue.map((m, i) => {
          const done = i < current || phase === 'done'
          const active = i === current && phase === 'downloading'
          return (
            <li key={m.id} className="flex items-center justify-between gap-3 rounded-xl bg-surface-2 px-3 py-2.5 text-sm">
              <span className="flex items-center gap-2">
                {done ? (
                  <CheckCircle2 className="size-4 text-success" aria-hidden />
                ) : active ? (
                  <Loader2 className="size-4 animate-spin text-accent" aria-hidden />
                ) : (
                  <Circle className="size-4 text-subtle" aria-hidden />
                )}
                {modelName(m.id)}
              </span>
              <span className="num text-xs text-subtle">{formatBytes(m.approx_bytes, lang)}</span>
            </li>
          )
        })}
      </ul>

      <div className="flex flex-col gap-2">
        <ProgressBar value={phase === 'done' ? 1 : p.value} className="h-2" />
        <div className="num flex flex-wrap items-center justify-between gap-x-3 text-xs text-muted" data-testid="setup-stats">
          <span>
            {formatBytes(p.downloaded, lang)} {t('setup.of')} {formatBytes(p.total, lang)}
            {' · '}
            {Math.round((phase === 'done' ? 1 : p.value) * 100)} %
          </span>
          <span className="flex gap-3">
            {phase === 'downloading' && p.speed ? <span>{t('units.perSecond', { size: formatBytes(p.speed, lang) })}</span> : null}
            {phase === 'downloading' && eta ? <span>{t(`eta.${eta.unit}`, { count: eta.count })}</span> : null}
          </span>
        </div>
      </div>

      {failed && error && (
        <div className="flex items-start gap-2 rounded-xl border border-danger/30 bg-danger/10 p-3 text-sm text-danger" role="alert">
          <WifiOff className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span>
            {errorText(t, { code: error.code, params: { model: modelName(error.model) } }, lang)}
            {offline && <span className="block text-xs opacity-80">{t('setup.resumeHint')}</span>}
          </span>
        </div>
      )}
    </>
  )
}
