import { useTranslation } from 'react-i18next'
import { CheckCircle2, Circle, Download, Loader2, RotateCw, Scissors, WifiOff } from 'lucide-react'
import { Button, Card, HintBar, ProgressBar } from '../components/ui'
import { errorText } from '../lib/errors'
import { etaParts, formatBytes } from '../lib/format'
import { useEngineStore } from '../store/engine'
import { setupProgress, useSetupStore } from '../store/setup'

/** «Первая настройка»: downloads the speech model (and anything else missing) once, with progress. */
export function FirstSetupScreen() {
  const { t, i18n } = useTranslation()
  const lang = i18n.language
  const { phase, queue, current, taskId, error, start, skip } = useSetupStore()
  const task = useEngineStore((s) => (taskId ? s.tasks[taskId] : undefined))
  const p = setupProgress(queue, current, task)
  const eta = etaParts(p.eta)
  const failed = phase === 'failed'
  const offline = failed && error?.code === 'model_download_failed'
  const modelName = (id: string) => t(`setup.models.${id}`, { defaultValue: id })

  return (
    <div className="flex h-full items-center justify-center overflow-y-auto p-8" data-testid="first-setup">
      <div className="flex w-full max-w-xl flex-col gap-4">
        <Card className="flex flex-col gap-5 p-7">
          <div className="flex items-center gap-3">
            <span className="flex size-10 items-center justify-center rounded-xl bg-accent-gradient">
              <Scissors className="size-5 text-white" aria-hidden />
            </span>
            <div>
              <h1 className="text-xl font-semibold">{t('setup.title')}</h1>
              <p className="text-sm text-muted">{t('setup.subtitle', { size: formatBytes(p.total, lang) })}</p>
            </div>
          </div>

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
            <ProgressBar value={p.value} className="h-2" />
            <div className="num flex flex-wrap items-center justify-between gap-x-3 text-xs text-muted" data-testid="setup-stats">
              <span>
                {formatBytes(p.downloaded, lang)} {t('setup.of')} {formatBytes(p.total, lang)}
                {' · '}
                {Math.round(p.value * 100)} %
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

          <div className="flex items-center justify-end gap-2">
            <Button variant="ghost" onClick={skip}>
              {t('setup.later')}
            </Button>
            {failed ? (
              <Button variant="primary" onClick={() => void start()}>
                <RotateCw className="size-4" aria-hidden />
                {t('common.retry')}
              </Button>
            ) : phase === 'needed' ? (
              <Button variant="primary" onClick={() => void start()}>
                <Download className="size-4" aria-hidden />
                {t('setup.download')}
              </Button>
            ) : null}
          </div>
        </Card>
        <HintBar>{t('setup.hint')}</HintBar>
      </div>
    </div>
  )
}
