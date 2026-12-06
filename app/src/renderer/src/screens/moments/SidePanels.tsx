import { useTranslation } from 'react-i18next'
import { AlertTriangle, ArrowRight, Combine, Hand, Sparkles, Trash2, Unlink } from 'lucide-react'
import type { Moment } from '@streamcut/shared'
import { Badge, Button, Card, CardTitle, cn } from '../../components/ui'
import { CATEGORY_EMOJI, CATEGORY_TONE } from '../../lib/analysis'
import { formatDuration } from '../../lib/format'
import { CATEGORIES, MERGE_MAX_S, mergeNeighbors, mergedLength, selectionSummary, useMomentsStore } from '../../store/moments'
import { timecode } from '../../lib/analysis'
import { useNavigation } from '../../store/navigation'
import { ConfidenceBar } from './MomentList'

/** Lets the user correct a wrong category; choosing the detected one again clears the override. */
function CategoryPicker({ moment: m }: { moment: Moment }) {
  const { t } = useTranslation()
  const setCategory = useMomentsStore((s) => s.setCategory)
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label={t('moments.why.category')}>
        {CATEGORIES.map((c) => (
          <button
            key={c}
            type="button"
            role="radio"
            aria-checked={m.category === c}
            onClick={() => void setCategory(m.id, c)}
            className={cn(
              'rounded-full border px-3 py-1 text-xs font-medium transition',
              m.category === c ? 'border-transparent bg-accent-gradient text-white' : 'border-border text-muted hover:text-fg',
            )}
          >
            {CATEGORY_EMOJI[c]} {t(`moments.category.${c}`)}
          </button>
        ))}
      </div>
      {m.category !== m.auto_category && (
        <p className="text-xs text-subtle" data-testid="category-overridden">
          {t('moments.why.detected', { category: t(`moments.category.${m.auto_category}`) })}
        </p>
      )}
    </div>
  )
}

/** Who decided (AI model or rules), the AI's explanation and what the sanity checks changed. */
function Verdict({ moment: m }: { moment: Moment }) {
  const { t } = useTranslation()
  const classifier = useMomentsStore((s) => s.classifier)
  const deleteManual = useMomentsStore((s) => s.deleteManual)
  return (
    <div className="flex flex-col gap-2" data-testid="verdict">
      {m.merged_from?.length ? (
        <div className="flex items-center justify-between gap-2 text-xs text-subtle" data-testid="merged">
          <span className="flex items-center gap-1.5">
            <Combine className="size-3.5" aria-hidden />
            {t('moments.merge.merged')}
          </span>
          <Button size="sm" variant="ghost" onClick={() => void deleteManual(m.id)}>
            <Unlink className="size-3.5" aria-hidden />
            {t('moments.merge.unmerge')}
          </Button>
        </div>
      ) : m.source === 'manual' ? (
        <div className="flex items-center justify-between gap-2 text-xs text-subtle">
          <span className="flex items-center gap-1.5">
            <Hand className="size-3.5" aria-hidden />
            {t('moments.why.manual')}
          </span>
          <Button size="sm" variant="ghost" onClick={() => void deleteManual(m.id)}>
            <Trash2 className="size-3.5" aria-hidden />
            {t('moments.why.deleteManual')}
          </Button>
        </div>
      ) : m.source === 'llm' ? (
        <div className="rounded-xl bg-surface-2 px-3 py-2">
          <div className="flex items-center gap-1.5 text-xs text-subtle">
            <Sparkles className="size-3.5" aria-hidden />
            {classifier ? t('moments.why.ai', { model: classifier }) : t('moments.why.aiNoModel')}
          </div>
          {m.reasoning && <p className="mt-1 text-sm text-muted" data-testid="ai-reasoning">{m.reasoning}</p>}
        </div>
      ) : (
        <p className="text-xs text-subtle">{t('moments.why.rules')}</p>
      )}
      {(m.flags ?? []).map((f) => (
        <p key={f} className="flex gap-1.5 text-xs text-warning">
          <AlertTriangle className="mt-0.5 size-3 shrink-0" aria-hidden />
          {t(`moments.why.flag.${f}`, { defaultValue: f })}
        </p>
      ))}
    </div>
  )
}

/** Glue the moment with its neighbour in time: one clip, the gap between them cut out. */
function MergeButtons({ moment: m }: { moment: Moment }) {
  const { t } = useTranslation()
  const moments = useMomentsStore((s) => s.moments)
  const merge = useMomentsStore((s) => s.merge)
  if (m.merged_from?.length) return null
  const { prev, next } = mergeNeighbors(moments, m)
  const button = (other: Moment | null, key: 'prev' | 'next') => {
    if (!other) return null
    const length = mergedLength(m, other)
    const tooLong = length > MERGE_MAX_S + 0.01
    return (
      <Button key={key} size="sm" variant="secondary" disabled={tooLong} onClick={() => void merge(m.id, other.id)}
        title={tooLong
          ? t('moments.merge.tooLong', { seconds: Math.round(length), max: MERGE_MAX_S })
          : t('moments.merge.hint', { time: timecode(other.start), seconds: Math.round(length) })}>
        <Combine className="size-3.5" aria-hidden />
        {t(`moments.merge.${key}`)}
      </Button>
    )
  }
  if (!prev && !next) return null
  return <div className="flex flex-wrap gap-2" data-testid="merge-buttons">{button(prev, 'prev')}{button(next, 'next')}</div>
}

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
      <ConfidenceBar value={m.confidence} />
      <CategoryPicker moment={m} />
      <Verdict moment={m} />
      <MergeButtons moment={m} />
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
