import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Download, Loader2 } from 'lucide-react'
import type { ModelInfo, WhisperModelName } from '@streamcut/shared'
import { Badge, Button, Card, CardTitle, ProgressBar, cn } from '../components/ui'
import { formatBytes } from '../lib/format'
import { isActive, useEngineStore } from '../store/engine'
import { useSettingsStore } from '../store/settings'

const OPTIONS: WhisperModelName[] = ['small', 'medium', 'turbo']

/** Whisper model choice + optional pre-download of the larger model. */
export function ModelCard({ bare = false }: { bare?: boolean }) {
  const { t, i18n } = useTranslation()
  const client = useEngineStore((s) => s.client)
  const { whisperModel, setWhisperModel } = useSettingsStore()
  const [models, setModels] = useState<ModelInfo[]>([])
  const [taskId, setTaskId] = useState<string | null>(null)
  const task = useEngineStore((s) => (taskId ? s.tasks[taskId] : undefined))
  const k = (key: string, opts: Record<string, string> = {}) => t(`screens.settings.model.${key}`, opts)

  useEffect(() => {
    if (!client) return
    void client.listModels().then(setModels, () => setModels([]))
  }, [client, task?.status])

  const info = (name: WhisperModelName) => models.find((m) => m.id === `whisper-${name}`)
  const downloading = task ? isActive(task) : false

  const Wrap = bare ? 'div' : Card
  return (
    <Wrap>
      {!bare && <CardTitle>{k('title')}</CardTitle>}
      <p className="text-sm text-muted">{k('description')}</p>
      <div role="radiogroup" className="mt-4 flex flex-col gap-2">
        {OPTIONS.map((name) => {
          const m = info(name)
          return (
            <button
              key={name}
              type="button"
              role="radio"
              aria-checked={whisperModel === name}
              onClick={() => {
                setWhisperModel(name)
                // medium / turbo are fetched on first choice, no restart needed
                const m = info(name)
                if (m && !m.installed && !downloading) void client?.downloadModel(m.id).then((t_) => setTaskId(t_.id))
              }}
              className={cn(
                'flex items-center justify-between gap-3 rounded-xl border px-3 py-2.5 text-left text-sm transition',
                whisperModel === name ? 'border-accent/60 bg-accent/10' : 'border-border hover:bg-surface-2',
              )}
            >
              <span>
                <span className="font-medium">{k(`${name}.label`)}</span>
                <span className="block text-xs text-subtle">{k(`${name}.hint`)}</span>
              </span>
              <span className="flex items-center gap-2">
                <span className="num text-xs text-subtle">{m ? formatBytes(m.approx_bytes, i18n.language) : ''}</span>
                {m && <Badge tone={m.installed ? 'success' : 'neutral'}>{m.installed ? k('installed') : k('notInstalled')}</Badge>}
              </span>
            </button>
          )
        })}
      </div>
      {info(whisperModel) && !info(whisperModel)!.installed && (
        <div className="mt-4 flex flex-col gap-2">
          <Button
            disabled={!client || downloading}
            onClick={() => void client?.downloadModel(`whisper-${whisperModel}`).then((t_) => setTaskId(t_.id))}
          >
            {downloading ? <Loader2 className="size-4 animate-spin" aria-hidden /> : <Download className="size-4" aria-hidden />}
            {k('download')}
          </Button>
          {downloading && task && <ProgressBar value={task.progress} />}
          <p className="text-xs text-subtle">{k('lazy')}</p>
        </div>
      )}
    </Wrap>
  )
}
