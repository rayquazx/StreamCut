import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Loader2, RefreshCw, Sparkles, TriangleAlert, X } from 'lucide-react'
import type { UpdateState } from '../../../preload/api'
import { formatBytes } from '../lib/format'
import { selectActiveTasks, useEngineStore } from '../store/engine'
import { Button, ProgressBar } from './ui'

/** «Доступна новая версия» — never forced: «Обновить и перезапустить» or «Позже». */
export function UpdateBanner() {
  const { t, i18n } = useTranslation()
  const [state, setState] = useState<UpdateState>({ state: 'idle' })
  const busy = useEngineStore((s) => selectActiveTasks(s).length > 0)

  useEffect(() => {
    const updates = window.streamcut?.updates
    if (!updates) return
    void updates.get().then(setState)
    return updates.onState(setState)
  }, [])

  if (state.state === 'idle') return null

  const install = () => {
    // a running export / analysis would be cut off by the restart
    if (busy && !window.confirm(t('update.busyConfirm'))) return
    void window.streamcut?.updates.install()
  }

  return (
    <div className="mx-6 mt-3 flex items-center gap-3 rounded-xl border border-accent/40 bg-accent/10 px-4 py-2.5 text-sm" role="status" data-testid="update-banner">
      {state.state === 'error' ? (
        <TriangleAlert className="size-4 shrink-0 text-warning" aria-hidden />
      ) : state.state === 'available' ? (
        <Sparkles className="size-4 shrink-0 text-accent" aria-hidden />
      ) : (
        <Loader2 className="size-4 shrink-0 animate-spin text-accent" aria-hidden />
      )}
      <div className="flex min-w-0 flex-1 flex-col gap-1.5">
        <span>
          {state.state === 'available' && t('update.available', { version: state.version })}
          {state.state === 'downloading' && t('update.downloading', { version: state.version, percent: Math.round(state.percent) })}
          {state.state === 'installing' && t('update.installing', { version: state.version })}
          {state.state === 'error' && t('update.failed', { message: state.message })}
        </span>
        {state.state === 'downloading' && (
          <span className="flex items-center gap-3">
            <ProgressBar value={state.percent / 100} />
            <span className="num shrink-0 text-xs text-muted">
              {formatBytes(state.transferred, i18n.language)} / {formatBytes(state.total, i18n.language)}
              {state.bytesPerSecond ? ` · ${t('units.perSecond', { size: formatBytes(state.bytesPerSecond, i18n.language) })}` : ''}
            </span>
          </span>
        )}
      </div>
      {(state.state === 'available' || state.state === 'error') && (
        <>
          <Button size="sm" variant="primary" onClick={install}>
            <RefreshCw className="size-3.5" aria-hidden />
            {state.state === 'error' ? t('common.retry') : t('update.install')}
          </Button>
          <Button size="sm" variant="ghost" aria-label={t('update.later')} onClick={() => void window.streamcut?.updates.dismiss()}>
            <X className="size-3.5" aria-hidden />
            {t('update.later')}
          </Button>
        </>
      )}
    </div>
  )
}
