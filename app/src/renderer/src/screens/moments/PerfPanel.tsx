import { useTranslation } from 'react-i18next'
import { Gauge } from 'lucide-react'
import { Card } from '../../components/ui'
import { formatDuration } from '../../lib/format'
import { useProjectStore } from '../../store/project'

const deviceLabel = (device: string | null | undefined, rules: string) => {
  if (!device) return '—'
  if (device === 'cuda') return 'GPU'
  if (device === 'cpu') return 'CPU'
  if (device === 'rules') return rules
  return device.startsWith('llm:') ? device.slice(4) : device
}

/** «Статистика анализа»: how long each step of the last run took, on what, and how fast vs realtime. */
export function PerfPanel() {
  const { t } = useTranslation()
  const perf = useProjectStore((s) => s.current?.analysis?.perf)
  const steps = perf?.steps ?? {}
  if (!perf || !Object.keys(steps).length) return null
  const speed = perf.total_s > 0 ? perf.media_s / perf.total_s : null
  return (
    <Card className="p-0">
      <details data-testid="perf-panel">
        <summary className="flex cursor-pointer select-none items-center gap-2 px-5 py-4 text-sm font-semibold">
          <Gauge className="size-4 text-muted" aria-hidden />
          {t('moments.perf.title')}
          <span className="ml-auto font-mono text-xs font-normal text-muted">
            {formatDuration(perf.total_s)}
            {speed ? ` · ×${speed.toFixed(1)}` : ''}
          </span>
        </summary>
        <div className="flex flex-col gap-3 px-5 pb-5">
          <p className="text-xs text-subtle">
            {t('moments.perf.summary', {
              media: formatDuration(perf.media_s),
              total: formatDuration(perf.total_s),
              model: perf.model ?? '—',
            })}
            {perf.batch_size ? ` · ${t('moments.perf.batch', { n: perf.batch_size })}` : ''}
            {perf.peak_rss_mb ? ` · ${t('moments.perf.ram', { mb: Math.round(perf.peak_rss_mb) })}` : ''}
          </p>
          <table className="w-full text-xs">
            <thead className="text-subtle">
              <tr>
                <th className="pb-1 text-left font-normal">{t('moments.perf.step')}</th>
                <th className="pb-1 text-right font-normal">{t('moments.perf.time')}</th>
                <th className="pb-1 text-right font-normal">{t('moments.perf.device')}</th>
                <th className="pb-1 text-right font-normal">{t('moments.perf.speed')}</th>
              </tr>
            </thead>
            <tbody className="font-mono">
              {Object.entries(steps).map(([name, s]) => (
                <tr key={name} data-testid={`perf-${name}`}>
                  <td className="py-0.5 font-sans text-muted">{t(`moments.analysis.stage.${name}`, { defaultValue: name })}</td>
                  <td className="py-0.5 text-right">{s.seconds < 60 ? t('moments.perf.seconds', { s: s.seconds.toFixed(1) }) : formatDuration(s.seconds)}</td>
                  <td className="py-0.5 text-right">{deviceLabel(s.device, t('moments.perf.rules'))}</td>
                  <td className="py-0.5 text-right">{s.rtf != null ? `×${s.rtf.toFixed(1)}` : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </Card>
  )
}
