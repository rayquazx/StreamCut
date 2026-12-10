import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ArrowLeft, ArrowRight, ChevronLeft, ChevronRight, Clapperboard, FolderOpen, Loader2, Redo2, Undo2 } from 'lucide-react'
import { SectionPending } from '../../components/SectionPending'
import { Button, Card } from '../../components/ui'
import { timecode } from '../../lib/analysis'
import { toSrc } from '../../lib/editor'
import { errorText } from '../../lib/errors'
import { selectedClips } from '../../store/composition'
import { docSegments, useEditorStore } from '../../store/editor'
import { useEngineStore } from '../../store/engine'
import { useMomentsStore } from '../../store/moments'
import { useNavigation } from '../../store/navigation'
import { useProjectStore } from '../../store/project'
import { ScreenLayout } from '../ScreenLayout'
import { CuesPanel } from './CuesPanel'
import { Player } from './Player'
import { MusicPanel } from './MusicPanel'
import { PublishPanel } from './PublishPanel'
import { TemplatesCard } from '../../components/TemplatesCard'
import { StylePanel } from './StylePanel'
import { Timeline } from './Timeline'

const FRAME_S = 1 / 30

function isTyping(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (!el) return false
  const tag = el.tagName
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable
}

export function EditorScreen() {
  const { t, i18n } = useTranslation()
  const go = useNavigation((s) => s.go)
  const projectId = useProjectStore((s) => s.current?.id)
  const project = useProjectStore((s) => s.current)
  const client = useEngineStore((s) => s.client)
  const moments = useMomentsStore((s) => s.moments)
  const clips = selectedClips(moments)
  const store = useEditorStore()
  const { view, doc, momentId, load, selectClip, loading, saving, error, flush, past, future, undo, redo } = store
  const [video, setVideo] = useState<HTMLVideoElement | null>(null)
  const [playing, setPlaying] = useState(false)
  const [renderTask, setRenderTask] = useState<string | null>(null)
  const task = useEngineStore((s) => (renderTask ? s.tasks[renderTask] : undefined))
  const bannerAspect = useBannerAspect(client && projectId && view?.banner_url_name ? client.assetUrl(projectId, view.banner_url_name) : null)

  const clipIds = clips.map((c) => c.id).join(',')
  useEffect(() => {
    if (!client || !projectId) return
    const keep = momentId && clips.some((c) => c.id === momentId) ? momentId : (clips[0]?.id ?? null)
    void load(keep)
  }, [client, projectId, clipIds]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => void useEditorStore.getState().flush(), [])
  const reload = useCallback(() => void load(useEditorStore.getState().momentId), [load])

  // playback clock: the video drives the playhead
  useEffect(() => {
    if (!video) return
    let raf = 0
    const tick = () => {
      useEditorStore.getState().setT(video.currentTime)
      raf = requestAnimationFrame(tick)
    }
    const onPlay = () => {
      setPlaying(true)
      raf = requestAnimationFrame(tick)
    }
    const onPause = () => {
      setPlaying(false)
      cancelAnimationFrame(raf)
      useEditorStore.getState().setT(video.currentTime)
    }
    const onLoaded = () => {
      video.currentTime = Math.min(useEditorStore.getState().t, Math.max(0, video.duration - 0.05))
    }
    // any other position change (seeking from outside the editor's controls) also moves the playhead
    const onSeeked = () => {
      if (video.paused) useEditorStore.getState().setT(video.currentTime)
    }
    video.addEventListener('play', onPlay)
    video.addEventListener('pause', onPause)
    video.addEventListener('ended', onPause)
    video.addEventListener('loadedmetadata', onLoaded)
    video.addEventListener('seeked', onSeeked)
    return () => {
      video.removeEventListener('seeked', onSeeked)
      cancelAnimationFrame(raf)
      video.removeEventListener('play', onPlay)
      video.removeEventListener('pause', onPause)
      video.removeEventListener('ended', onPause)
      video.removeEventListener('loadedmetadata', onLoaded)
    }
  }, [video])

  const seek = useCallback((time: number) => {
    const s = useEditorStore.getState()
    const tt = Math.min(Math.max(time, 0), s.view?.duration ?? time)
    if (video) video.currentTime = tt
    s.setT(tt)
  }, [video])

  const togglePlay = useCallback(() => {
    if (!video) return
    if (video.paused) void video.play().catch(() => undefined) // interrupted by pause/seek: expected
    else video.pause()
  }, [video])

  // hotkeys (by physical key: work in any keyboard layout)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (isTyping(e.target)) return
      const s = useEditorStore.getState()
      const mod = e.ctrlKey || e.metaKey
      if (mod && e.code === 'KeyZ') {
        e.preventDefault()
        if (e.shiftKey) s.redo()
        else s.undo()
        return
      }
      if (mod && e.code === 'KeyY') {
        e.preventDefault()
        s.redo()
        return
      }
      if (mod || e.altKey) return
      switch (e.code) {
        case 'Space':
          e.preventDefault()
          togglePlay()
          break
        case 'ArrowLeft':
          e.preventDefault()
          seek(s.t - (e.shiftKey ? 1 : FRAME_S))
          break
        case 'ArrowRight':
          e.preventDefault()
          seek(s.t + (e.shiftKey ? 1 : FRAME_S))
          break
        case 'KeyS':
          s.splitAtPlayhead()
          break
        case 'Delete':
        case 'Backspace':
          s.deleteSelection()
          break
        case 'KeyI':
        case 'KeyO': {
          const doc = s.doc
          if (!doc) break
          const src = toSrc(docSegments(doc), s.t)
          s.apply((d) => (e.code === 'KeyI'
            ? { ...d, start: Math.min(src, d.end - 1) }
            : { ...d, end: Math.max(src, d.start + 1) }))
          break
        }
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [seek, togglePlay])

  const index = clips.findIndex((c) => c.id === momentId)
  const current = clips[index]
  const rendering = task && (task.status === 'queued' || task.status === 'running')
  const rendered = task?.status === 'done'

  const actions = (
    <div className="flex items-center gap-2">
      <Button variant="ghost" onClick={() => void flush().then(() => go('composition'))}>
        <ArrowLeft className="size-4" aria-hidden />
        {t('editor.toComposition')}
      </Button>
      <Button variant="secondary" disabled={!view || Boolean(rendering)} onClick={() => void store.render().then(setRenderTask)}>
        {rendering ? <Loader2 className="size-4 animate-spin" aria-hidden /> : <Clapperboard className="size-4" aria-hidden />}
        {rendering ? t('editor.rendering', { percent: Math.round((task?.progress ?? 0) * 100) }) : t('editor.testRender')}
      </Button>
      <Button variant="primary" disabled={clips.length === 0} onClick={() => void flush().then(() => go('export'))}>
        {t('editor.toExport')}
        <ArrowRight className="size-4" aria-hidden />
      </Button>
    </div>
  )

  return (
    <ScreenLayout title={t('screens.editor.title')} subtitle={t('screens.editor.subtitle')} hint={t('screens.editor.hint')} actions={actions}>
      {clips.length === 0 ? (
        <Card className="py-12 text-center text-sm text-muted">{t('composition.noClips')}</Card>
      ) : (
        <div className="flex flex-col gap-4">
          <div className="flex items-center justify-center gap-3" data-testid="clip-switcher">
            <Button size="sm" variant="ghost" aria-label={t('composition.prevClip')} disabled={index <= 0} onClick={() => void selectClip(clips[index - 1].id)}>
              <ChevronLeft className="size-4" aria-hidden />
            </Button>
            <span className="num text-sm">
              {t('composition.clipOf', { n: index + 1, total: clips.length })}
              {current && <span className="ml-2 text-subtle">{timecode(current.start)}–{timecode(current.end)} · {current.title}</span>}
            </span>
            <Button size="sm" variant="ghost" aria-label={t('composition.nextClip')} disabled={index < 0 || index >= clips.length - 1}
              onClick={() => void selectClip(clips[index + 1].id)}>
              <ChevronRight className="size-4" aria-hidden />
            </Button>
            <div className="ml-4 flex gap-1">
              <Button size="sm" variant="ghost" aria-label={t('editor.undo')} title="Ctrl+Z" disabled={!past.length} onClick={undo}>
                <Undo2 className="size-4" aria-hidden />
              </Button>
              <Button size="sm" variant="ghost" aria-label={t('editor.redo')} title="Ctrl+Shift+Z" disabled={!future.length} onClick={redo}>
                <Redo2 className="size-4" aria-hidden />
              </Button>
            </div>
            {(loading || saving) && <Loader2 className="size-4 animate-spin text-muted" aria-label={t('composition.saving')} />}
          </div>
          {error?.code === 'section_pending' && projectId ? (
        <SectionPending projectId={projectId} onReady={reload} />
      ) : (
        error && <p className="text-center text-sm text-danger">{errorText(t, error, i18n.language)}</p>
      )}
          {rendered && project && (
            <p className="text-center text-sm text-success" data-testid="render-done">
              {t('editor.rendered')}{' '}
              <button type="button" className="inline-flex items-center gap-1 underline"
                onClick={() => void window.streamcut?.showInFolder(`${project.dir}/renders/${momentId}.mp4`)}>
                <FolderOpen className="size-3.5" aria-hidden />
                {t('editor.showFile')}
              </button>
            </p>
          )}
          {task?.status === 'failed' && <p className="text-center text-sm text-danger">{t('editor.renderFailed')}</p>}
          {view && doc && (
            <>
              <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]">
                <div className="flex flex-col gap-4">
                  <StylePanel />
                  <MusicPanel />
                  {projectId && momentId && <PublishPanel key={`${projectId}/${momentId}`} projectId={projectId} momentId={momentId} />}
                  {projectId && momentId && <TemplatesCard projectId={projectId} momentId={momentId} />}
                </div>
                <Player videoRef={setVideo} video={video} playing={playing} togglePlay={togglePlay} seek={seek} bannerAspect={bannerAspect} />
                <CuesPanel seek={seek} />
              </div>
              <Timeline seek={seek} />
              <p className="text-center text-xs text-subtle">{t('editor.keys')}</p>
            </>
          )}
        </div>
      )}
    </ScreenLayout>
  )
}

function useBannerAspect(url: string | null): number | null {
  const [aspect, setAspect] = useState<number | null>(null)
  useEffect(() => {
    if (!url) {
      setAspect(null)
      return
    }
    const img = new Image()
    img.onload = () => setAspect(img.naturalHeight ? img.naturalWidth / img.naturalHeight : null)
    img.src = url
  }, [url])
  return aspect
}
