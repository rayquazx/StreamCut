// Under a task's progress bar: is anything actually working? The engine's processes started by this
// task (ffmpeg · PID · CPU, from the WS system snapshot), the chat message count, and a warning when
// the progress has not moved for a long time and no process of the task is alive.
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Cpu, RotateCw, TriangleAlert, X } from 'lucide-react'
import type { ProcessUsage, TaskInfo } from '@streamcut/shared'
import { Button } from './ui'
import { useEngineStore } from '../store/engine'

/** No progress for this long and no live process of the task: show the warning. */
export const STALL_WARNING_MS = 90_000

const EMPTY: ProcessUsage[] = []

export function taskProcesses(processes: ProcessUsage[] | undefined, taskId: string): ProcessUsage[] {
  return processes?.filter((p) => p.task_id === taskId) ?? EMPTY
}

/** Milliseconds since the task's progress (or stage / count) last changed; re-renders every few seconds. */
export function useSinceProgress(task: TaskInfo, tickMs = 5000): number {
  const key = `${task.id}|${task.progress}|${task.stage ?? ''}|${task.count ?? ''}|${task.paused}`
  const last = useRef({ key, at: Date.now() })
  if (last.current.key !== key) last.current = { key, at: Date.now() }
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), tickMs)
    return () => clearInterval(id)
  }, [tickMs])
  return Math.max(0, now - last.current.at)
}

interface Props {
  task: TaskInfo
  onCancel?: () => void
  onRetry?: () => void
  /** Off where progress may legitimately stand still with no process (long single steps). */
  stallWarning?: boolean
}

export function TaskActivity({ task, onCancel, onRetry, stallWarning = true }: Props) {
  const { t, i18n } = useTranslation()
  const processes = useEngineStore((s) => s.system?.processes)
  const procs = taskProcesses(processes, task.id)
  const since = useSinceProgress(task)
  const num = new Intl.NumberFormat(i18n.language)
  const stalled =
    stallWarning && task.status === 'running' && !task.paused && procs.length === 0 && since >= STALL_WARNING_MS
  const showCount = task.stage === 'chat' && task.count != null
  if (!procs.length && !showCount && !stalled) return null
  return (
    <div className="flex flex-col gap-2 text-xs text-muted" data-testid="task-activity">
      {(procs.length > 0 || showCount) && (
        <div className="num flex flex-wrap items-center gap-x-3 gap-y-1">
          {procs.map((p) => (
            <span key={p.pid} className="inline-flex items-center gap-1" title={t('taskActivity.processHint')}>
              <Cpu className="size-3" aria-hidden />
              {t('taskActivity.process', {
                name: p.name.replace(/\.exe$/i, ''),
                pid: p.pid,
                cpu: num.format(Math.round(p.cpu_percent)),
              })}
            </span>
          ))}
          {showCount && <span>{t('taskActivity.chatMessages', { count: task.count ?? 0, n: num.format(task.count ?? 0) })}</span>}
        </div>
      )}
      {stalled && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-warning/30 bg-warning/10 p-2 text-warning"
        >
          <span className="inline-flex items-start gap-1.5">
            <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
            {t('taskActivity.stalled', { minutes: Math.floor(since / 60_000) })}
          </span>
          <span className="flex gap-1">
            {onRetry && (
              <Button variant="secondary" size="sm" onClick={onRetry}>
                <RotateCw className="size-3.5" aria-hidden />
                {t('common.retry')}
              </Button>
            )}
            {onCancel && (
              <Button variant="ghost" size="sm" onClick={onCancel}>
                <X className="size-3.5" aria-hidden />
                {t('common.cancel')}
              </Button>
            )}
          </span>
        </div>
      )}
    </div>
  )
}
