import { useState, type DragEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { FileVideo, Upload } from 'lucide-react'
import { SUPPORTED_VIDEO_EXTENSIONS } from '@streamcut/shared'
import { Button, Card, CardTitle, cn } from '../../components/ui'
import { errorText } from '../../lib/errors'
import { useEngineStore } from '../../store/engine'
import { useProjectStore } from '../../store/project'
import { useSourceStore } from '../../store/source'
import { ProjectTaskPanel } from './ProjectTaskPanel'
import { logWarn } from '../../lib/notify'
import { AutoAnalyzeToggle } from './BatchLinks'

export function FileImportCard() {
  const { t, i18n } = useTranslation()
  const [over, setOver] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const importFile = useSourceStore((s) => s.importFile)
  const starting = useSourceStore((s) => s.starting)
  const client = useEngineStore((s) => s.client)
  const project = useProjectStore((s) => s.current)
  const showPanel = project?.source.kind === 'file'

  function accept(path: string | null | undefined) {
    setError(null)
    if (!path) return
    const filename = path.split(/[/\\]/).pop() ?? ''
    const ext = /\.([^.]+)$/.exec(filename)?.[1]?.toLowerCase() ?? ''
    if (!(SUPPORTED_VIDEO_EXTENSIONS as readonly string[]).includes(ext)) {
      setError(errorText(t, { code: 'unsupported_format', params: { ext: ext ? `.${ext}` : filename } }, i18n.language))
      return
    }
    void importFile(path)
  }

  function showFileError() {
    setError(t('screens.source.file.accessError'))
  }

  function onDrop(e: DragEvent) {
    e.preventDefault()
    setOver(false)
    const file = e.dataTransfer.files[0]
    if (!file) return
    try {
      const path = window.streamcut?.getPathForFile(file)
      if (path) accept(path)
      else showFileError()
    } catch (err) {
      logWarn('source.drop', 'cannot resolve the dropped file path', err)
      showFileError()
    }
  }

  return (
    <Card className="flex flex-col gap-4">
      <CardTitle>{t('screens.source.file.title')}</CardTitle>
      <div
        onDragOver={(e) => {
          e.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
        data-testid="dropzone"
        className={cn(
          'flex min-h-40 flex-col items-center justify-center gap-3 rounded-xl border border-dashed p-6 text-center transition',
          over ? 'border-accent bg-accent/10' : 'border-border',
        )}
      >
        <div className="grid size-11 place-items-center rounded-xl bg-surface-2">
          {over ? <FileVideo className="size-5 text-accent" aria-hidden /> : <Upload className="size-5 text-muted" aria-hidden />}
        </div>
        <div className="text-sm text-muted">
          {t('screens.source.file.drop')} <span className="text-subtle">{t('screens.source.file.or')}</span>
        </div>
        <Button
          size="sm"
          disabled={!client || starting}
          onClick={() => void window.streamcut?.pickVideoFile().then(accept).catch(showFileError)}
        >
          {t('screens.source.file.choose')}
        </Button>
        <div className="num text-xs text-subtle">
          {t('screens.source.file.formats', { list: SUPPORTED_VIDEO_EXTENSIONS.map((x) => x.toUpperCase()).join(' · ') })}
        </div>
      </div>
      <p className="text-xs text-subtle">{t('screens.source.file.inPlace')}</p>
      <AutoAnalyzeToggle />
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      {showPanel && <ProjectTaskPanel />}
    </Card>
  )
}
