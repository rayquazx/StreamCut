import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AlertTriangle, Check, Plus, RefreshCw, ThumbsDown, ThumbsUp } from 'lucide-react'
import type { Moment } from '@streamcut/shared'
import { Badge, Button, Card, cn } from '../../components/ui'
import { CATEGORY_BAR, CATEGORY_EMOJI, CATEGORY_TONE, timecode } from '../../lib/analysis'
import { formatDuration } from '../../lib/format'
import { useEngineStore } from '../../store/engine'
import { CATEGORIES, categoryCounts, duration, useMomentsStore, type CategoryFilter, type SortKey } from '../../store/moments'
import { useProjectStore } from '../../store/project'

const SORTS: SortKey[] = ['score', 'time', 'duration']

export function MomentList({ list, activeId }: { list: Moment[]; activeId?: string }) {
  const { t } = useTranslation()
  const { moments, filter, sort, visible, setFilter, setSort, showMore, rescore, busy } = useMomentsStore()
  const counts = categoryCounts(moments)
  // The review chip appears only when there is something to review (or it is the active filter).
  const extra = (['review', 'rejected'] as const).filter((f) => counts[f] > 0 || filter === f)
  const filters: CategoryFilter[] = ['all', ...CATEGORIES, ...extra]

  return (
    <Card className="flex min-w-0 flex-col gap-4 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-1.5" role="tablist">
          {filters.map((f) => (
            <button
              key={f}
              type="button"
              role="tab"
              aria-selected={filter === f}
              onClick={() => setFilter(f)}
              className={cn(
                'rounded-full border px-3 py-1 text-xs font-medium transition',
                filter === f ? 'border-transparent bg-accent-gradient text-white' : 'border-border text-muted hover:text-fg',
              )}
            >
              {f === 'review' ? (
                <AlertTriangle className="mr-1 inline size-3 align-[-1px]" aria-hidden />
              ) : f === 'rejected' ? (
                <ThumbsDown className="mr-1 inline size-3 align-[-1px]" aria-hidden />
              ) : (
                f !== 'all' && `${CATEGORY_EMOJI[f]} `
              )}
              {t(`moments.filter.${f}`)} <span className="num opacity-70">{counts[f]}</span>
            </button>
          ))}
        </div>
        <div className="flex items-center gap-2">
          <label className="flex items-center gap-2 text-xs text-subtle">
            {t('moments.sort.label')}
            <select
              value={sort}
              onChange={(e) => setSort(e.target.value as SortKey)}
              className="rounded-lg border border-border bg-bg px-2 py-1 text-xs text-fg"
            >
              {SORTS.map((s) => (
                <option key={s} value={s}>
                  {t(`moments.sort.${s}`)}
                </option>
              ))}
            </select>
          </label>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => void rescore()} title={t('moments.rescoreHint')}>
            <RefreshCw className={cn('size-3.5', busy && 'animate-spin')} aria-hidden />
            {t('moments.rescore')}
          </Button>
        </div>
      </div>

      {list.length === 0 ? (
        <p className="py-10 text-center text-sm text-subtle">{t(moments.length ? 'moments.emptyFilter' : 'moments.empty')}</p>
      ) : (
        <ul className="flex flex-col gap-2" data-testid="moment-list">
          {list.slice(0, visible).map((m) => (
            <MomentRow key={m.id} moment={m} active={m.id === activeId} />
          ))}
        </ul>
      )}
      {list.length > visible && (
        <Button variant="secondary" onClick={showMore}>
          {t('moments.showMore', { count: Math.min(list.length - visible, 20) })}
        </Button>
      )}
    </Card>
  )
}

