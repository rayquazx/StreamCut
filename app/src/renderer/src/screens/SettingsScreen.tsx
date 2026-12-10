import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Download, Loader2, Play, RotateCw, X } from 'lucide-react'
import type { TaskInfo, ToolsStatus } from '@streamcut/shared'
import { errorText } from '../lib/errors'
import { EngineApiError } from '../api/engineClient'
import { Badge, Button, Card, CardTitle, ProgressBar, type BadgeTone } from '../components/ui'
import { isActive, useEngineStore } from '../store/engine'
import { ScreenLayout } from './ScreenLayout'
import { AiDeviceCard, LlmCard } from './AiCards'
import { AboutCard, BackgroundCard, FoldersCard, GpuCard, HotkeysCard, LanguageCard, LimitsCard, ReportCard } from './SettingsCards'

const statusTone: Record<TaskInfo['status'], BadgeTone> = {
  queued: 'neutral',
  running: 'accent',
  done: 'success',
  failed: 'danger',
  cancelled: 'warning',
}

export function SettingsScreen() {
  const { t } = useTranslation()
  return (
    <ScreenLayout title={t('screens.settings.title')} subtitle={t('screens.settings.subtitle')} hint={t('screens.settings.hint')}>
      <div className="grid gap-6 xl:grid-cols-2">
        <LanguageCard />
        <LimitsCard />
        <GpuCard />
        <AiDeviceCard />
        <LlmCard />
        <FoldersCard />
        <BackgroundCard />
        <HotkeysCard />
        <AboutCard />
        <ReportCard />
        <ToolsCard />
        <EngineDiagnostics />
      </div>
    </ScreenLayout>
  )
}

function EngineDiagnostics() {
  const { t } = useTranslation()
  const status = useEngineStore((s) => s.status)
  const client = useEngineStore((s) => s.client)
  const connected = useEngineStore((s) => s.connected)
  const [taskId, setTaskId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const task = useEngineStore((s) => (taskId ? s.tasks[taskId] : undefined))

  async function call(fn: () => Promise<TaskInfo>) {
    setError(null)
    try {
      const info = await fn()
      setTaskId(info.id)
    } catch (err) {
      setError(err instanceof EngineApiError ? err.code : 'unknown')
    }
  }

  const ready = Boolean(client && connected)
  const running = task ? isActive(task) : false

  return (
    <Card>
      <CardTitle>{t('screens.settings.diagnostics.title')}</CardTitle>
      <p className="text-sm text-muted">{t('screens.settings.diagnostics.description')}</p>

      <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
        <dt className="text-subtle">{t('engine.label')}</dt>
        <dd>{t(`engine.state.${status?.state ?? 'starting'}`)}</dd>
        <dt className="text-subtle">{t('screens.settings.diagnostics.url')}</dt>
        <dd className="num text-muted">{status?.url ?? '—'}</dd>
        <dt className="text-subtle">{t('screens.settings.diagnostics.version')}</dt>
        <dd className="num text-muted">{status?.version ?? '—'}</dd>
      </dl>

      <div className="mt-5 flex gap-2">
        <Button
          variant="primary"
          disabled={!ready || running}
          onClick={() => void call(() => client!.startDemoTask({ duration_s: 5, steps: 50 }))}
        >
          <Play className="size-4" aria-hidden />
          {t('screens.settings.diagnostics.run')}
        </Button>
        <Button variant="ghost" disabled={!running} onClick={() => task && void call(() => client!.cancelTask(task.id))}>
          <X className="size-4" aria-hidden />
          {t('common.cancel')}
        </Button>
      </div>

      {task && (
        <div className="mt-5 rounded-xl bg-surface-2 p-4">
          <div className="mb-2 flex items-center justify-between text-sm">
            <span>{t('screens.settings.diagnostics.lastTask')}</span>
            <div className="flex items-center gap-2">
              <span className="num text-muted">{Math.round(task.progress * 100)}%</span>
              <Badge tone={statusTone[task.status]}>{t(`task.status.${task.status}`)}</Badge>
            </div>
          </div>
          <ProgressBar value={task.progress} />
        </div>
      )}
      {error && <p className="mt-3 text-sm text-danger">{t(`errors.${error}`, { defaultValue: t('errors.unknown') })}</p>}
    </Card>
  )
}

function ToolsCard() {
  const { t, i18n } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const [tools, setTools] = useState<ToolsStatus | null>(null)
  const [taskId, setTaskId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const task = useEngineStore((s) => (taskId ? s.tasks[taskId] : undefined))
  const k = (key: string, opts: Record<string, string> = {}) => t(`screens.settings.ytdlp.${key}`, opts)

  useEffect(() => {
    if (!client) return
    void client.toolsStatus().then(setTools, () => setTools(null))
  }, [client])

  async function update() {
    if (!client) return
    setError(null)
    try {
      setTaskId((await client.updateYtdlp()).id)
    } catch (err) {
      setError(err instanceof EngineApiError ? err.code : 'unknown')
    }
  }

  const running = task ? isActive(task) : false
  const tool = (info?: { available: boolean; version?: string | null }) =>
    info ? (info.available ? (info.version ?? '✓') : <span className="text-danger">{k('missing')}</span>) : '—'

  return (
    <Card>
      <CardTitle>{k('title')}</CardTitle>
      <p className="text-sm text-muted">{k('description')}</p>
      <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
        <dt className="text-subtle">{k('ytdlp')}</dt>
        <dd className="num text-muted">
          {tool(tools?.ytdlp)}
          {tools?.ytdlp_latest && tools.ytdlp.version && tools.ytdlp_latest !== tools.ytdlp.version && (
            <span className="ml-2 text-warning" data-testid="ytdlp-newer">{k('newer', { version: tools.ytdlp_latest })}</span>
          )}
        </dd>
        <dt className="text-subtle">{k('ffmpeg')}</dt>
        <dd className="num text-muted">{tool(tools?.ffmpeg)}</dd>
        <dt className="text-subtle">{k('projectsDir')}</dt>
        <dd className="num truncate text-muted" title={tools?.projects_dir}>
          {tools ? (
            <button type="button" className="hover:text-fg" onClick={() => void window.streamcut?.showInFolder(tools.projects_dir)}>
              {tools.projects_dir}
            </button>
          ) : (
            '—'
          )}
        </dd>
      </dl>
      <div className="mt-5 flex flex-wrap items-center gap-2">
        <Button disabled={!client || running} onClick={() => void update()}>
          {running ? <Loader2 className="size-4 animate-spin" aria-hidden /> : <Download className="size-4" aria-hidden />}
          {running ? k('updating') : k('update')}
        </Button>
        {task?.status === 'done' && task.stage === 'restart_required' && (
          <Button variant="primary" onClick={() => void window.streamcut?.engine.restart()}>
            <RotateCw className="size-4" aria-hidden />
            {k('restart')}
          </Button>
        )}
      </div>
      {task?.status === 'done' && (
        <p className="mt-3 text-sm text-success">
          {task.stage === 'restart_required' ? k('updated', { version: task.message }) : k('upToDate', { version: task.message })}
        </p>
      )}
      {task?.status === 'failed' && (
        <p className="mt-3 text-sm text-danger">{errorText(t, { code: task.error_code ?? 'unknown' }, i18n.language)}</p>
      )}
      {error && <p className="mt-3 text-sm text-danger">{errorText(t, { code: error }, i18n.language)}</p>}
    </Card>
  )
}
