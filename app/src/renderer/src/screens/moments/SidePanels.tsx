import { useTranslation } from 'react-i18next'
import { ArrowRight } from 'lucide-react'
import type { Moment } from '@streamcut/shared'
import { Badge, Button, Card, CardTitle } from '../../components/ui'
import { CATEGORY_EMOJI, CATEGORY_TONE } from '../../lib/analysis'
import { formatDuration } from '../../lib/format'
import { selectionSummary, useMomentsStore } from '../../store/moments'
import { useNavigation } from '../../store/navigation'

/** «Почему он в списке»: score /100 and the reasons as bars. */
export function WhyPanel({ moment: m }: { moment: Moment }) {
  const { t } = useTranslation()
  const maxPoints = Math.max(...m.reasons.map((r) => r.points), 1)
  return (
    <Card className="flex flex-col gap-4 p-4" data-testid="why-panel">
      <CardTitle>{t('moments.why.title')}</CardTitle>
      <div className="flex items-end gap-3">
        <span className="num text-4xl font-semibold leading-none">{m.score}</span>
        <span className="num pb-1 text-sm text-subtle">/100</span>
        <div className="ml-auto flex flex-wrap justify-end gap-1">
          <Badge tone={CATEGORY_TONE[m.category]}>
            {CATEGORY_EMOJI[m.category]} {t(`moments.category.${m.category}`)}
          </Badge>
          {m.secondary && <Badge tone="neutral">{t(`moments.category.${m.secondary}`)}</Badge>}
        </div>
      </div>
      <ul className="flex flex-col gap-2.5">
        {m.reasons.map((r) => (
          <li key={r.signal}>
            <div className="flex justify-between gap-3 text-sm">
              <span className="text-muted">{r.label}</span>
              <span className="num text-fg">+{r.points}</span>
            </div>
            <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-surface-3">
              <div className="h-full rounded-full bg-accent-gradient" style={{ width: `${(r.points / maxPoints) * 100}%` }} />
            </div>
          </li>
        ))}
      </ul>
      {m.reasons.length === 0 && <p className="text-sm text-subtle">{t('moments.why.none')}</p>}
    </Card>
  )
}

/** «Отбор»: selected clips summary and the hand-off to composition. */
export function SelectionPanel() {
  const { t } = useTranslation()
  const moments = useMomentsStore((s) => s.moments)
  const go = useNavigation((s) => s.go)
  const sum = selectionSummary(moments)
  const rows: Array<[string, string]> = [
    [t('moments.selection.count'), String(sum.count)],
    [t('moments.selection.total'), formatDuration(sum.totalS)],
    [t('moments.selection.avg'), sum.count ? formatDuration(sum.avgS) : '—'],
    [t('moments.selection.left'), String(sum.left)],
  ]
  return (
    <Card className="flex flex-col gap-4 p-4" data-testid="selection-panel">
      <CardTitle>{t('moments.selection.title')}</CardTitle>
      <dl className="grid grid-cols-2 gap-3">
        {rows.map(([label, value]) => (
          <div key={label} className="rounded-xl bg-surface-2 px-3 py-2">
            <dt className="text-xs text-subtle">{label}</dt>
            <dd className="num mt-0.5 text-lg font-semibold">{value}</dd>
          </div>
        ))}
      </dl>
      <Button variant="primary" size="lg" disabled={sum.count === 0} onClick={() => go('composition')}>
        {t('moments.selection.build', { count: sum.count })}
        <ArrowRight className="size-4" aria-hidden />
      </Button>
    </Card>
  )
}
