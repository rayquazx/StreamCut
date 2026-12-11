import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { HOTKEYS, type HotkeyScope } from '../lib/hotkeys'
import { ExternalLink, FileArchive, FolderOpen, Loader2, RefreshCw, RotateCcw, Trash2 } from 'lucide-react'
import type { CacheInfo, GpuView, MoveRequest, UpdateInfo } from '@streamcut/shared'
import { Button, Card, CardTitle, cn } from '../components/ui'
import { formatBytes } from '../lib/format'
import { isActive, useEngineStore } from '../store/engine'
import { useSettingsStore } from '../store/settings'
import { useWizardStore } from '../store/wizard'
import { ModelCard } from './ModelCard'
import { notifyError } from '../lib/notify'

declare const __APP_VERSION__: string
declare const __APP_BUILD__: string

export function Segmented<T extends string | number>({ label, value, options, onChange }: {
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

export function Toggle({ label, hint, checked, onChange }: { label: string; hint?: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex cursor-pointer items-start justify-between gap-3 text-sm">
      <span>{label}{hint && <span className="block text-2xs text-subtle">{hint}</span>}</span>
      <button type="button" role="switch" aria-checked={checked} aria-label={label} onClick={() => onChange(!checked)}
        className={cn('relative mt-0.5 h-5 w-9 shrink-0 rounded-full transition', checked ? 'bg-accent' : 'bg-surface-3')}>
        <span className={cn('absolute top-0.5 size-4 rounded-full bg-white transition', checked ? 'left-[18px]' : 'left-0.5')} />
      </button>
    </label>
  )
}

export const row = (label: string, child: React.ReactNode) => (
  <div className="flex flex-col gap-1"><span className="text-xs text-muted">{label}</span>{child}</div>
)

export function LanguageCard() {
  const { t } = useTranslation()
  const { view, update } = useSettingsStore()
  if (!view) return null
  const k = (key: string) => t(`settingsCards.language.${key}`)
  return (
    <Card className="flex flex-col gap-4">
      <CardTitle>{k('title')}</CardTitle>
      {row(k('ui'), <Segmented label={k('ui')} value={view.settings.language}
        options={[['ru', k('ru')], ['en', k('en')]]} onChange={(language) => update({ language })} />)}
      {row(k('speech'), <Segmented label={k('speech')} value={view.settings.speech_language}
        options={[['auto', k('auto')], ['ru', k('ru')], ['en', k('en')]]} onChange={(speech_language) => update({ speech_language })} />)}
      <ModelCard bare />
      <div>
        <Button size="sm" variant="secondary" onClick={() => {
          useWizardStore.getState().reset()
          update({ setup_completed: false })
        }}>
          <RotateCcw className="size-3.5" aria-hidden />
          {k('rerunWizard')}
        </Button>
      </div>
    </Card>
  )
}

/** Channel watcher in the background: close to the tray, check interval, start with the OS. */
export function BackgroundCard() {
  const { t } = useTranslation()
  const { view, update } = useSettingsStore()
  const [atLogin, setAtLogin] = useState<boolean | null>(null)
  useEffect(() => {
    window.streamcut?.loginItem
      .get()
      .then(setAtLogin)
      .catch((err) => notifyError(err, 'settings.loginItem', { silent: true }))
  }, [])
  if (!view) return null
  const s = view.settings
  const k = (key: string) => t(`settingsCards.background.${key}`)
  return (
    <Card className="flex flex-col gap-4">
      <CardTitle>{k('title')}</CardTitle>
      <Toggle label={k('tray')} hint={k('trayHint')} checked={s.close_to_tray} onChange={(close_to_tray) => update({ close_to_tray })} />
      {atLogin !== null && (
        <Toggle label={k('login')} hint={k('loginHint')} checked={atLogin}
          onChange={(on) => {
            window.streamcut?.loginItem
              .set(on)
              .then(setAtLogin)
              .catch((err) => notifyError(err, 'settings.loginItem'))
          }} />
      )}
      {row(k('interval'), <Segmented label={k('interval')} value={s.watch_interval_min}
        options={[[15, '15'], [30, '30'], [60, '60'], [180, '180'], [360, '360']]}
        onChange={(watch_interval_min) => update({ watch_interval_min })} />)}
    </Card>
  )
}

export function LimitsCard() {
  const { t } = useTranslation()
  const { view, update } = useSettingsStore()
  if (!view) return null
  const s = view.settings
  const k = (key: string, o: Record<string, string | number> = {}) => t(`settingsCards.performance.${key}`, o)
  const cores = view.cpu_count
  const used = Math.max(1, Math.round((cores * s.cpu_limit) / 100))
  const ramMax = Math.max(2, Math.floor(view.ram_total_gb))
  return (
    <Card className="flex flex-col gap-4">
      <CardTitle>{k('title')}</CardTitle>
      <label className="flex flex-col gap-1">
        <span className="flex justify-between text-xs text-muted">{k('cpu')}<span className="num">{k('coresValue', { used, cores })}</span></span>
        <input type="range" min={1} max={cores} step={1} value={used} aria-label={k('cpu')}
          onChange={(e) => update({ cpu_limit: Math.max(10, Math.min(100, Math.round((Number(e.target.value) / cores) * 100))) })} />
        <span className="text-2xs text-subtle">{k('cpuHint')}</span>
      </label>
      <label className="flex flex-col gap-1">
        <span className="flex justify-between text-xs text-muted">{k('ram')}
          <span className="num">{s.ram_limit_gb == null ? k('ramOff') : k('ramValue', { gb: s.ram_limit_gb })}</span></span>
        <input type="range" min={1} max={ramMax + 1} step={1} value={s.ram_limit_gb ?? ramMax + 1} aria-label={k('ram')}
          onChange={(e) => {
            const v = Number(e.target.value)
            update({ ram_limit_gb: v > ramMax ? null : v })
          }} />
        <span className="text-2xs text-subtle">{k('ramHint')}</span>
      </label>
      <Toggle label={k('lowPriority')} hint={k('lowPriorityHint')} checked={s.priority === 'low'}
        onChange={(v) => update({ priority: v ? 'low' : 'normal' })} />
      <Toggle label={k('background')} hint={k('backgroundHint')} checked={s.background_render}
        onChange={(background_render) => update({ background_render })} />
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs text-muted">{k('parallel')}</span>
        <Segmented label={k('parallel')} value={s.parallel_exports} options={[[1, '1'], [2, '2'], [3, '3']]}
          onChange={(parallel_exports) => update({ parallel_exports })} />
      </div>
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs text-muted">{k('parallelDownloads')}</span>
        <Segmented label={k('parallelDownloads')} value={s.max_parallel_downloads} options={[[1, '1'], [2, '2'], [3, '3']]}
          onChange={(max_parallel_downloads) => update({ max_parallel_downloads })} />
      </div>
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs text-muted">{k('parallelAnalyses')}</span>
        <Segmented label={k('parallelAnalyses')} value={s.max_parallel_analyses} options={[[1, '1'], [2, '2']]}
          onChange={(max_parallel_analyses) => update({ max_parallel_analyses })} />
      </div>
      <span className="text-2xs text-subtle">{k('queueHint')}</span>
    </Card>
  )
}

export function GpuCard() {
  const { t } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const { view, update } = useSettingsStore()
  const [gpus, setGpus] = useState<GpuView | null>(null)
  const gpu = view?.settings.gpu
  const encoder = view?.settings.encoder
  useEffect(() => {
    if (!client) return
    let alive = true
    void client.listGpus().then((g) => alive && setGpus(g)).catch(() => alive && setGpus({ adapters: [], encoder: 'CPU' }))
    return () => {
      alive = false
    }
  }, [client, gpu, encoder])
  if (!view) return null
  const k = (key: string, o: Record<string, string> = {}) => t(`settingsCards.gpu.${key}`, o)
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle>{k('title')}</CardTitle>
      {row(k('choice'), <Segmented label={k('choice')} value={view.settings.gpu}
        options={[['auto', k('auto')], ['integrated', k('integrated')], ['discrete', k('discrete')]]}
        onChange={(g) => update({ gpu: g, encoder: 'auto' })} />)}
      {gpus == null ? (
        <span className="flex items-center gap-2 text-xs text-subtle"><Loader2 className="size-3.5 animate-spin" aria-hidden />{k('probing')}</span>
      ) : (
        <>
          <ul className="flex flex-col gap-0.5 text-xs" data-testid="gpus">
            {gpus.adapters.map((a) => (
              <li key={a.name} className="flex justify-between"><span>{a.name}</span><span className="text-subtle">{k(a.kind)}</span></li>
            ))}
          </ul>
          <span className="text-xs">{k('encoderNow', { encoder: gpus.encoder })}</span>
        </>
      )}
      <span className="text-2xs text-subtle">{k('hint')}</span>
    </Card>
  )
}

export function FoldersCard() {
  const { t, i18n } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const { view, load } = useSettingsStore()
  const [cacheInfo, setCache] = useState<CacheInfo | null>(null)
  const [moveTask, setMoveTask] = useState<string | null>(null)
  const task = useEngineStore((s) => (moveTask ? s.tasks[moveTask] : undefined))
  const [ask, setAsk] = useState<{ kind: MoveRequest['kind']; path: string | null } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const k = (key: string, o: Record<string, string> = {}) => t(`settingsCards.folders.${key}`, o)
  const refreshCache = useCallback(() => {
    if (client) void client.getCache().then(setCache).catch(() => setCache(null))
  }, [client])
  useEffect(refreshCache, [refreshCache, view?.settings.cache_dir])
  useEffect(() => {
    if (task && !isActive(task)) {
      void load()
      refreshCache()
    }
  }, [task, load, refreshCache])
  if (!view) return null

  async function choose(kind: MoveRequest['kind'], current: string) {
    const dir = await window.streamcut?.pickFolder(current)
    if (dir) setAsk({ kind, path: dir })
  }
  async function apply(move: boolean) {
    if (!client || !ask) return
    setError(null)
    try {
      const info = await client.changeFolder({ kind: ask.kind, path: ask.path, move })
      setMoveTask(info.id)
    } catch (err) {
      setError(String((err as { code?: string }).code ?? err))
    }
    setAsk(null)
  }
  const moving = task ? isActive(task) : false
  const rowFor = (kind: MoveRequest['kind'], label: string, path: string, isDefault: boolean) => (
    <div className="flex flex-col gap-1">
      <span className="text-xs text-muted">{label}</span>
      <div className="flex items-center gap-2">
        <button type="button" className="num min-w-0 flex-1 truncate rounded-lg border border-border bg-bg px-2 py-1.5 text-left text-xs hover:border-white/30"
          title={path} onClick={() => void window.streamcut?.showInFolder(path)}>{path}</button>
        <Button size="sm" variant="secondary" disabled={moving} onClick={() => void choose(kind, path)}>
          <FolderOpen className="size-3.5" aria-hidden />{k('choose')}
        </Button>
        <Button size="sm" variant="ghost" disabled={isDefault || moving} onClick={() => setAsk({ kind, path: null })}
          aria-label={k('reset')} title={k('reset')}><RotateCcw className="size-3.5" aria-hidden /></Button>
      </div>
    </div>
  )
  return (
    <Card className="flex flex-col gap-4">
      <CardTitle>{k('title')}</CardTitle>
      {rowFor('projects', k('projects'), view.projects_dir, !view.settings.projects_dir)}
      {rowFor('cache', k('cache'), view.cache_dir ?? k('cacheInProjects'), !view.settings.cache_dir)}
      {rowFor('export', k('export'), view.export_dir, !view.settings.export_dir)}
      <div className="flex items-center justify-between gap-2 text-sm">
        <span className="text-muted">{k('cacheSize')}: <span className="num text-fg">{cacheInfo ? formatBytes(cacheInfo.bytes, i18n.language) : '—'}</span></span>
        <Button size="sm" variant="ghost" disabled={!cacheInfo?.bytes} onClick={() => void client?.clearCache().then(setCache)}>
          <Trash2 className="size-3.5" aria-hidden />{k('clear')}
        </Button>
      </div>
      <span className="text-2xs text-subtle">{k('clearHint')}</span>
      {moving && <span className="flex items-center gap-2 text-xs text-muted"><Loader2 className="size-3.5 animate-spin" aria-hidden />{k('moving', { percent: String(Math.round((task?.progress ?? 0) * 100)) })}</span>}
      {error && <span className="text-xs text-danger">{t(`errors.${error}`, { defaultValue: error })}</span>}
      {ask && (
        <div role="dialog" aria-label={k('askTitle')} className="rounded-xl border border-accent/40 bg-surface-2 p-3 text-sm" data-testid="move-dialog">
          <p className="mb-2">{k('askTitle')}</p>
          <p className="num mb-3 truncate text-xs text-subtle">{ask.path ?? k('default')}</p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="primary" onClick={() => void apply(true)}>{k('moveYes')}</Button>
            <Button size="sm" variant="secondary" onClick={() => void apply(false)}>{k('moveNo')}</Button>
            <Button size="sm" variant="ghost" onClick={() => setAsk(null)}>{t('common.cancel')}</Button>
          </div>
        </div>
      )}
    </Card>
  )
}

const HOTKEY_SCOPES: HotkeyScope[] = ['player', 'moments', 'editor']

export function HotkeysCard() {
  const { t } = useTranslation()
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle>{t('settingsCards.hotkeys.title')}</CardTitle>
      {HOTKEY_SCOPES.map((scope) => (
        <section key={scope} className="flex flex-col gap-1.5">
          <h3 className="text-xs font-medium text-subtle">{t(`settingsCards.hotkeys.scopes.${scope}`)}</h3>
          <dl className="grid grid-cols-[minmax(7rem,auto)_1fr] gap-x-4 gap-y-1.5 text-sm">
            {HOTKEYS.filter((h) => h.scope === scope).map((h) => (
              <div key={h.action} className="contents">
                <dt className="flex flex-wrap gap-1">
                  {h.keys.map((k) => <kbd key={k} className="num rounded border border-border bg-bg px-1.5 py-0.5 text-xs">{k}</kbd>)}
                </dt>
                <dd className="text-muted">{t(`settingsCards.hotkeys.actions.${h.action}`)}</dd>
              </div>
            ))}
          </dl>
        </section>
      ))}
      <p className="text-xs text-subtle">{t('settingsCards.hotkeys.layout')}</p>
    </Card>
  )
}

