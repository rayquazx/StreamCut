import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Film, HardDrive } from 'lucide-react'
import type { Project, ProjectStatus } from '@streamcut/shared'
import { Badge, Card, CardTitle, cn, type BadgeTone } from '../../components/ui'
import { formatDuration } from '../../lib/format'
import { errorText, toUiError, type UiError } from '../../lib/errors'
import { useEngineStore } from '../../store/engine'
import { useProjectStore } from '../../store/project'
import { useSourceStore } from '../../store/source'

const tone: Record<ProjectStatus, BadgeTone> = {
  created: 'neutral',
  downloading: 'accent',
  processing: 'accent',
  ready: 'success',
  failed: 'danger',
  cancelled: 'warning',
  interrupted: 'warning',
}

export function RecentProjects({ limit = 6 }: { limit?: number }) {
  const { t, i18n } = useTranslation()
  const [opening, setOpening] = useState(false)
  const [error, setError] = useState<UiError | null>(null)
  const client = useEngineStore((s) => s.client)
  const recent = useProjectStore((s) => s.recent)
  const current = useProjectStore((s) => s.current)
  const openProject = useProjectStore((s) => s.open)
  const clearLink = useSourceStore((s) => s.clear)

  async function open(p: Project) {
    setError(null)
    setOpening(true)
    try {
      if (await openProject(p.id)) clearLink()
    } catch (err) {
      setError(toUiError(err))
    } finally {
      setOpening(false)
    }
  }

  return (
    <Card className="flex flex-col">
      <CardTitle>{t('screens.source.recent.title')}</CardTitle>
      {error && <p role="alert" className="py-2 text-sm text-danger">{errorText(t, error, i18n.language)}</p>}
      {recent.length === 0 ? (
        <p className="py-6 text-center text-sm text-subtle">{t('screens.source.recent.empty')}</p>
      ) : (
        <ul className="-mx-2 flex flex-col">
          {recent.slice(0, limit).map((p) => (
            <li key={p.id}>
              <button
                type="button"
                disabled={!client || opening}
                onClick={() => void open(p)}
                aria-current={current?.id === p.id || undefined}
                className={cn(
                  'flex w-full items-center gap-3 rounded-ctl px-2 py-2 text-left transition hover:bg-surface-2',
                  current?.id === p.id && 'bg-surface-2',
                )}
              >
                <div className="grid size-9 shrink-0 place-items-center rounded-lg bg-surface-3 text-muted">
                  {p.source.kind === 'file' ? <HardDrive className="size-4" aria-hidden /> : <Film className="size-4" aria-hidden />}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm">{p.name}</div>
                  <div className="num text-xs text-subtle">
                    {[p.source.platform ? t(`platform.${p.source.platform}`) : null, formatDuration(p.metadata.duration_s), new Date(p.updated_at * 1000).toLocaleDateString()]
                      .filter(Boolean)
                      .join(' · ')}
                  </div>
                </div>
                <Badge tone={tone[p.status]}>{t(`project.status.${p.status}`)}</Badge>
              </button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}
