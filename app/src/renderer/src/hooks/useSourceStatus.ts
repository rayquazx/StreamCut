import { useEngineStore } from '../store/engine'
import { selectProjectTask, useProjectStore } from '../store/project'
import { useSourceStore } from '../store/source'
import { sourceStepStatus, type SourceStepStatus } from '../lib/sourceStatus'

/** Status of the source step for the current project (or the probed link). */
export function useSourceStatus(): SourceStepStatus | null {
  const project = useProjectStore((s) => s.current)
  const task = useEngineStore((s) => selectProjectTask(s.tasks, project))
  const probe = useSourceStore((s) => s.probe)
  return sourceStepStatus(project, task, probe)
}
