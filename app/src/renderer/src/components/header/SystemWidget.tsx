// Live CPU / RAM / GPU / disk from the engine (WebSocket `system`, ~2 s), who uses resources, global pause.
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Pause, Play, X } from 'lucide-react'
import type { SystemSnapshot } from '@streamcut/shared'
import { formatBytes } from '../../lib/format'
import { useEngineStore } from '../../store/engine'
import { cn } from '../ui'
import { notifyError } from '../../lib/notify'

type Metric = 'cpu' | 'ram' | 'gpu' | 'disk'

export function level(percent: number | null): 'ok' | 'warn' | 'high' {
  if (percent == null) return 'ok'
  return percent >= 90 ? 'high' : percent >= 70 ? 'warn' : 'ok'
}

export function metricValues(s: SystemSnapshot | null, lang: string): Record<Metric, { text: string; percent: number | null; title: string }> {
  const dash = { text: '—', percent: null, title: '' }
  if (!s) return { cpu: dash, ram: dash, gpu: dash, disk: dash }
  const ramPct = (s.ram_used_bytes / s.ram_total_bytes) * 100
  const disk = s.disks[0]
  const diskUsed = disk ? (1 - disk.free_bytes / disk.total_bytes) * 100 : null
  const gpu = s.gpu?.util_percent ?? null
  return {
    cpu: { text: `${Math.round(s.cpu_percent)}%`, percent: s.cpu_percent, title: '' },
    ram: {
      text: `${Math.round(ramPct)}%`, percent: ramPct,
      title: `${formatBytes(s.ram_used_bytes, lang)} / ${formatBytes(s.ram_total_bytes, lang)}`,
    },
    gpu: { text: gpu == null ? '—' : `${Math.round(gpu)}%`, percent: gpu, title: s.gpu?.name ?? '' },
    disk: disk
      ? { text: formatBytes(disk.free_bytes, lang), percent: diskUsed, title: disk.path }
      : dash,
  }
}

const TONE = { ok: 'text-fg', warn: 'text-warning', high: 'text-danger' } as const

const fmtTemp = (v: number | null | undefined) => (v == null ? '—' : Math.round(v) + ' °C')

