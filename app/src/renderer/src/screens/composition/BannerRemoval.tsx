import { useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { Redo2, Trash2, Undo2 } from 'lucide-react'
import { Button, Card } from '../../components/ui'
import { bannerIsShared } from '../../lib/composition'
import { useCompositionStore } from '../../store/composition'

/** «Удалить баннер?»: for a batch banner (in every clip) asks «only this clip / all clips». */
export function BannerConfirm() {
  const { t } = useTranslation()
  const { view, bannerConfirm, setBannerConfirm, removeBanner } = useCompositionStore()
  useEffect(() => {
    if (!bannerConfirm) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setBannerConfirm(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [bannerConfirm, setBannerConfirm])
  if (!bannerConfirm || !view) return null
  const shared = bannerIsShared(view)
  const k = (key: string) => t(`composition.bannerRemove.${key}`)
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/60 p-4" role="dialog" aria-modal="true" aria-labelledby="banner-confirm-title"
      onPointerDown={(e) => e.target === e.currentTarget && setBannerConfirm(false)}>
      <Card className="flex w-full max-w-sm flex-col gap-4 p-5" data-testid="banner-confirm">
        <div className="flex items-start gap-3">
          <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-danger/15 text-danger"><Trash2 className="size-4" aria-hidden /></span>
          <div>
            <h2 id="banner-confirm-title" className="font-semibold">{k('title')}</h2>
            <p className="mt-1 text-sm text-muted">{shared ? k('sharedText') : k('text')}</p>
          </div>
        </div>
        <div className="flex flex-col gap-2">
          {shared ? (
            <>
              <Button variant="secondary" onClick={() => void removeBanner('clip')}>{k('onlyThis')}</Button>
              <Button variant="danger" onClick={() => void removeBanner('all')}>{k('fromAll')}</Button>
            </>
          ) : (
            <Button variant="danger" onClick={() => void removeBanner('clip')}>{k('confirm')}</Button>
          )}
          <Button variant="ghost" autoFocus onClick={() => setBannerConfirm(false)}>{t('common.cancel')}</Button>
        </div>
      </Card>
    </div>
  )
}

/** After a removal: «Баннер удалён · Отменить (Ctrl+Z)». */
export function BannerUndoBar() {
  const { t } = useTranslation()
  const { bannerHistory, undoBannerRemoval, redoBannerRemoval } = useCompositionStore()
  const canUndo = bannerHistory.undo.length > 0
  const canRedo = bannerHistory.redo.length > 0
  if (!canUndo && !canRedo) return null
  return (
    <div className="flex items-center justify-between gap-3 rounded-xl border border-border bg-surface-2 px-4 py-2 text-sm" role="status" data-testid="banner-undo">
      <span className="text-muted">{canUndo ? t('composition.bannerRemove.done') : t('composition.bannerRemove.restored')}</span>
      <span className="flex gap-1">
        {canUndo && (
          <Button size="sm" variant="ghost" onClick={() => void undoBannerRemoval()}>
            <Undo2 className="size-3.5" aria-hidden />
            {t('composition.bannerRemove.undo')}
          </Button>
        )}
        {canRedo && (
          <Button size="sm" variant="ghost" onClick={() => void redoBannerRemoval()}>
            <Redo2 className="size-3.5" aria-hidden />
            {t('composition.bannerRemove.redo')}
          </Button>
        )}
      </span>
    </div>
  )
}
