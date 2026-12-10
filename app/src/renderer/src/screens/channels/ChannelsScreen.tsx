// Favourite channels: checked for new VODs while the app runs (or sits in the tray); new ones are queued.
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Loader2, Plus, Radio, RefreshCw, Trash2 } from 'lucide-react'
import type { WatchedChannel } from '@streamcut/shared'
import { Badge, Button, Card, CardTitle, StatusDot, cn } from '../../components/ui'
import { errorText } from '../../lib/errors'
import { useChannelsStore } from '../../store/channels'
import { useEngineStore } from '../../store/engine'
import { useTemplatesStore } from '../../store/templates'
import { ScreenLayout } from '../ScreenLayout'

const IMPORT_CHOICES = [0, 1, 3, 5]
const MIN_DURATIONS = [0, 10, 30, 60]

function timeText(epochS: number | null | undefined, lang: string): string {
  if (!epochS) return '—'
  return new Intl.DateTimeFormat(lang, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }).format(
    new Date(epochS * 1000),
  )
}

export function ChannelsScreen() {
  const { t, i18n } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const { view, loading, checking, load, checkAll } = useChannelsStore()

  useEffect(() => {
    if (client) {
      void load()
      void useTemplatesStore.getState().load() // a channel can give its new projects a look
    }
  }, [client, load])

  const channels = view?.channels ?? []
  const anyChecking = checking.length > 0
  return (
    <ScreenLayout
      title={t('screens.channels.title')}
      subtitle={t('screens.channels.subtitle')}
      hint={t('screens.channels.hint')}
      actions={
        channels.length > 0 && (
          <Button onClick={() => void checkAll()} disabled={anyChecking}>
            <RefreshCw className={cn('size-4', anyChecking && 'animate-spin')} aria-hidden />
            {t('screens.channels.checkAll')}
          </Button>
        )
      }
    >
      <div className="flex flex-col gap-4">
        <AddChannelCard />
        {view && (
          <p className="text-xs text-subtle" data-testid="watch-schedule">
            {view.running
              ? t('screens.channels.schedule', {
                  interval: view.interval_min,
                  next: view.next_check_at ? timeText(view.next_check_at, i18n.language) : '—',
                })
              : t('screens.channels.offline')}
          </p>
        )}
        {loading && !view && <Loader2 className="size-5 animate-spin text-muted" aria-hidden />}
        {view && channels.length === 0 && (
          <Card className="flex items-center gap-3 text-sm text-muted">
            <Radio className="size-5 text-subtle" aria-hidden />
            {t('screens.channels.empty')}
          </Card>
        )}
        {channels.map((ch) => (
          <ChannelRow key={ch.id} ch={ch} />
        ))}
      </div>
    </ScreenLayout>
  )
}

function AddChannelCard() {
  const { t, i18n } = useTranslation()
  const { adding, addError, add } = useChannelsStore()
  const [url, setUrl] = useState('')
  const [importLatest, setImportLatest] = useState(0)
  const submit = async () => {
    if (url.trim() && (await add(url, importLatest))) setUrl('')
  }
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle>{t('screens.channels.add.title')}</CardTitle>
      <div className="flex gap-2">
        <input
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && void submit()}
          placeholder={t('screens.channels.add.placeholder')}
          aria-label={t('screens.channels.add.title')}
          spellCheck={false}
          className="h-10 min-w-0 flex-1 rounded-ctl border border-border bg-bg px-3 text-sm text-fg outline-none placeholder:text-subtle focus:border-accent select-text"
        />
        <Button variant="primary" onClick={() => void submit()} disabled={adding || !url.trim()}>
          {adding ? <Loader2 className="size-4 animate-spin" aria-hidden /> : <Plus className="size-4" aria-hidden />}
          {t('screens.channels.add.button')}
        </Button>
      </div>
      <label className="flex items-center gap-2 text-xs text-muted">
        {t('screens.channels.add.importLatest')}
        <select
          value={importLatest}
          onChange={(e) => setImportLatest(Number(e.target.value))}
          className="rounded-lg border border-border bg-bg px-2 py-1 text-xs text-fg"
        >
          {IMPORT_CHOICES.map((n) => (
            <option key={n} value={n}>
              {n === 0 ? t('screens.channels.add.none') : n}
            </option>
          ))}
        </select>
      </label>
      {addError && <p className="text-sm text-danger">{errorText(t, addError, i18n.language)}</p>}
    </Card>
  )
}