/** «Сообщить о проблеме»: one zip with logs and system info (no personal data) on the Desktop. */
export function ReportCard() {
  const { t } = useTranslation()
  const [state, setState] = useState<{ busy: boolean; path: string | null; failed: boolean }>({ busy: false, path: null, failed: false })
  const k = (key: string, o: Record<string, string> = {}) => t(`settingsCards.report.${key}`, o)
  async function create() {
    setState({ busy: true, path: null, failed: false })
    try {
      const path = (await window.streamcut?.createReport()) ?? null
      setState({ busy: false, path, failed: !path })
    } catch (err) {
      setState({ busy: false, path: null, failed: true })
      notifyError(err, 'settings.report', { silent: true }) // the card shows the failure
    }
  }
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle>{k('title')}</CardTitle>
      <p className="text-sm text-muted">{k('description')}</p>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" disabled={state.busy} onClick={() => void create()}>
          {state.busy ? <Loader2 className="size-3.5 animate-spin" aria-hidden /> : <FileArchive className="size-3.5" aria-hidden />}
          {k('create')}
        </Button>
        <Button size="sm" variant="ghost" onClick={() => void window.streamcut?.openLogs()}>
          <FolderOpen className="size-3.5" aria-hidden />
          {k('openLogs')}
        </Button>
        {state.path && (
          <Button size="sm" variant="ghost" onClick={() => void window.streamcut?.showInFolder(state.path!)}>
            <FolderOpen className="size-3.5" aria-hidden />
            {k('show')}
          </Button>
        )}
      </div>
      {state.path && <p className="num break-all text-xs text-success" data-testid="report-path">{k('saved', { path: state.path })}</p>}
      {state.failed && <p className="text-xs text-danger">{k('failed')}</p>}
      <span className="text-2xs text-subtle">{k('logsHint')}</span>
    </Card>
  )
}

