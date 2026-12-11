// Sidebar «Очередь»: overall progress + one row per download / analysis / export job, also of other
// projects. Waiting jobs show their place in the queue and can be moved up; any job can be cancelled.
import { useTranslation } from 'react-i18next'
import { useShallow } from 'zustand/react/shallow'
import { ChevronUp, X } from 'lucide-react'
import type { TaskInfo } from '@streamcut/shared'
import { etaParts } from '../../lib/format'
import { notifyError } from '../../lib/notify'
import { selectActiveTasks, useEngineStore } from '../../store/engine'
import { useCompilationsStore } from '../../store/compilations'
import { useProjectStore } from '../../store/project'
import { ProgressBar } from '../ui'

/** Kinds that go through the engine's job queue (the rest are short previews / proxies). */
export const QUEUE_KINDS = new Set(['download', 'import', 'analysis', 'export', 'compilation'])

/** Running first, then waiting by place in the queue, then by creation time. */
export function queueOrder(tasks: TaskInfo[]): TaskInfo[] {
  const rank = (t: TaskInfo) => (t.status === 'running' ? 0 : 1)
  return tasks
    .filter((t) => QUEUE_KINDS.has(t.kind))
    .sort((a, b) => rank(a) - rank(b) || (a.queue_position ?? 0) - (b.queue_position ?? 0) || a.created_at - b.created_at)
}

export function QueuePanel() {
  const { t } = useTranslation()
  const active = useEngineStore(useShallow(selectActiveTasks))
  const jobs = queueOrder(active)
  const overall = active.length ? active.reduce((sum, task) => sum + task.progress, 0) / active.length : 0

  return (
    <section className="rounded-xl border border-border bg-surface px-3 py-3" aria-label={t('batch.title')}>
      <div className="flex items-center justify-between text-xs">
        <span className="font-medium text-fg">{t('batch.title')}</span>
        {active.length > 0 && <span className="num text-muted">{Math.round(overall * 100)}%</span>}
      </div>
      {active.length > 0 ? (
        <>
          <ProgressBar value={overall} className="mt-2" />
          <div className="mt-2 text-xs text-muted">{t('batch.running', { count: active.length })}</div>
          {jobs.length > 0 && (
            <ul className="mt-2 flex max-h-56 flex-col gap-1.5 overflow-y-auto" data-testid="queue-list">
              {jobs.map((job) => (
                <QueueRow key={job.id} task={job} />
              ))}
            </ul>
          )}
        </>
      ) : (
        <div className="mt-1.5 text-xs text-subtle">{t('batch.idle')}</div>
      )}
    </section>
  )
}

function QueueRow({ task }: { task: TaskInfo }) {
  const { t } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const compilation = useCompilationsStore((s) => (task.kind === 'compilation' ? s.items.find((c) => c.task_id === task.id)?.title : undefined))
  const projectName = useProjectStore((s) => {
    const p = s.current?.id === task.ref ? s.current : s.recent.find((x) => x.id === task.ref)
    return p?.name ?? task.ref ?? ''
  })
  const name = compilation ?? projectName
  const queued = task.status === 'queued' && task.queue_position != null
  const eta = etaParts(task.eta_s)
  const status = queued
    ? t('batch.queued', { position: task.queue_position })
    : [`${Math.round(task.progress * 100)}%`, eta ? t(`eta.${eta.unit}`, { count: eta.count }) : null].filter(Boolean).join(' · ')

  async function act(fn: () => Promise<unknown>, context: string) {
    try {
      await fn()
    } catch (err) {
      notifyError(err, context)
    }
  }

  return (
    <li className="group rounded-lg bg-surface-2 px-2 py-1.5" data-testid="queue-row">
      <div className="flex items-center gap-1.5">
        <span className="min-w-0 flex-1 truncate text-xs text-fg" title={name}>
          {t(`batch.kind.${task.kind}`)} · {name}
        </span>
        {queued && (task.queue_position ?? 0) > 1 && client && (
          <button type="button" aria-label={t('batch.moveUp')} title={t('batch.moveUp')} className="text-subtle hover:text-fg"
            onClick={() => void act(() => client.promoteTask(task.id), 'queue.promote')}>
            <ChevronUp className="size-3.5" aria-hidden />
          </button>
        )}
        {client && (
          <button type="button" aria-label={t('batch.cancel')} title={t('batch.cancel')} className="text-subtle hover:text-danger"
            onClick={() => void act(() => client.cancelTask(task.id), 'queue.cancel')}>
            <X className="size-3.5" aria-hidden />
          </button>
        )}
      </div>
      <div className="num mt-0.5 text-[11px] text-subtle">{status}</div>
      {!queued && <ProgressBar value={task.progress} className="mt-1 h-1" />}
    </li>
  )
}
