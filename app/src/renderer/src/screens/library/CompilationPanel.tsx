// Compilation: the clips picked in the library (order, format, transition, intro) -> one video with chapters,
// and the compilations built before (live progress from the engine task, open the folder, copy the chapters).
import { useEffect, useRef, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { ArrowDown, ArrowUp, Clapperboard, Copy, FolderOpen, Loader2, Sparkles, Trash2, X } from 'lucide-react'
import type { Compilation, CompilationRequest } from '@streamcut/shared'
import { Button, Card, ProgressBar, cn } from '../../components/ui'
import { copyText } from '../../lib/clipboard'
import { errorText } from '../../lib/errors'
import { formatDuration } from '../../lib/format'
import { chaptersText, useCompilationsStore } from '../../store/compilations'
import { useEngineStore } from '../../store/engine'
import { useLibraryStore } from '../../store/library'

const FORMATS: NonNullable<CompilationRequest['format']>[] = ['auto', '9:16', '16:9', '1:1']
const SELECT = 'rounded-lg border border-border bg-bg px-2 py-1 text-xs text-fg'

export function CompilationPanel() {
  const { t } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const { basket, title, options, items, busy, move, removeAt, clear, setTitle, setOptions, pickBest, load, start } =
    useCompilationsStore()
  const filters = useLibraryStore((s) => s.filters)
  const tasks = useEngineStore((s) => s.tasks)

  useEffect(() => {
    if (client) void load()
  }, [client, load])

  // a compilation task finished: its record (file, chapters) changed on the engine
  const finished = Object.values(tasks)
    .filter((x) => x.kind === 'compilation' && (x.status === 'done' || x.status === 'failed' || x.status === 'cancelled'))
    .map((x) => x.id)
    .sort()
    .join(',')
  const seen = useRef(finished)
  useEffect(() => {
    if (finished !== seen.current) {
      seen.current = finished
      void load()
    }
  }, [finished, load])

  const total = basket.reduce((sum, c) => sum + (c.end - c.start), 0)
  return (
    <Card className="flex flex-col gap-3" data-testid="compilation-panel">
      <div className="flex flex-wrap items-center gap-2">
        <Clapperboard className="size-4 text-accent" aria-hidden />
        <h2 className="text-sm font-semibold">{t('compilation.title')}</h2>
        <span className="text-xs text-subtle">{t('compilation.subtitle')}</span>
        <Button size="sm" variant="secondary" className="ml-auto" disabled={busy} onClick={() => void pickBest(filters)}
          title={t('compilation.bestHint')}>
          {busy ? <Loader2 className="size-3.5 animate-spin" aria-hidden /> : <Sparkles className="size-3.5" aria-hidden />}
          {t('compilation.best')}
        </Button>
      </div>

      {basket.length === 0 ? (
        <p className="text-xs text-muted">{t('compilation.empty')}</p>
      ) : (
        <>
          <ol className="flex flex-col gap-1" aria-label={t('compilation.order')}>
            {basket.map((c, i) => (
              <li key={`${c.project_id}/${c.moment_id}`} className="flex items-center gap-2 rounded-lg bg-surface-2 px-2 py-1 text-xs"
                data-testid="compilation-item">
                <span className="w-5 text-right font-mono text-subtle">{i + 1}</span>
                <span className="min-w-0 flex-1 truncate">{c.title}</span>
                <span className="truncate text-subtle">{c.streamer ?? c.project_name}</span>
                <span className="font-mono text-subtle">{formatDuration(c.end - c.start)}</span>
                <IconButton label={t('compilation.up')} disabled={i === 0} onClick={() => move(i, -1)}><ArrowUp className="size-3.5" /></IconButton>
                <IconButton label={t('compilation.down')} disabled={i === basket.length - 1} onClick={() => move(i, 1)}><ArrowDown className="size-3.5" /></IconButton>
                <IconButton label={t('compilation.remove')} onClick={() => removeAt(i)}><X className="size-3.5" /></IconButton>
              </li>
            ))}
          </ol>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-muted">
            <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={100}
              placeholder={t('compilation.namePlaceholder')} aria-label={t('compilation.name')}
              className="h-8 min-w-56 flex-1 rounded-ctl border border-border bg-bg px-3 text-sm text-fg outline-none placeholder:text-subtle focus:border-accent select-text" />
            <label className="flex items-center gap-2">
              {t('compilation.format')}
              <select value={options.format} onChange={(e) => setOptions({ format: e.target.value as CompilationRequest['format'] })} className={SELECT}>
                {FORMATS.map((f) => <option key={f} value={f}>{f === 'auto' ? t('compilation.formatAuto') : f}</option>)}
              </select>
            </label>
            <label className="flex items-center gap-2">
              {t('compilation.transition')}
              <select value={options.transition} onChange={(e) => setOptions({ transition: e.target.value as CompilationRequest['transition'] })} className={SELECT}>
                <option value="none">{t('compilation.transitions.none')}</option>
                <option value="fade">{t('compilation.transitions.fade')}</option>
              </select>
            </label>
            <label className="flex items-center gap-2">
              {t('compilation.quality')}
              <select value={`${options.resolution}/${options.fps}`} className={SELECT}
                onChange={(e) => {
                  const [resolution, fps] = e.target.value.split('/')
                  setOptions({ resolution: resolution as '1080p' | '4k', fps: Number(fps) as 30 | 60 })
                }}>
                {['1080p/30', '1080p/60', '4k/30', '4k/60'].map((v) => <option key={v} value={v}>{v.replace('/', ' · ')} fps</option>)}
              </select>
            </label>
            <label className="flex items-center gap-1.5">
              <input type="checkbox" className="accent-accent" checked={options.intro} onChange={(e) => setOptions({ intro: e.target.checked })} />
              {t('compilation.intro')}
            </label>
            <label className="flex items-center gap-1.5">
              <input type="checkbox" className="accent-accent" checked={options.loudnorm} onChange={(e) => setOptions({ loudnorm: e.target.checked })} />
              {t('compilation.loudnorm')}
            </label>
          </div>
          <div className="flex items-center gap-2">
            <span className="font-mono text-xs text-subtle">{t('compilation.summary', { count: basket.length, duration: formatDuration(total) })}</span>
            <Button size="sm" variant="ghost" className="ml-auto" onClick={clear}>{t('compilation.clear')}</Button>
            <Button size="sm" variant="primary" disabled={busy} onClick={() => void start()}>
              <Clapperboard className="size-3.5" aria-hidden />
              {t('compilation.build')}
            </Button>
          </div>
        </>
      )}

      {items.length > 0 && (
        <div className="flex flex-col gap-1.5 border-t border-border pt-3">
          <h3 className="text-xs font-medium text-subtle">{t('compilation.history')}</h3>
          {items.map((c) => <CompilationRow key={c.id} item={c} />)}
        </div>
      )}
    </Card>
  )
}

function IconButton({ label, disabled, onClick, children }: { label: string; disabled?: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <button type="button" aria-label={label} title={label} disabled={disabled} onClick={onClick}
      className="rounded p-0.5 text-muted hover:text-fg disabled:opacity-30">
      {children}
    </button>
  )
}

function CompilationRow({ item }: { item: Compilation }) {
  const { t } = useTranslation()
  const task = useEngineStore((s) => (item.task_id ? s.tasks[item.task_id] : undefined))
  const client = useEngineStore((s) => s.client)
  const forget = useCompilationsStore((s) => s.forget)
  const live = task && (task.status === 'running' || task.status === 'queued')
  const status = live ? task.status : item.status
  return (
    <div className="flex flex-col gap-1 rounded-lg bg-surface-2 px-3 py-2 text-xs" data-testid="compilation-row">
      <div className="flex items-center gap-2">
        <span className="min-w-0 flex-1 truncate font-medium text-fg">{item.title}</span>
        <span className={cn('text-subtle', status === 'failed' && 'text-danger', status === 'done' && 'text-success')}>
          {t(`compilation.status.${status}`)}
        </span>
        {item.duration != null && <span className="font-mono text-subtle">{formatDuration(item.duration)}</span>}
        {live && task && (
          <Button size="sm" variant="ghost" onClick={() => void client?.cancelTask(task.id)}>{t('compilation.cancel')}</Button>
        )}
        {item.file && (
          <>
            <Button size="sm" variant="ghost" onClick={() => void copyText(chaptersText(item.clips), 'compilation.chapters')}>
              <Copy className="size-3.5" aria-hidden />
              {t('compilation.copyChapters')}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => void window.streamcut?.showInFolder(item.file!)}>
              <FolderOpen className="size-3.5" aria-hidden />
              {t('compilation.showFile')}
            </Button>
          </>
        )}
        {!live && (
          <IconButton label={t('compilation.forget')} onClick={() => void forget(item.id)}><Trash2 className="size-3.5" /></IconButton>
        )}
      </div>
      {live && task && (
        <>
          <ProgressBar value={task.progress} />
          <span className="truncate text-subtle">{task.stage === 'join' ? t('compilation.joining') : task.stage ?? t('compilation.waiting')}</span>
        </>
      )}
      {!live && item.error_code && <span className="text-danger">{errorText(t, { code: item.error_code })}</span>}
    </div>
  )
}