function MomentRow({ moment: m, active }: { moment: Moment; active: boolean }) {
  const { t } = useTranslation()
  const { setActive, toggleSelected, vote } = useMomentsStore()
  const client = useEngineStore((s) => s.client)
  const projectId = useProjectStore((s) => s.current?.id)
  const [thumbFailed, setThumbFailed] = useState(false)
  const row = useRef<HTMLLIElement>(null)
  useEffect(() => {
    // ↑/↓ moved here: keep the row on screen
    if (active) row.current?.scrollIntoView?.({ block: 'nearest' })
  }, [active])

  return (
    <li
      data-testid="moment-row"
      data-active={active || undefined}
      ref={row}
      data-selected={m.selected || undefined}
      onClick={() => setActive(m.id)}
      className={cn(
        'relative flex cursor-pointer items-center gap-3 overflow-hidden rounded-xl border p-2.5 pl-3.5 transition',
        active ? 'border-accent/60 bg-surface-2' : 'border-border hover:bg-surface-2/60',
      )}
    >
      {m.selected && <span className="absolute inset-y-0 left-0 w-1 bg-accent-gradient" aria-hidden />}
      <div
        className={cn('num grid size-11 shrink-0 place-items-center rounded-full text-sm font-semibold text-bg', CATEGORY_BAR[m.category])}
        title={m.source === 'manual' ? t('moments.why.manual') : t('moments.scoreTitle')}
      >
        {m.source === 'manual' ? '✋' : m.score}
      </div>
      <div className="relative aspect-video w-28 shrink-0 overflow-hidden rounded-lg bg-surface-3">
        {client && projectId && !thumbFailed && (
          <img
            src={client.momentThumbUrl(projectId, m.id)}
            alt=""
            loading="lazy"
            draggable={false}
            onError={() => setThumbFailed(true)}
            className="size-full object-cover"
          />
        )}
        <span className="num absolute bottom-1 right-1 rounded bg-black/70 px-1 text-[10px] text-white">{formatDuration(duration(m))}</span>
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex min-w-0 items-center gap-2 overflow-hidden">
          <span className="num shrink-0 whitespace-nowrap text-xs text-subtle">
            {timecode(m.start)}–{timecode(m.end)}
          </span>
          <Badge tone={CATEGORY_TONE[m.category]}>
            {CATEGORY_EMOJI[m.category]} {t(`moments.category.${m.category}`)}
          </Badge>
          {m.secondary && <span className="truncate whitespace-nowrap text-xs text-subtle">+ {t(`moments.category.${m.secondary}`)}</span>}
          {m.edited && <span className="text-[10px] uppercase text-subtle">{t('moments.edited')}</span>}
          {m.needs_review && (
            <span className="flex shrink-0 items-center gap-1 text-2xs text-warning" title={t('moments.needsReviewHint')} data-testid="needs-review">
              <AlertTriangle className="size-3" aria-hidden />
              {t('moments.needsReview')}
            </span>
          )}
        </div>
        <div className="mt-1 truncate text-sm font-medium" title={m.title}>
          {m.title}
        </div>
        <div className="mt-1.5 flex flex-wrap items-center gap-1">
          <ConfidenceBar value={m.confidence} />
          {m.tags.map((tag) => (
            <span key={tag} className="rounded-md bg-surface-3 px-1.5 py-0.5 text-2xs text-muted">
              {t(`moments.signal.${tag}`, { defaultValue: tag })}
            </span>
          ))}
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-1" onClick={(e) => e.stopPropagation()}>
        <button
          type="button"
          aria-label={t('moments.voteUp')}
          aria-pressed={m.vote === 1}
          onClick={() => void vote(m.id, 1)}
          className={cn('grid size-8 place-items-center rounded-lg hover:bg-surface-3', m.vote === 1 ? 'text-success' : 'text-subtle')}
        >
          <ThumbsUp className="size-4" aria-hidden />
        </button>
        <button
          type="button"
          aria-label={t('moments.voteDown')}
          aria-pressed={m.vote === -1}
          onClick={() => void vote(m.id, -1)}
          className={cn('grid size-8 place-items-center rounded-lg hover:bg-surface-3', m.vote === -1 ? 'text-danger' : 'text-subtle')}
        >
          <ThumbsDown className="size-4" aria-hidden />
        </button>
        <Button
          size="sm"
          variant={m.selected ? 'secondary' : 'primary'}
          className="ml-1 w-36"
          onClick={() => void toggleSelected(m.id)}
        >
          {m.selected ? <Check className="size-3.5" aria-hidden /> : <Plus className="size-3.5" aria-hidden />}
          {m.selected ? t('moments.inComposition') : t('moments.toComposition')}
        </Button>
      </div>
    </li>
  )
}

/** How sure the engine (AI or rules) is about the category, 0..1. */
export function ConfidenceBar({ value }: { value: number }) {
  const { t } = useTranslation()
  const pct = Math.round(value * 100)
  const label = t('moments.confidence', { value: pct })
  return (
    <span className="mr-1 flex items-center gap-1.5" title={label} aria-label={label} data-testid="confidence">
      <span className="h-1 w-10 overflow-hidden rounded-full bg-surface-3">
        <span
          className={cn('block h-full rounded-full', pct < 60 ? 'bg-warning' : 'bg-accent-gradient')}
          style={{ width: `${pct}%` }}
        />
      </span>
      <span className="num text-[10px] text-subtle">{pct}%</span>
    </span>
  )
}
