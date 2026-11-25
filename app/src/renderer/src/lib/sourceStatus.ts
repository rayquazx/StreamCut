// One status for the "Источник" step, shared by the sidebar and the header.
import type { LinkInfo, Project, TaskInfo } from '@streamcut/shared'
import type { BadgeTone } from '../components/ui'
import { isActive } from '../store/engine'

export type SourceStepState = 'checked' | 'downloading' | 'processing' | 'ready' | 'failed' | 'cancelled' | 'interrupted'

export interface SourceStepStatus {
  state: SourceStepState
  /** 0..100 while a task runs */
  percent?: number
}

export function sourceStepStatus(
  project: Project | null,
  task: TaskInfo | undefined,
  probe: LinkInfo | null,
): SourceStepStatus | null {
  if (task && isActive(task)) {
    const percent = Math.round(task.progress * 100)
    return { state: task.kind === 'download' && (task.stage ?? 'download') === 'download' ? 'downloading' : 'processing', percent }
  }
  if (project) {
    switch (project.status) {
      case 'ready':
        return { state: 'ready' }
      case 'failed':
        return { state: 'failed' }
      case 'cancelled':
        return { state: 'cancelled' }
      case 'interrupted':
      case 'downloading':
      case 'processing':
        // active status without a live task = engine restarted mid-way
        return { state: 'interrupted' }
      default:
        break
    }
  }
  return probe ? { state: 'checked' } : null
}

export const statusTone: Record<SourceStepState, BadgeTone> = {
  checked: 'neutral',
  downloading: 'accent',
  processing: 'accent',
  ready: 'success',
  failed: 'danger',
  cancelled: 'warning',
  interrupted: 'warning',
}
