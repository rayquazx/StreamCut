import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { ClipboardPaste, Download, Link2, Loader2, MessageSquare, X } from 'lucide-react'
import type { QualityOption } from '@streamcut/shared'
import { Button, Card, CardTitle, cn } from '../../components/ui'
import { errorText } from '../../lib/errors'
import { formatBytes, formatDuration } from '../../lib/format'
import { PLATFORMS, looksLikeLink, platformOfUrl } from '../../lib/platform'
import { useEngineStore } from '../../store/engine'
import { useProjectStore } from '../../store/project'
import { useSourceStore } from '../../store/source'
import { AutoAnalyzeToggle, BatchLinks, FastModeToggle } from './BatchLinks'
import { ChannelPicker } from './ChannelPicker'
import { ProjectTaskPanel } from './ProjectTaskPanel'

export function sizeText(q: QualityOption | undefined, lang: string, approx: string): string | null {
  if (!q?.size_bytes) return null
  return `${q.size_is_approx ? approx : ''}${formatBytes(q.size_bytes, lang)}`
}

export function LinkCard() {
  const { t, i18n } = useTranslation()
  const lang = i18n.language
  const { url, probe, probing, probeError, qualityId, starting, startError } = useSourceStore()
  const { setUrl, check, selectQuality, startDownload, clear, takeBatch } = useSourceStore()
  const batch = useSourceStore((s) => s.batch)
  const channel = useSourceStore((s) => s.channel)
  const client = useEngineStore((s) => s.client)
  const project = useProjectStore((s) => s.current)
  const debounce = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => () => void (debounce.current && clearTimeout(debounce.current)), [])

  const detected = probe?.platform ?? platformOfUrl(url)
  const quality = probe?.qualities.find((q) => q.id === qualityId)
  const approx = t('screens.source.link.approx')
  const showProjectPanel = project?.source.kind === 'url'
  const showDownload = probe && (!showProjectPanel || probe.url !== project.source.url)

  function onChange(value: string) {
    stopDebounce()
    if (takeBatch(value)) return // several links: one project each, through the queue
    setUrl(value)
    const trimmed = value.trim()
    if (looksLikeLink(trimmed)) {
      debounce.current = setTimeout(() => {
        if (useSourceStore.getState().url === value) void check()
      }, 600)
    }
  }

  function stopDebounce() {
    if (debounce.current) clearTimeout(debounce.current)
    debounce.current = null
  }

  async function paste() {
    const text = (await window.streamcut?.readClipboardText().catch(() => '')) ?? ''
    if (!text.trim()) return
    stopDebounce()
    if (takeBatch(text)) return
    void check(text.trim())
  }

  return (
    <Card className="flex flex-col gap-4">
      <CardTitle>{t('screens.source.link.title')}</CardTitle>

      <div className="flex gap-2">
        <div className="flex h-12 min-w-0 flex-1 items-center gap-3 rounded-ctl border border-border bg-bg px-4 focus-within:border-accent">
          <Link2 className="size-4 shrink-0 text-subtle" aria-hidden />
          <input
            type="url"
            value={url}
            onChange={(e) => onChange(e.target.value)}
            onKeyDown={(e) => {
              if (e.key !== 'Enter') return
              stopDebounce()
              void check()
            }}
            placeholder={t('screens.source.link.placeholder')}
            aria-label={t('screens.source.link.title')}
            spellCheck={false}
            className="h-full min-w-0 flex-1 bg-transparent text-sm text-fg outline-none placeholder:text-subtle select-text"
          />
          {probing && <Loader2 className="size-4 shrink-0 animate-spin text-muted" aria-label={t('screens.source.link.checking')} />}
          {url && !probing && (
            <button
              type="button"
              onClick={() => {
                stopDebounce()
                clear()
              }}
              className="text-subtle hover:text-fg"
              aria-label={t('screens.source.link.clear')}
            >
              <X className="size-4" aria-hidden />
            </button>
          )}
        </div>
        <Button size="lg" className="h-12" onClick={() => void paste()} disabled={!client}>
          <ClipboardPaste className="size-4" aria-hidden />
          {t('screens.source.link.paste')}
        </Button>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {PLATFORMS.map((p) => (
          <span
            key={p}
            data-active={detected === p || undefined}
            className={cn(
              'rounded-full border px-3 py-1 text-xs font-medium transition',
              detected === p ? 'border-transparent bg-accent-gradient text-white' : 'border-border text-subtle',
            )}
          >
            {t(`platform.${p}`)}
          </span>
        ))}
      </div>

      {probing && <p className="text-sm text-muted">{t('screens.source.link.checking')}</p>}
      {probeError && <p className="text-sm text-danger">{errorText(t, probeError, lang)}</p>}

      {probe && (
        <>
          <p className="flex flex-wrap items-center gap-x-1.5 text-sm" data-testid="link-summary">
            <span className="text-success">{t('screens.source.link.recognized')}:</span>
            <span className="num text-fg">
              {[t(`platform.${probe.platform}`), formatDuration(probe.duration_s), quality?.label, sizeText(quality, lang, approx)]
                .filter(Boolean)
                .join(' · ')}
            </span>
            {probe.has_chat && (
              <span className="ml-1 inline-flex items-center gap-1 text-xs text-muted">
                <MessageSquare className="size-3" aria-hidden />
                {t('screens.source.link.chat')}
              </span>
            )}
          </p>

          <div>
            <div className="mb-2 text-xs text-subtle">{t('screens.source.link.quality')}</div>
            <div role="radiogroup" className="inline-flex flex-wrap gap-1 rounded-ctl border border-border bg-bg p-1">
              {probe.qualities.map((q) => (
                <button
                  key={q.id}
                  type="button"
                  role="radio"
                  aria-checked={q.id === qualityId}
                  onClick={() => selectQuality(q.id)}
                  className={cn(
                    'num flex flex-col items-center rounded-lg px-3 py-1.5 text-xs transition',
                    q.id === qualityId ? 'bg-surface-3 text-fg' : 'text-muted hover:text-fg',
                  )}
                >
                  <span className="font-medium">{q.label}</span>
                  <span className="text-[10px] text-subtle">{sizeText(q, lang, approx) ?? '—'}</span>
                </button>
              ))}
            </div>
          </div>
        </>
      )}

      {channel ? <ChannelPicker /> : batch.length > 0 && <BatchLinks />}

      {startError && <p className="text-sm text-danger">{errorText(t, startError, lang)}</p>}

      {showProjectPanel && <ProjectTaskPanel />}
      {showDownload && (
        <Button variant="primary" size="lg" disabled={!quality || starting} onClick={() => void startDownload()}>
          {starting ? <Loader2 className="size-4 animate-spin" aria-hidden /> : <Download className="size-4" aria-hidden />}
          {t('screens.source.link.download', { quality: quality?.label ?? '' })}
        </Button>
      )}
      {showDownload && <FastModeToggle durationS={probe.duration_s} />}
      {showDownload && <AutoAnalyzeToggle />}
    </Card>
  )
}
