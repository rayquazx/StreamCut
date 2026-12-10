// Several links pasted at once -> one project each, downloaded and analysed through the job queue.
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Check, CircleSlash, ListPlus, Loader2, TriangleAlert, Zap } from 'lucide-react'
import { Button } from '../../components/ui'
import { platformOfUrl } from '../../lib/platform'
import { fastModeFor, useSourceStore, type BatchLink } from '../../store/source'

export function AutoAnalyzeToggle() {
  const { t } = useTranslation()
  const on = useSourceStore((s) => s.autoAnalyze)
  const setOn = useSourceStore((s) => s.setAutoAnalyze)
  return (
    <label className="flex cursor-pointer items-center gap-2 text-xs text-muted">
      <input type="checkbox" checked={on} onChange={(e) => setOn(e.target.checked)} className="accent-accent" />
      {t('screens.source.autoAnalyze')}
    </label>
  )
}

/** Fast mode for links: shows what this link gets (the saved choice, else on for VODs > 30 min). */
export function FastModeToggle({ durationS }: { durationS?: number | null }) {
  const { t } = useTranslation()
  const choice = useSourceStore((s) => s.fastMode)
  const setOn = useSourceStore((s) => s.setFastMode)
  const on = fastModeFor(choice, durationS)
  const hint = choice === null && durationS === undefined ? 'fastMode.hintAuto' : on ? 'fastMode.hintOn' : 'fastMode.hintOff'
  return (
    <div className="flex flex-col gap-1">
      <label className="flex cursor-pointer items-center gap-2 text-xs text-muted">
        <input type="checkbox" checked={on} onChange={(e) => setOn(e.target.checked)} className="accent-accent" data-testid="fast-mode" />
        <Zap className="size-3.5 text-accent" aria-hidden />
        {t('fastMode.toggle')}
      </label>
      <p className="pl-6 text-[11px] text-subtle">{t(hint)}</p>
    </div>
  )
}

const ICON: Record<BatchLink['state'], ReactNode> = {
  pending: null,
  adding: <Loader2 className="size-3.5 animate-spin text-muted" aria-hidden />,
  added: <Check className="size-3.5 text-success" aria-hidden />,
  skipped: <CircleSlash className="size-3.5 text-subtle" aria-hidden />,
  failed: <TriangleAlert className="size-3.5 text-danger" aria-hidden />,
}

export function BatchLinks() {
  const { t } = useTranslation()
  const batch = useSourceStore((s) => s.batch)
  const starting = useSourceStore((s) => s.starting)
  const queueBatch = useSourceStore((s) => s.queueBatch)
  const left = batch.filter((b) => b.state !== 'added' && b.state !== 'skipped').length
  const skipped = batch.filter((b) => b.state === 'skipped').length
  return (
    <div className="flex flex-col gap-3" data-testid="batch-links">
      <p className="text-sm text-fg">{t('screens.source.batch.found', { count: batch.length })}</p>
      <ul className="flex max-h-48 flex-col gap-1 overflow-y-auto rounded-ctl border border-border bg-bg p-2">
        {batch.map((b) => (
          <li key={b.url} className="flex items-center gap-2 text-xs" data-state={b.state}>
            <span className="w-14 shrink-0 text-subtle">{t(`platform.${platformOfUrl(b.url) ?? 'twitch'}`)}</span>
            <span className="num min-w-0 flex-1 truncate text-muted" title={b.url}>{b.url}</span>
            {b.state === 'skipped' && <span className="text-subtle">{t('screens.source.batch.skipped')}</span>}
            {b.state === 'failed' && b.error && <span className="truncate text-danger">{t(`errors.${b.error.code}`, { defaultValue: t('errors.unknown') })}</span>}
            {ICON[b.state]}
          </li>
        ))}
      </ul>
      <p className="text-xs text-subtle">{t('screens.source.batch.hint')}</p>
      {skipped > 0 && <p className="text-xs text-muted">{t('screens.source.batch.skippedHint', { count: skipped })}</p>}
      {/* lengths are unknown before each probe: without a saved choice every link's own length decides */}
      <FastModeToggle />
      <Button variant="primary" size="lg" disabled={starting || left === 0} onClick={() => void queueBatch()}>
        {starting ? <Loader2 className="size-4 animate-spin" aria-hidden /> : <ListPlus className="size-4" aria-hidden />}
        {left === 0 ? t('screens.source.batch.done') : t('screens.source.batch.add', { count: left })}
      </Button>
    </div>
  )
}