export function AboutCard() {
  const { t } = useTranslation()
  const { view, update } = useSettingsStore()
  const client = useEngineStore((s) => s.client)
  const engineVersion = useEngineStore((s) => s.status?.version)
  const [info, setInfo] = useState<UpdateInfo | null>(null)
  const [checking, setChecking] = useState(false)
  if (!view) return null
  const k = (key: string, o: Record<string, string> = {}) => t(`settingsCards.updates.${key}`, o)
  async function check() {
    if (!client) return
    setChecking(true)
    try {
      setInfo(await client.checkUpdates())
    } finally {
      setChecking(false)
    }
  }
  return (
    <Card className="flex flex-col gap-3">
      <CardTitle>{k('title')}</CardTitle>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        <dt className="text-subtle">{k('version')}</dt><dd className="num">{typeof __APP_VERSION__ === 'string' ? __APP_VERSION__ : '—'}</dd>
        <dt className="text-subtle">{k('build')}</dt><dd className="num">{typeof __APP_BUILD__ === 'string' ? __APP_BUILD__ : '—'}</dd>
        <dt className="text-subtle">{k('engine')}</dt><dd className="num">{engineVersion ?? '—'}</dd>
      </dl>
      {row(k('channel'), <Segmented label={k('channel')} value={view.settings.update_channel}
        options={[['stable', k('stable')], ['beta', k('beta')]]} onChange={(update_channel) => update({ update_channel })} />)}
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" disabled={!client || checking} onClick={() => void check()}>
          {checking ? <Loader2 className="size-3.5 animate-spin" aria-hidden /> : <RefreshCw className="size-3.5" aria-hidden />}
          {k('check')}
        </Button>
        {info && (
          <span className="text-xs" data-testid="update-result">
            {!info.configured ? k('notConfigured')
              : info.error ? k('failed')
                : info.has_update ? (
                  <button type="button" className="inline-flex items-center gap-1 text-accent underline" onClick={() => info.url && void window.streamcut?.openExternal(info.url)}>
                    {k('available', { version: info.latest ?? '' })}<ExternalLink className="size-3" aria-hidden />
                  </button>
                ) : k('latest')}
          </span>
        )}
      </div>
      <p className="text-2xs text-subtle">{k('app')}</p>
      <button type="button" className="self-start text-xs text-muted underline hover:text-fg" onClick={() => void window.streamcut?.openNotices()}>{k('notices')}</button>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={view.settings.check_updates} onChange={(e) => update({ check_updates: e.target.checked })} />
        {k('checkYtdlp')}
      </label>
    </Card>
  )
}
