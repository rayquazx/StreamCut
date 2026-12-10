// A channel link -> its latest past broadcasts; the ticked ones go to the job queue as a batch.
import { useTranslation } from 'react-i18next'
import { ListPlus, Loader2, RefreshCw, Tv } from 'lucide-react'
import { Badge, Button, cn } from '../../components/ui'
import { errorText } from '../../lib/errors'
import { formatDate, formatDuration } from '../../lib/format'
import { useSourceStore } from '../../store/source'
import { BatchLinks, FastModeToggle } from './BatchLinks'

const LIMITS = [3, 5, 10, 20]

export function ChannelPicker() {
  const { t, i18n } = useTranslation()
  const lang = i18n.language
  const channel = useSourceStore((s) => s.channel)
  const batch = useSourceStore((s) => s.batch)
  const starting = useSourceStore((s) => s.starting)
  const { loadChannel, toggleChannelVod, queueChannel } = useSourceStore()
  if (!channel) return null
  // once queued, the batch list shows what happened to each VOD
  if (batch.length > 0) return <BatchLinks />

  const vods = channel.data?.vods ?? []
  const name = channel.data?.channel ?? ''
  return (
    <div className="flex flex-col gap-3" data-testid="channel-picker">
      <div className="flex flex-wrap items-center gap-2">
        <Tv className="size-4 text-accent" aria-hidden />
        <span className="text-sm text-fg">
          {name ? t('screens.source.channel.title', { channel: name }) : t('screens.source.channel.loading')}
        </span>
        <div className="ml-auto flex items-center gap-1" role="radiogroup" aria-label={t('screens.source.channel.limit')}>
          <span className="mr-1 text-xs text-subtle">{t('screens.source.channel.limit')}</span>
          {LIMITS.map((n) => (
            <button
              key={n}
              type="button"
              role="radio"
              aria-checked={channel.limit === n}
              disabled={channel.loading}
              onClick={() => void loadChannel(channel.url, n)}
              className={cn(
                'num rounded-lg px-2 py-1 text-xs transition',
                channel.limit === n ? 'bg-surface-3 text-fg' : 'text-muted hover:text-fg',
              )}
            >
              {n}
            </button>
          ))}
          <button
            type="button"
            onClick={() => void loadChannel(channel.url)}
            disabled={channel.loading}
            className="ml-1 text-subtle hover:text-fg"
            aria-label={t('screens.source.channel.refresh')}
          >
            <RefreshCw className={cn('size-3.5', channel.loading && 'animate-spin')} aria-hidden />
          </button>
        </div>
      </div>

      {channel.error && <p className="text-sm text-danger">{errorText(t, channel.error, lang)}</p>}
      {channel.loading && !vods.length && (
        <p className="flex items-center gap-2 text-sm text-muted">
          <Loader2 className="size-4 animate-spin" aria-hidden />
          {t('screens.source.channel.loading')}
        </p>
      )}
      {!channel.loading && !channel.error && channel.data && !vods.length && (
        <p className="text-sm text-muted">{t('screens.source.channel.empty')}</p>
      )}

      {vods.length > 0 && (
        <ul className="flex max-h-64 flex-col gap-1 overflow-y-auto rounded-ctl border border-border bg-bg p-2">
          {vods.map((v) => {
            const imported = Boolean(v.project_id)
            return (
              <li key={v.url}>
                <label className="flex cursor-pointer items-center gap-3 rounded-lg px-2 py-1.5 text-xs hover:bg-surface-2">
                  <input
                    type="checkbox"
                    className="accent-accent"
                    checked={channel.picked.includes(v.url)}
                    onChange={() => toggleChannelVod(v.url)}
                  />
                  <span className="min-w-0 flex-1 truncate text-fg" title={v.title}>{v.title}</span>
                  {imported && <Badge tone="neutral">{t('screens.source.channel.imported')}</Badge>}
                  <span className="num w-24 shrink-0 text-right text-subtle">{formatDate(v.published_at, lang)}</span>
                  <span className="num w-16 shrink-0 text-right text-muted">{formatDuration(v.duration_s)}</span>
                </label>
              </li>
            )
          })}
        </ul>
      )}

      {vods.length > 0 && (
        <>
          <FastModeToggle />
          <Button variant="primary" size="lg" disabled={starting || !channel.picked.length} onClick={() => void queueChannel()}>
            {starting ? <Loader2 className="size-4 animate-spin" aria-hidden /> : <ListPlus className="size-4" aria-hidden />}
            {t('screens.source.batch.add', { count: channel.picked.length })}
          </Button>
          <p className="text-xs text-subtle">{t('screens.source.batch.hint')}</p>
        </>
      )}
    </div>
  )
}
