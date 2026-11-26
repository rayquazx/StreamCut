import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { FolderOpen, Loader2, RotateCcw } from 'lucide-react'
import type { EncoderInfo } from '@streamcut/shared'
import { Button, Card, CardTitle, cn } from '../components/ui'
import { useEngineStore } from '../store/engine'
import { useSettingsStore } from '../store/settings'

function Segmented<T extends string | number>({ label, value, options, onChange }: {
  label: string
  value: T
  options: Array<[T, string]>
  onChange: (v: T) => void
}) {
  return (
    <div role="radiogroup" aria-label={label} className="flex flex-wrap gap-1 rounded-ctl border border-border bg-bg p-1">
      {options.map(([v, text]) => (
        <button key={String(v)} type="button" role="radio" aria-checked={value === v} onClick={() => onChange(v)}
          className={cn('rounded-lg px-3 py-1 text-xs', value === v ? 'bg-surface-3 text-fg' : 'text-muted hover:text-fg')}>
          {text}
        </button>
      ))}
    </div>
  )
}

export function LanguageCard() {
  const { t } = useTranslation()
  const { view, update } = useSettingsStore()
  if (!view) return null
  return (
    <Card>
      <CardTitle>{t('settingsCards.language.title')}</CardTitle>
      <Segmented label={t('settingsCards.language.title')} value={view.settings.language}
        options={[['ru', t('settingsCards.language.ru')], ['en', t('settingsCards.language.en')]]}
        onChange={(language) => update({ language })} />
    </Card>
  )
}

function FolderRow({ label, path, isDefault, onPick, onReset, hint }: {
  label: string; path: string; isDefault: boolean; onPick: () => void; onReset: () => void; hint?: string
}) {
  const { t } = useTranslation()
  return (
    <div className="flex flex-col gap-1">
      <span className="text-xs text-muted">{label}</span>
      <div className="flex items-center gap-2">
        <button type="button" className="num min-w-0 flex-1 truncate rounded-lg border border-border bg-bg px-2 py-1.5 text-left text-xs hover:border-white/30"
          title={path} onClick={() => void window.streamcut?.showInFolder(path)}>
          {path}
        </button>
        <Button size="sm" variant="secondary" onClick={onPick}>
          <FolderOpen className="size-3.5" aria-hidden />
          {t('settingsCards.folders.choose')}
        </Button>
        <Button size="sm" variant="ghost" disabled={isDefault} onClick={onReset} aria-label={t('settingsCards.folders.reset')}
          title={t('settingsCards.folders.reset')}>
          <RotateCcw className="size-3.5" aria-hidden />
        </Button>
      </div>
      {hint && <span className="text-[11px] text-subtle">{hint}</span>}
    </div>
  )
}

export function FoldersCard() {
  const { t } = useTranslation()
  const { view, update } = useSettingsStore()
  if (!view) return null
  const pick = async (key: 'projects_dir' | 'export_dir', current: string) => {
    const dir = await window.streamcut?.pickFolder(current)
    if (dir) update({ [key]: dir })
  }
  return (
    <Card className="flex flex-col gap-4">
      <CardTitle>{t('settingsCards.folders.title')}</CardTitle>
      <FolderRow label={t('settingsCards.folders.projects')} path={view.projects_dir} isDefault={!view.settings.projects_dir}
        onPick={() => void pick('projects_dir', view.projects_dir)} onReset={() => update({ projects_dir: null })}
        hint={t('settingsCards.folders.projectsHint')} />
      <FolderRow label={t('settingsCards.folders.export')} path={view.export_dir} isDefault={!view.settings.export_dir}
        onPick={() => void pick('export_dir', view.export_dir)} onReset={() => update({ export_dir: null })} />
    </Card>
  )
}

