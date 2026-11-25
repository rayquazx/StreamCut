import { useTranslation } from 'react-i18next'
import { RotateCw } from 'lucide-react'
import { useEngineStore } from '../../store/engine'
import { StatusDot, type DotTone } from '../ui'

export function EngineStatusPanel() {
  const { t } = useTranslation()
  const status = useEngineStore((s) => s.status)
  const connected = useEngineStore((s) => s.connected)

  const state = status?.state ?? 'starting'
  const tone: DotTone =
    state === 'running' ? (connected ? 'success' : 'warning') : state === 'starting' ? 'warning' : state === 'crashed' ? 'danger' : 'neutral'
  const label = state === 'running' && !connected ? t('engine.connecting') : t(`engine.state.${state}`)

  return (
    <div className="mt-2 rounded-xl border border-border bg-surface px-3 py-2.5" data-testid="engine-status">
      <div className="flex items-center gap-2 text-sm">
        <StatusDot tone={tone} />
        <span className="text-muted">{t('engine.label')}:</span>
        <span className="font-medium">{label}</span>
        {status?.version && <span className="num ml-auto text-xs text-subtle">v{status.version}</span>}
      </div>
      {state === 'crashed' && (
        <>
          <p className="mt-1.5 text-xs leading-snug text-danger">{t(`errors.${status?.errorCode ?? 'unknown'}`)}</p>
          <button
            type="button"
            onClick={() => void window.streamcut?.engine.restart()}
            className="mt-2 inline-flex items-center gap-1.5 text-xs text-muted hover:text-fg"
          >
            <RotateCw className="size-3.5" aria-hidden />
            {t('engine.restart')}
          </button>
        </>
      )}
    </div>
  )
}
