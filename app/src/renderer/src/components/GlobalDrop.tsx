// Drop video files anywhere in the window: each becomes a project (imports queue in the engine).
// Drop zones of their own (Source screen) handle the drop first and mark it handled (preventDefault).
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { FileVideo } from 'lucide-react'
import { SUPPORTED_VIDEO_EXTENSIONS } from '@streamcut/shared'
import i18n from '../i18n'
import { errorText } from '../lib/errors'
import { logWarn } from '../lib/notify'
import { useNavigation } from '../store/navigation'
import { useNotifications } from '../store/notifications'
import { useSourceStore } from '../store/source'

export function extOf(path: string): string {
  const name = path.split(/[/\\]/).pop() ?? ''
  return /\.([^.]+)$/.exec(name)?.[1]?.toLowerCase() ?? ''
}

/** Video files we can import, and the rest (for one clear message). */
export function splitDropped(paths: string[]): { videos: string[]; rejected: string[] } {
  const ok = SUPPORTED_VIDEO_EXTENSIONS as readonly string[]
  const videos = paths.filter((p) => ok.includes(extOf(p)))
  return { videos, rejected: paths.filter((p) => !videos.includes(p)) }
}

const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes('Files')

export function GlobalDrop() {
  const { t } = useTranslation()
  const [over, setOver] = useState(false)

  useEffect(() => {
    let depth = 0 // dragenter / dragleave fire for every child element
    const enter = (e: DragEvent) => {
      if (!hasFiles(e)) return
      depth += 1
      setOver(true)
    }
    const leave = (e: DragEvent) => {
      if (!hasFiles(e)) return
      depth = Math.max(0, depth - 1)
      if (depth === 0) setOver(false)
    }
    const overFn = (e: DragEvent) => {
      if (hasFiles(e)) e.preventDefault() // allow dropping here (otherwise Chromium opens the file)
    }
    const drop = (e: DragEvent) => {
      depth = 0
      setOver(false)
      if (!hasFiles(e)) return
      const handled = e.defaultPrevented // a drop zone of its own took it
      e.preventDefault()
      if (handled) return
      const paths: string[] = []
      for (const file of Array.from(e.dataTransfer?.files ?? [])) {
        try {
          const path = window.streamcut?.getPathForFile(file)
          if (path) paths.push(path)
        } catch (err) {
          logWarn('drop', 'cannot resolve a dropped file path', err)
        }
      }
      void importDropped(paths)
    }
    window.addEventListener('dragenter', enter)
    window.addEventListener('dragleave', leave)
    window.addEventListener('dragover', overFn)
    window.addEventListener('drop', drop)
    return () => {
      window.removeEventListener('dragenter', enter)
      window.removeEventListener('dragleave', leave)
      window.removeEventListener('dragover', overFn)
      window.removeEventListener('drop', drop)
    }
  }, [])

  if (!over) return null
  return (
    <div className="pointer-events-none fixed inset-0 z-50 grid place-items-center bg-bg/80 backdrop-blur-sm" data-testid="global-drop">
      <div className="flex flex-col items-center gap-3 rounded-card border-2 border-dashed border-accent bg-surface px-10 py-8 text-center">
        <FileVideo className="size-8 text-accent" aria-hidden />
        <p className="text-base font-semibold text-fg">{t('drop.title')}</p>
        <p className="text-xs text-muted">{t('drop.hint', { formats: SUPPORTED_VIDEO_EXTENSIONS.join(', ') })}</p>
      </div>
    </div>
  )
}

export async function importDropped(paths: string[]): Promise<number> {
  if (!paths.length) return 0
  const { videos, rejected } = splitDropped(paths)
  const notes = useNotifications.getState()
  if (rejected.length) {
    const ext = [...new Set(rejected.map((p) => (extOf(p) ? `.${extOf(p)}` : p.split(/[/\\]/).pop() ?? p)))].join(', ')
    notes.push({ kind: 'error', text: errorText(i18n.t, { code: 'unsupported_format', params: { ext } }, i18n.language), context: 'drop' })
  }
  if (!videos.length) return 0
  useNavigation.getState().go('source')
  const added = await useSourceStore.getState().importFiles(videos)
  if (added > 1) notes.push({ kind: 'info', text: i18n.t('drop.queued', { count: added }), context: 'drop' })
  return added
}