export function PerformanceCard() {
  const { t } = useTranslation()
  const { view, update } = useSettingsStore()
  if (!view) return null
  const s = view.settings
  const k = (key: string, o: Record<string, string | number> = {}) => t(`settingsCards.performance.${key}`, o)
  const threads = Math.max(1, Math.round((view.cpu_count * s.cpu_limit) / 100))
  const ramMax = Math.max(2, Math.floor(view.ram_total_gb))
  return (
    <Card className="flex flex-col gap-4">
      <CardTitle>{k('title')}</CardTitle>
      <label className="flex flex-col gap-1">
        <span className="flex justify-between text-xs text-muted">{k('cpu')}
          <span className="num">{k('cpuValue', { percent: s.cpu_limit, threads, cores: view.cpu_count })}</span></span>
        <input type="range" min={10} max={100} step={5} value={s.cpu_limit} aria-label={k('cpu')}
          onChange={(e) => update({ cpu_limit: Number(e.target.value) })} />
        <span className="text-[11px] text-subtle">{k('cpuHint')}</span>
      </label>
      <label className="flex flex-col gap-1">
        <span className="flex justify-between text-xs text-muted">{k('ram')}
          <span className="num">{s.ram_limit_gb == null ? k('ramOff') : k('ramValue', { gb: s.ram_limit_gb })}</span></span>
        <input type="range" min={1} max={ramMax + 1} step={1} value={s.ram_limit_gb ?? ramMax + 1} aria-label={k('ram')}
          onChange={(e) => {
            const v = Number(e.target.value)
            update({ ram_limit_gb: v > ramMax ? null : v })
          }} />
        <span className="text-[11px] text-subtle">{k('ramHint')}</span>
      </label>
      <div className="flex flex-col gap-1">
        <span className="text-xs text-muted">{k('priority')}</span>
        <Segmented label={k('priority')} value={s.priority} options={[['normal', k('normal')], ['low', k('low')]]}
          onChange={(priority) => update({ priority })} />
      </div>
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs text-muted">{k('parallel')}</span>
        <Segmented label={k('parallel')} value={s.parallel_exports} options={[[1, '1'], [2, '2'], [3, '3']]}
          onChange={(parallel_exports) => update({ parallel_exports })} />
      </div>
    </Card>
  )
}

export function GpuCard() {
  const { t } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const { view, update } = useSettingsStore()
  const [encoders, setEncoders] = useState<EncoderInfo[] | null>(null)
  useEffect(() => {
    if (!client) return
    let alive = true
    void client.listEncoders().then((e) => alive && setEncoders(e)).catch(() => alive && setEncoders([]))
    return () => {
      alive = false
    }
  }, [client])
  if (!view) return null
  const k = (key: string) => t(`settingsCards.gpu.${key}`)
  const hw = (encoders ?? []).filter((e) => e.kind !== 'cpu' && e.codec === 'h264')
  const options: Array<[typeof view.settings.encoder, string]> = [
    ['auto', k('auto')],
    ...hw.filter((e) => e.available).map((e) => [e.kind, e.label] as [typeof view.settings.encoder, string]),
    ['cpu', k('cpu')],
  ]
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle>{k('title')}</CardTitle>
      <span className="text-xs text-muted">{k('encoder')}</span>
      <Segmented label={k('encoder')} value={view.settings.encoder} options={options} onChange={(encoder) => update({ encoder })} />
      {encoders == null ? (
        <span className="flex items-center gap-2 text-xs text-subtle"><Loader2 className="size-3.5 animate-spin" aria-hidden />{k('probing')}</span>
      ) : (
        <ul className="flex flex-col gap-0.5 text-xs" data-testid="encoders">
          {hw.map((e) => (
            <li key={e.id} className="flex justify-between">
              <span>{e.label} <span className="num text-subtle">{e.id}</span></span>
              <span className={e.available ? 'text-success' : 'text-subtle'}>{e.available ? k('available') : k('unavailable')}</span>
            </li>
          ))}
        </ul>
      )}
      <span className="text-[11px] text-subtle">{k('hint')}</span>
    </Card>
  )
}

export function UpdatesCard() {
  const { t } = useTranslation()
  const { view, update } = useSettingsStore()
  const version = useEngineStore((s) => s.status?.version)
  if (!view) return null
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle>{t('settingsCards.updates.title')}</CardTitle>
      <div className="flex justify-between text-sm"><span className="text-muted">{t('settingsCards.updates.version')}</span><span className="num">{version ?? '—'}</span></div>
      <p className="text-xs text-subtle">{t('settingsCards.updates.app')}</p>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={view.settings.check_updates} onChange={(e) => update({ check_updates: e.target.checked })} />
        {t('settingsCards.updates.checkYtdlp')}
      </label>
    </Card>
  )
}
