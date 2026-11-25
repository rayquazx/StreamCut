import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Play, X } from 'lucide-react'
import type { TaskInfo } from '@streamcut/shared'
import { EngineApiError } from '../api/engineClient'
import { Badge, Button, Card, CardTitle, ProgressBar, type BadgeTone } from '../components/ui'
import { isActive, useEngineStore } from '../store/engine'
import { ScreenLayout, StubCard } from './ScreenLayout'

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
        <EngineDiagnostics />
        <StubCard text={t('screens.settings.placeholder')} stage={6} />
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
