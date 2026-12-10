import { TemplatesCard } from '../../components/TemplatesCard'
import { useCallback, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ArrowLeft, ArrowRight, ChevronLeft, ChevronRight, Loader2 } from 'lucide-react'
import { SectionPending } from '../../components/SectionPending'
import { Button, Card } from '../../components/ui'
import { timecode } from '../../lib/analysis'
import { bannerAssetOf } from '../../lib/composition'
import { errorText } from '../../lib/errors'
import { selectedClips, useCompositionStore } from '../../store/composition'
import { useEngineStore } from '../../store/engine'
import { useMomentsStore } from '../../store/moments'
import { useNavigation } from '../../store/navigation'
import { useProjectStore } from '../../store/project'
import { ScreenLayout } from '../ScreenLayout'
import { BannerConfirm, BannerUndoBar } from './BannerRemoval'
import { CanvasPanel } from './CanvasPanel'
import { LeftPanel } from './LeftPanel'
import { OverlayPanel } from './OverlayPanel'

export function CompositionScreen() {
  const { t, i18n } = useTranslation()
  const go = useNavigation((s) => s.go)
  const projectId = useProjectStore((s) => s.current?.id)
  const client = useEngineStore((s) => s.client)
  const moments = useMomentsStore((s) => s.moments)
  const clips = selectedClips(moments)
  const { view, momentId, load, selectClip, loading, saving, error, flush } = useCompositionStore()
  const bannerAsset = view ? bannerAssetOf(view) : null
  useBannerKeys(Boolean(bannerAsset))
  const bannerAspect = useImageAspect(client && projectId && bannerAsset ? client.assetUrl(projectId, bannerAsset) : null)
  const watermarkAsset = view?.batch.watermark_asset
  const watermarkAspect = useImageAspect(client && projectId && watermarkAsset ? client.assetUrl(projectId, watermarkAsset) : null)

  const clipIds = clips.map((c) => c.id).join(',')
  useEffect(() => {
    if (!client || !projectId) return
    const keep = momentId && clips.some((c) => c.id === momentId) ? momentId : (clips[0]?.id ?? null)
    void load(keep).then(() => useCompositionStore.getState().loadLibrary())
  }, [client, projectId, clipIds]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => void flush(), [flush])

  const index = clips.findIndex((c) => c.id === momentId)
  const current = clips[index]
  const reload = useCallback(() => void load(useCompositionStore.getState().momentId), [load])

  const actions = (
    <div className="flex items-center gap-2">
      <Button variant="ghost" onClick={() => go('moments')}>
        <ArrowLeft className="size-4" aria-hidden />
        {t('composition.toMoments')}
      </Button>
      <Button variant="primary" disabled={clips.length === 0} onClick={() => void flush().then(() => go('editor'))}>
        {t('composition.toEditor', { count: clips.length })}
        <ArrowRight className="size-4" aria-hidden />
      </Button>
    </div>
  )

  return (
    <ScreenLayout title={t('screens.composition.title')} subtitle={t('screens.composition.subtitle')} hint={t('screens.composition.hint')} actions={actions}>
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
            {(loading || saving) && <Loader2 className="size-4 animate-spin text-muted" aria-label={t('composition.saving')} />}
          </div>
          {error?.code === 'section_pending' && projectId ? (
            <SectionPending projectId={projectId} onReady={reload} />
          ) : (
            error && <p className="text-center text-sm text-danger">{errorText(t, error, i18n.language)}</p>
          )}
          <BannerUndoBar />
          <BannerConfirm />
          {view && (
            <div className="grid gap-4 xl:grid-cols-[280px_minmax(0,1fr)_300px]">
              <LeftPanel />
              <CanvasPanel bannerAspect={bannerAspect} watermarkAspect={watermarkAspect} />
              <OverlayPanel bannerAspect={bannerAspect} watermarkAspect={watermarkAspect} />
            </div>
          )}
          {view && projectId && momentId && (
            <div className="grid gap-4 xl:grid-cols-[280px_minmax(0,1fr)_300px]">
              <div className="xl:col-start-3"><TemplatesCard projectId={projectId} momentId={momentId} /></div>
            </div>
          )}
        </div>
      )}
    </ScreenLayout>
  )
}

/** Delete / Backspace with the banner selected -> «Удалить баннер?»; Ctrl+Z undoes, Ctrl+Y / Ctrl+Shift+Z redoes (by key code: any layout). */
function useBannerKeys(hasBanner: boolean): void {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null
      if (el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName))) return
      const s = useCompositionStore.getState()
      if ((e.code === 'Delete' || e.code === 'Backspace') && hasBanner && s.overlay === 'banner' && !s.bannerConfirm) {
        e.preventDefault()
        s.setBannerConfirm(true)
      } else if (e.code === 'KeyZ' && (e.ctrlKey || e.metaKey) && !e.shiftKey && s.bannerHistory.undo.length) {
        e.preventDefault()
        void s.undoBannerRemoval()
      } else if (((e.code === 'KeyY' && !e.shiftKey) || (e.code === 'KeyZ' && e.shiftKey)) && (e.ctrlKey || e.metaKey) && s.bannerHistory.redo.length) {
        e.preventDefault()
        void s.redoBannerRemoval()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [hasBanner])
}

/** naturalWidth / naturalHeight of an image URL (banner height follows its aspect). */
function useImageAspect(url: string | null): number | null {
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
