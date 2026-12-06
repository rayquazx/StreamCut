// Fast mode: the clip's piece of video is still downloading (engine answered `section_pending`).
// Shows the progress of the project's `sections` task and reloads the screen once it is done.
import { useEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Loader2, RotateCcw } from 'lucide-react'
import type { TaskInfo } from '@streamcut/shared'
import { errorText } from '../lib/errors'
import { formatBytes } from '../lib/format'
import { useEngineStore } from '../store/engine'
import { Button, Card, ProgressBar } from './ui'

/** The ref background video tasks of a project use (preview, pieces, full video): never the project's own. */
export const videoRef = (projectId: string) => `video:${projectId}`

/** The newest task of this kind for the project's video, if any. */
export function latestVideoTask(tasks: Record<string, TaskInfo>, projectId: string | undefined, kind: string): TaskInfo | null {
  if (!projectId) return null
  let best: TaskInfo | null = null
  for (const task of Object.values(tasks)) {
    if (task.ref === videoRef(projectId) && task.kind === kind && (!best || task.created_at > best.created_at)) best = task
  }
  return best
}

export function SectionPending({ projectId, onReady }: { projectId: string; onReady(): void }) {
  const { t, i18n } = useTranslation()
  const task = useEngineStore((s) => latestVideoTask(s.tasks, projectId, 'sections'))
  const handled = useRef<string | null>(null)

  useEffect(() => {
    // a finished task (even one that finished before this mounted) means: ask again, once per task
    if (task?.status === 'done' && handled.current !== task.id) {
      handled.current = task.id
      onReady()
    }
  }, [task?.status, task?.id, onReady])

  const failed = task?.status === 'failed'
  const done = task?.transfer?.downloaded_bytes
  return (
    <Card className="mx-auto flex w-full max-w-md flex-col items-center gap-3 py-8 text-center" data-testid="section-pending">
      {failed ? (
        <>
          <p className="text-sm text-danger">{errorText(t, { code: task.error_code ?? 'unknown' }, i18n.language)}</p>
          <Button onClick={onReady}>
            <RotateCcw className="size-4" aria-hidden />
            {t('fastMode.retry')}
          </Button>
        </>
      ) : (
        <>
          <Loader2 className="size-6 animate-spin text-muted" aria-hidden />
          <p className="text-sm text-fg">{t('fastMode.pieceLoading', { percent: Math.round((task?.progress ?? 0) * 100) })}</p>
          <ProgressBar value={task?.progress ?? 0} className="w-full" />
          <p className="text-xs text-subtle">
            {done ? `${formatBytes(done, i18n.language)} · ` : ''}
            {t('fastMode.pieceHint')}
          </p>
        </>
      )}
    </Card>
  )
}