export function SystemWidget() {
  const { t, i18n } = useTranslation()
  const system = useEngineStore((s) => s.system)
  const client = useEngineStore((s) => s.client)
  const [open, setOpen] = useState(false)
  const [pending, setPending] = useState<boolean | null>(null)
  const box = useRef<HTMLDivElement>(null)
  const paused = pending ?? system?.paused ?? false
  const values = metricValues(system, i18n.language)

  useEffect(() => {
    if (pending != null && system && system.paused === pending) setPending(null)
  }, [system, pending])

  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false)
    }
    window.addEventListener('mousedown', close)
    return () => window.removeEventListener('mousedown', close)
  }, [open])

  async function togglePause() {
    if (!client) return
    const next = !paused
    setPending(next)
    try {
      await (next ? client.pauseProcessing() : client.resumeProcessing())
    } catch (err) {
      setPending(null)
      notifyError(err, next ? 'system.pause' : 'system.resume')
    }
  }

  return (
    <div ref={box} className="app-no-drag relative flex items-center gap-2">
      {paused && (
        <span className="rounded-lg bg-warning/15 px-2 py-1 text-xs text-warning" data-testid="paused-badge" title={t('system.pausedHint')}>
          {t('system.paused')}
        </span>
      )}
      {system?.waiting_for_memory && (
        <span className="rounded-lg bg-warning/15 px-2 py-1 text-xs text-warning">{t('system.waitingMemory')}</span>
      )}
      <div className="flex items-center gap-1 rounded-ctl border border-border bg-surface px-1.5 py-1">
        <button type="button" onClick={() => setOpen((o) => !o)} className="flex items-center gap-1" aria-expanded={open}
          aria-label={t('system.title')} data-testid="system-metrics">
          {(['cpu', 'ram', 'gpu', 'disk'] as const).map((m) => (
            <span key={m} className="flex items-baseline gap-1.5 rounded-lg px-2 py-0.5 hover:bg-surface-2" title={values[m].title}>
              <span className="text-[11px] text-subtle">{t(`system.${m}`)}</span>
              <span className={cn('num text-xs', m === 'disk' ? 'text-muted' : TONE[level(values[m].percent)])}>{values[m].text}</span>
            </span>
          ))}
        </button>
        <button type="button" onClick={() => void togglePause()} disabled={!client}
          aria-label={paused ? t('system.resume') : t('system.pause')} title={paused ? t('system.resume') : t('system.pause')}
          className={cn('ml-1 grid size-7 place-items-center rounded-lg hover:bg-surface-2 disabled:opacity-40',
            paused ? 'text-warning' : 'text-muted')}>
          {paused ? <Play className="size-3.5" aria-hidden /> : <Pause className="size-3.5" aria-hidden />}
        </button>
      </div>
      {open && (
        <div role="dialog" aria-label={t('system.title')}
          className="absolute top-full right-0 z-50 mt-2 w-80 rounded-card border border-border bg-surface p-4 shadow-2xl" data-testid="system-popover">
          <div className="mb-3 flex items-center justify-between text-sm">
            <span className="font-semibold">{t('system.panelTitle')}</span>
            <button type="button" onClick={() => setOpen(false)} aria-label={t('system.close')} className="grid size-6 place-items-center rounded-md text-muted hover:bg-surface-2 hover:text-fg">
              <X className="size-4" aria-hidden />
            </button>
          </div>
          {system && (
            <dl className="mb-3 grid grid-cols-[auto_1fr_auto] gap-x-3 gap-y-1 text-xs" data-testid="system-details">
              <dt className="text-subtle">{t('system.cpu')}</dt>
              <dd className="num">{Math.round(system.cpu_percent)}% <span className="text-subtle">{t('system.temp', { value: fmtTemp(system.cpu_temp_c) })}</span></dd>
              <dd className="num text-subtle">{t('system.peak', { value: Math.round(system.cpu_peak_5m) })}</dd>
              <dt className="text-subtle">{t('system.ram')}</dt>
              <dd className="num">{formatBytes(system.ram_used_bytes, i18n.language)} / {formatBytes(system.ram_total_bytes, i18n.language)}</dd>
              <dd className="num text-subtle">{t('system.peak', { value: Math.round(system.ram_peak_5m) })}</dd>
              <dt className="text-subtle">{t('system.gpu')}</dt>
              <dd className="num">{system.gpu?.util_percent != null ? Math.round(system.gpu.util_percent) + '%' : '—'} <span className="text-subtle">{t('system.temp', { value: fmtTemp(system.gpu?.temp_c) })}</span></dd>
              <dd className="num text-subtle">{system.gpu_peak_5m != null ? t('system.peak', { value: Math.round(system.gpu_peak_5m) }) : ''}</dd>
            </dl>
          )}
          <div className="mb-2 flex items-center justify-between text-xs">
            <span className="font-medium">{t('system.title')}</span>
            {system && (
              <span className="num text-muted">
                {t('system.app')}: {Math.round(system.app_cpu_percent)}% · {formatBytes(system.app_rss_bytes, i18n.language)}
              </span>
            )}
          </div>
          {system?.processes.length ? (
            <ul className="flex flex-col gap-1">
              {system.processes.slice(0, 8).map((p) => (
                <li key={p.pid} className="flex items-center justify-between gap-2 text-xs">
                  <span className="truncate">
                    {t(`system.label.${p.label}`, { defaultValue: p.label })} <span className="text-subtle">· {p.name}</span>
                  </span>
                  <span className="num shrink-0 text-muted">{p.cpu_percent.toFixed(1)}% · {formatBytes(p.rss_bytes, i18n.language)}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-xs text-subtle">{t('system.none')}</p>
          )}
          <div className="mt-3 border-t border-border pt-2 text-xs text-muted">
            {system?.gpu ? `${system.gpu.name}${system.gpu.util_percent != null ? ` · ${Math.round(system.gpu.util_percent)}%` : ''}` : t('system.gpuNone')}
            {system?.disks.map((d) => (
              <div key={d.path} className="num truncate" title={d.path}>{d.path.slice(0, 3)} {t('system.free', { free: formatBytes(d.free_bytes, i18n.language) })}</div>
            ))}
            {system && <div className="num mt-1 text-subtle">{t('system.selfCost', { value: system.sampler_cpu_percent.toFixed(2) })}</div>}
          </div>
        </div>
      )}
    </div>
  )
}
