// Fast mode on the Source screen: what is downloaded (pieces, preview), and the way out (the full video).
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Download, Loader2, Zap } from 'lucide-react'
import type { Project } from '@streamcut/shared'
import { latestVideoTask } from '../../components/SectionPending'
import { Button, ProgressBar } from '../../components/ui'
import { isActive, useEngineStore } from '../../store/engine'
import { formatBytes } from '../../lib/format'
import { notifyError } from '../../lib/notify'

export function FastModeInfo({ project }: { project: Project }) {
  const { t, i18n } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const preview = useEngineStore((s) => latestVideoTask(s.tasks, project.id, 'preview_video'))
  const full = useEngineStore((s) => latestVideoTask(s.tasks, project.id, 'full_video'))
  const addTask = useEngineStore((s) => s.addTask)
  const [asking, setAsking] = useState(false)

  if (project.source.fast_fallback && !project.source.fast_mode) {
    return <p className="text-xs text-subtle" data-testid="fast-fallback">{t('fastMode.fallback')}</p>
  }
  if (!project.source.fast_mode) return null

  const pieces = project.sections ?? []
  const bytes = pieces.reduce((sum, s) => sum + (s.size_bytes ?? 0), 0)
  const downloading = full && isActive(full) ? full : preview && isActive(preview) ? preview : null

  async function downloadFull() {
    if (!client) return
    setAsking(true)
    try {
      addTask(await client.downloadFullVideo(project.id))
    } catch (err) {
      notifyError(err, 'source.fullVideo')
    } finally {
      setAsking(false)
    }
  }

  return (
    <div className="flex flex-col gap-2 rounded-ctl border border-border bg-bg p-3" data-testid="fast-mode-info">
      <p className="flex items-center gap-1.5 text-xs font-medium text-fg">
        <Zap className="size-3.5 text-accent" aria-hidden />
        {t('fastMode.title')}
      </p>
      <p className="num text-xs text-muted">
        {pieces.length ? t('fastMode.pieces', { count: pieces.length, size: formatBytes(bytes, i18n.language) }) : t('fastMode.noPieces')}
        {project.paths?.preview ? ` · ${t('fastMode.previewReady')}` : ''}
      </p>
      {downloading && (
        <div className="flex flex-col gap-1">
          <p className="num text-xs text-subtle">
            {t(downloading.kind === 'full_video' ? 'fastMode.fullLoading' : 'fastMode.previewLoading', {
              percent: Math.round(downloading.progress * 100),
            })}
          </p>
          <ProgressBar value={downloading.progress} />
        </div>
      )}
      {!(full && isActive(full)) && (
        <Button size="sm" onClick={() => void downloadFull()} disabled={!client || asking}>
          {asking ? <Loader2 className="size-3.5 animate-spin" aria-hidden /> : <Download className="size-3.5" aria-hidden />}
          {t('fastMode.downloadFull', { quality: project.source.quality_label ?? '' })}
        </Button>
      )}
    </div>
  )
}
