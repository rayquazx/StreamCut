import { useTranslation } from 'react-i18next'
import { Pause } from 'lucide-react'

const METRICS = ['cpu', 'ram', 'gpu', 'disk'] as const

/** Placeholder: live CPU/RAM/GPU/disk monitoring arrives in stage 6. */
export function SystemWidget() {
  const { t } = useTranslation()
  return (
    <div className="app-no-drag flex items-center gap-1 rounded-ctl border border-border bg-surface px-1.5 py-1" title={t('system.soon')}>
      {METRICS.map((m) => (
        <div key={m} className="flex items-baseline gap-1.5 rounded-lg px-2 py-0.5">
          <span className="text-[11px] text-subtle">{t(`system.${m}`)}</span>
          <span className="num text-xs text-muted">—</span>
        </div>
      ))}
      <button
        type="button"
        disabled
        aria-label={t('system.pause')}
        className="ml-1 grid size-7 place-items-center rounded-lg text-muted hover:bg-surface-2 disabled:opacity-40"
      >
        <Pause className="size-3.5" aria-hidden />
      </button>
    </div>
  )
}
