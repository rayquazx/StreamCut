// Clip library: search every moment of every project by words said, streamer, category and date.
import { useEffect, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Check, FolderOpen, Library, ListPlus, Loader2, RefreshCw, Scissors, Search } from 'lucide-react'
import type { LibraryClip, MomentCategory } from '@streamcut/shared'
import { Badge, Button, Card, cn } from '../../components/ui'
import { CATEGORY_EMOJI } from '../../lib/analysis'
import { errorText } from '../../lib/errors'
import { formatDate, formatDuration } from '../../lib/format'
import { useCompilationsStore } from '../../store/compilations'
import { useEngineStore } from '../../store/engine'
import { snippetParts, useLibraryStore, type LibraryPeriod, type LibrarySort } from '../../store/library'
import { CATEGORIES } from '../../store/moments'
import { ScreenLayout } from '../ScreenLayout'
import { CompilationPanel } from './CompilationPanel'

const PERIODS: LibraryPeriod[] = ['all', 'week', 'month', 'year']
const SORTS: LibrarySort[] = ['relevance', 'score', 'date']
const SEARCH_DELAY_MS = 300

const isCategory = (c: string): c is MomentCategory => (CATEGORIES as string[]).includes(c)

export function LibraryScreen() {
  const { t } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const { filters, items, total, streamers, categories, loading, loaded, error, setFilters, search, more, rebuild } = useLibraryStore()
  const [q, setQ] = useState(filters.q)

  useEffect(() => {
    if (client) void search()
  }, [client, search])

  // typing searches after a short pause
  useEffect(() => {
    if (q === useLibraryStore.getState().filters.q) return
    const timer = setTimeout(() => setFilters({ q }), SEARCH_DELAY_MS)
    return () => clearTimeout(timer)
  }, [q, setFilters])

  const filtered = Boolean(filters.q.trim() || filters.streamer || filters.category || filters.period !== 'all' || filters.selected || filters.exported)
  return (
    <ScreenLayout
      title={t('screens.library.title')}
      subtitle={t('screens.library.subtitle')}
      hint={t('screens.library.hint')}
      actions={
        <Button variant="ghost" onClick={() => void rebuild()} disabled={loading} title={t('screens.library.rebuildHint')}>
          <RefreshCw className={cn('size-4', loading && 'animate-spin')} aria-hidden />
          {t('screens.library.rebuild')}
        </Button>
      }
    >
      <div className="flex flex-col gap-4">
        <Card className="flex flex-col gap-3">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-subtle" aria-hidden />
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && setFilters({ q })}
              placeholder={t('screens.library.searchPlaceholder')}
              aria-label={t('screens.library.search')}
              spellCheck={false}
              className="h-10 w-full rounded-ctl border border-border bg-bg pl-9 pr-3 text-sm text-fg outline-none placeholder:text-subtle focus:border-accent select-text"
            />
          </div>
          {streamers.length > 0 && (
            <ChipRow label={t('screens.library.streamer')}>
              <Chip active={!filters.streamer} onClick={() => setFilters({ streamer: null })}>{t('screens.library.all')}</Chip>
              {streamers.map((f) => (
                <Chip key={f.value} active={filters.streamer === f.value} onClick={() => setFilters({ streamer: filters.streamer === f.value ? null : f.value })}>
                  {f.value} <span className="opacity-60">{f.count}</span>
                </Chip>
              ))}
            </ChipRow>
          )}
          <ChipRow label={t('screens.library.category')}>
            <Chip active={!filters.category} onClick={() => setFilters({ category: null })}>{t('screens.library.all')}</Chip>
            {categories.map((f) => (
              <Chip key={f.value} active={filters.category === f.value} onClick={() => setFilters({ category: filters.category === f.value ? null : f.value })}>
                {isCategory(f.value) ? `${CATEGORY_EMOJI[f.value]} ${t(`moments.category.${f.value}`)}` : f.value} <span className="opacity-60">{f.count}</span>
              </Chip>
            ))}
          </ChipRow>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-muted">
            <label className="flex items-center gap-2">
              {t('screens.library.period')}
              <select value={filters.period} onChange={(e) => setFilters({ period: e.target.value as LibraryPeriod })}
                className="rounded-lg border border-border bg-bg px-2 py-1 text-xs text-fg">
                {PERIODS.map((p) => <option key={p} value={p}>{t(`screens.library.periods.${p}`)}</option>)}
              </select>
            </label>
            <label className="flex items-center gap-2">
              {t('screens.library.sort')}
              <select value={filters.sort} onChange={(e) => setFilters({ sort: e.target.value as LibrarySort })}
                className="rounded-lg border border-border bg-bg px-2 py-1 text-xs text-fg">
                {SORTS.map((s) => <option key={s} value={s}>{t(`screens.library.sorts.${s}`)}</option>)}
              </select>
            </label>
            <label className="flex items-center gap-1.5">
              <input type="checkbox" className="accent-accent" checked={filters.selected} onChange={(e) => setFilters({ selected: e.target.checked })} />
              {t('screens.library.onlySelected')}
            </label>
            <label className="flex items-center gap-1.5">
              <input type="checkbox" className="accent-accent" checked={filters.exported} onChange={(e) => setFilters({ exported: e.target.checked })} />
              {t('screens.library.onlyExported')}
            </label>
            {loaded && <span className="ml-auto font-mono text-subtle" data-testid="library-total">{t('screens.library.total', { count: total })}</span>}
          </div>
        </Card>

        <CompilationPanel />

        {error && <p className="text-sm text-danger" role="alert">{errorText(t, error)}</p>}
        {!loaded && loading && <Loader2 className="size-5 animate-spin text-muted" aria-hidden />}
        {loaded && !error && items.length === 0 && (
          <Card className="flex items-center gap-3 text-sm text-muted">
            <Library className="size-5 text-subtle" aria-hidden />
            {filtered ? t('screens.library.nothingFound') : t('screens.library.empty')}
          </Card>
        )}
        <div className="grid grid-cols-[repeat(auto-fill,minmax(260px,1fr))] gap-3">
          {items.map((clip) => <ClipCard key={`${clip.project_id}/${clip.moment_id}`} clip={clip} />)}
        </div>
        {items.length < total && (
          <Button className="self-center" onClick={() => void more()} disabled={loading}>
            {loading && <Loader2 className="size-4 animate-spin" aria-hidden />}
            {t('screens.library.more', { count: total - items.length })}
          </Button>
        )}
      </div>
    </ScreenLayout>
  )
}

function ChipRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label={label}>
      <span className="mr-1 text-xs text-subtle">{label}</span>
      {children}
    </div>
  )
}

function Chip({ active, onClick, children }: { active: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" aria-pressed={active} onClick={onClick}
      className={cn(
        'rounded-full border px-3 py-1 text-xs font-medium transition',
        active ? 'border-transparent bg-accent-gradient text-white' : 'border-border text-muted hover:text-fg',
      )}>
      {children}
    </button>
  )
}

function ClipCard({ clip }: { clip: LibraryClip }) {
  const { t, i18n } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const open = useLibraryStore((s) => s.open)
  const picked = useCompilationsStore((s) => s.basket.some((c) => c.project_id === clip.project_id && c.moment_id === clip.moment_id))
  const togglePick = useCompilationsStore((s) => s.toggle)
  const [thumbFailed, setThumbFailed] = useState(false)
  const date = clip.published_at ?? clip.created_at
  return (
    <Card className="flex flex-col gap-2 p-3" data-testid="library-clip">
      <button type="button" onClick={() => void open(clip, 'moments')} className="relative aspect-video overflow-hidden rounded-xl bg-surface-3"
        aria-label={t('screens.library.openMoments')}>
        {client && !thumbFailed && (
          <img src={client.momentThumbUrl(clip.project_id, clip.moment_id)} alt="" loading="lazy" onError={() => setThumbFailed(true)}
            className="size-full object-cover" />
        )}
        <span className="absolute bottom-1.5 right-1.5 rounded-md bg-black/70 px-1.5 py-0.5 font-mono text-[11px] text-white">
          {formatDuration(clip.end - clip.start)}
        </span>
        <span className="absolute left-1.5 top-1.5 rounded-md bg-black/70 px-1.5 py-0.5 font-mono text-[11px] text-white">
          {Math.round(clip.score)}
        </span>
      </button>
      <div className="flex items-start gap-2">
        <p className="line-clamp-2 flex-1 text-sm font-medium">{clip.title}</p>
        {isCategory(clip.category) && <Badge tone={clip.category}>{CATEGORY_EMOJI[clip.category]}</Badge>}
      </div>
      <p className="truncate text-xs text-muted">
        {[clip.streamer ?? clip.project_name, clip.game, formatDate(date, i18n.language)].filter(Boolean).join(' · ')}
      </p>
      {clip.snippet && (
        <p className="line-clamp-2 text-xs text-subtle" data-testid="library-snippet">
          «{snippetParts(clip.snippet).map((p, i) => (p.hit ? <mark key={i} className="rounded bg-accent/25 px-0.5 text-fg">{p.text}</mark> : <span key={i}>{p.text}</span>))}»
        </p>
      )}
      <div className="mt-auto flex flex-wrap items-center gap-1.5 pt-1">
        {clip.selected && (
          <Button size="sm" variant="secondary" onClick={() => void open(clip, 'editor')}>
            <Scissors className="size-3.5" aria-hidden />
            {t('screens.library.openEditor')}
          </Button>
        )}
        {!clip.selected && (
          <Button size="sm" variant="ghost" onClick={() => void open(clip, 'moments')}>
            {t('screens.library.openMoments')}
          </Button>
        )}
        {clip.exported_file && (
          <Button size="sm" variant="ghost" onClick={() => void window.streamcut?.showInFolder(clip.exported_file!)}>
            <FolderOpen className="size-3.5" aria-hidden />
            {t('screens.library.showFile')}
          </Button>
        )}
        <Button size="sm" variant={picked ? 'secondary' : 'ghost'} aria-pressed={picked} onClick={() => togglePick(clip)}
          title={t('compilation.addHint')}>
          {picked ? <Check className="size-3.5" aria-hidden /> : <ListPlus className="size-3.5" aria-hidden />}
          {picked ? t('compilation.added') : t('compilation.add')}
        </Button>
        {clip.selected && !clip.exported_file && (
          <span className="ml-auto flex items-center gap-1 text-xs text-success"><Check className="size-3" aria-hidden />{t('screens.library.selected')}</span>
        )}
      </div>
    </Card>
  )
}