function ChannelRow({ ch }: { ch: WatchedChannel }) {
  const { t, i18n } = useTranslation()
  const { checking, patch, remove, check } = useChannelsStore()
  const templates = useTemplatesStore((s) => s.items)
  const busy = checking.includes(ch.id)
  const tone = !ch.enabled ? 'idle' : ch.last_error ? 'error' : 'ok'
  return (
    <Card className="flex flex-col gap-3" data-testid={`channel-${ch.id}`}>
      <div className="flex flex-wrap items-center gap-3">
        <StatusDot tone={tone === 'ok' ? 'success' : tone === 'error' ? 'danger' : 'neutral'} />
        <span className="text-base font-medium text-fg">{ch.channel}</span>
        <Badge>{t(`platform.${ch.platform}`)}</Badge>
        {ch.total_queued > 0 && <Badge tone="accent">{t('screens.channels.totalQueued', { count: ch.total_queued })}</Badge>}
        <div className="ml-auto flex items-center gap-2">
          <Button size="sm" onClick={() => void check(ch.id)} disabled={busy || !ch.enabled}>
            <RefreshCw className={cn('size-3.5', busy && 'animate-spin')} aria-hidden />
            {t('screens.channels.check')}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => void remove(ch.id)} aria-label={t('screens.channels.remove')}>
            <Trash2 className="size-3.5" aria-hidden />
          </Button>
        </div>
      </div>
      <p className="text-xs text-muted">
        {ch.last_error
          ? t('screens.channels.lastError', { error: errorText(t, { code: ch.last_error }, i18n.language) })
          : ch.last_checked
            ? t('screens.channels.lastChecked', { time: timeText(ch.last_checked, i18n.language), count: ch.last_queued })
            : t('screens.channels.notChecked')}
      </p>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-muted">
        <label className="flex cursor-pointer items-center gap-2">
          <input type="checkbox" className="accent-accent" checked={ch.enabled} onChange={(e) => void patch(ch.id, { enabled: e.target.checked })} />
          {t('screens.channels.enabled')}
        </label>
        <label className="flex cursor-pointer items-center gap-2">
          <input
            type="checkbox"
            className="accent-accent"
            checked={ch.auto_analyze}
            onChange={(e) => void patch(ch.id, { auto_analyze: e.target.checked })}
          />
          {t('screens.source.autoAnalyze')}
        </label>
        <label className="flex items-center gap-2">
          {t('screens.channels.minDuration')}
          <select
            value={ch.min_duration_min}
            onChange={(e) => void patch(ch.id, { min_duration_min: Number(e.target.value) })}
            className="rounded-lg border border-border bg-bg px-2 py-1 text-xs text-fg"
          >
            {[...new Set([...MIN_DURATIONS, ch.min_duration_min])].sort((a, b) => a - b).map((m) => (
              <option key={m} value={m}>
                {m === 0 ? t('screens.channels.anyLength') : t('screens.channels.minutes', { count: m })}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2" title={t('screens.channels.templateHint')}>
          {t('screens.channels.template')}
          <select
            value={ch.template_id ?? ''}
            onChange={(e) => void patch(ch.id, e.target.value ? { template_id: e.target.value } : { clear_template: true })}
            className="rounded-lg border border-border bg-bg px-2 py-1 text-xs text-fg"
          >
            <option value="">{t('screens.channels.noTemplate')}</option>
            {templates.map((tpl) => <option key={tpl.id} value={tpl.id}>{tpl.name}</option>)}
            {ch.template_id && !templates.some((tpl) => tpl.id === ch.template_id) && (
              <option value={ch.template_id}>{t('screens.channels.templateMissing')}</option>
            )}
          </select>
        </label>
      </div>
    </Card>
  )
}
