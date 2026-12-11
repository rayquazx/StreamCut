import { useTranslation } from 'react-i18next'
import {
  AlignHorizontalJustifyCenter,
  AlignHorizontalJustifyEnd,
  AlignHorizontalJustifyStart,
  AlignVerticalJustifyCenter,
  AlignVerticalJustifyEnd,
  AlignVerticalJustifyStart,
  ImagePlus,
  Trash2,
  TriangleAlert,
} from 'lucide-react'
import type { ReactNode } from 'react'
import { Button, Card, CardTitle, cn } from '../../components/ui'
import { HOOK_ASPECT, progressOf, align, bannerAssetOf, boxToPx, fromMargin, margins, moveBox, zonesHit, type Align, type Margins, type OverlayName } from '../../lib/composition'
import { useCompositionStore } from '../../store/composition'

const ALIGNS: Array<[Align, ReactNode]> = [
  ['left', <AlignHorizontalJustifyStart key="l" className="size-4" aria-hidden />],
  ['hcenter', <AlignHorizontalJustifyCenter key="hc" className="size-4" aria-hidden />],
  ['right', <AlignHorizontalJustifyEnd key="r" className="size-4" aria-hidden />],
  ['top', <AlignVerticalJustifyStart key="t" className="size-4" aria-hidden />],
  ['vcenter', <AlignVerticalJustifyCenter key="vc" className="size-4" aria-hidden />],
  ['bottom', <AlignVerticalJustifyEnd key="b" className="size-4" aria-hidden />],
]

function Toggle({ label, checked, onChange, disabled = false, hint }: { label: string; checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; hint?: string }) {
  return (
    <label className={cn('flex items-center justify-between gap-3 text-sm', disabled ? 'cursor-not-allowed opacity-50' : 'cursor-pointer')} title={hint}>
      <span className="text-muted">{label}</span>
      <button type="button" role="switch" aria-checked={checked && !disabled} aria-label={label} disabled={disabled} onClick={() => onChange(!checked)}
        className={cn('relative h-5 w-9 rounded-full transition', checked && !disabled ? 'bg-accent' : 'bg-surface-3')}>
        <span className={cn('absolute top-0.5 size-4 rounded-full bg-white transition', checked ? 'left-[18px]' : 'left-0.5')} />
      </button>
    </label>
  )
}

function NumField({ label, value, onChange }: { label: string; value: number; onChange: (v: number) => void }) {
  return (
    <label className="flex flex-col gap-1 text-2xs text-subtle">
      {label}
      <input type="number" value={Math.round(value)} onChange={(e) => onChange(Number(e.target.value) || 0)}
        className="num w-full rounded-lg border border-border bg-bg px-2 py-1 text-sm text-fg" />
    </label>
  )
}

export function OverlayPanel({ bannerAspect, watermarkAspect = null }: { bannerAspect: number | null; watermarkAspect?: number | null }) {
  const { t } = useTranslation()
  const { view, overlay, setOverlay, setOverlayBox, updateBatch, setBannerConfirm, uploadBanner, uploadWatermark, removeWatermark, resetOverlay } = useCompositionStore()
  if (!view) return null
  const W = view.frame.width
  const H = view.frame.height
  const k = (key: string, opts: Record<string, string | number> = {}) => t(`composition.${key}`, opts)
  const box = view.clip[overlay]
  const aspectOf = (name: OverlayName) =>
    name === 'banner' ? bannerAspect : name === 'watermark' ? watermarkAspect : name === 'hook' ? HOOK_ASPECT : null
  const aspect = aspectOf(overlay)
  const rect = box ? boxToPx(box, W, H, aspect) : null
  const place = (x: number, y: number) => box && setOverlayBox(overlay, moveBox(box, x, y, W, H))
  const m = rect ? margins(rect, W, H) : null
  const hasBanner = Boolean(bannerAssetOf(view))
  const hasWatermark = Boolean(view.batch.watermark_asset)
  const progress = progressOf(view.batch)
  const hookDuration = view.batch.hook_duration ?? 3
  const wmOpacity = view.batch.watermark_opacity ?? 0.7
  const pickWatermark = () => void window.streamcut?.pickAssetFile('banner').then((path) => path && void uploadWatermark(path))

  const warnFor = (name: OverlayName) => {
    const b = view.clip[name]
    const enabled = name === 'banner' ? view.batch.banner_enabled && hasBanner : view.batch.subtitles_enabled
    if (!b || !b.enabled || !enabled) return []
    return zonesHit(boxToPx(b, W, H, aspectOf(name)), view.zones, W, H)
  }
  const bannerHits = warnFor('banner')
  const subsHits = warnFor('subtitles')

  return (
    <div className="flex flex-col gap-4">
      <Card className="flex flex-col gap-3 p-4">
        <CardTitle>{k('overlays.title')}</CardTitle>
        <Toggle label={k('overlay.subtitles')} checked={view.batch.subtitles_enabled} onChange={(v) => updateBatch({ subtitles_enabled: v })} />
        <Toggle label={k('overlay.banner')} checked={view.batch.banner_enabled} onChange={(v) => updateBatch({ banner_enabled: v })}
          disabled={!hasBanner} hint={hasBanner ? undefined : k('bannerRemove.empty')} />
        <Toggle label={k('overlay.hook')} checked={view.batch.hook_enabled} onChange={(v) => updateBatch({ hook_enabled: v })}
          hint={k('hook.hint')} />
        <Toggle label={k('progress.title')} checked={progress.enabled} onChange={(v) => updateBatch({ progress: { ...progress, enabled: v } })} />
        {progress.enabled && (
          <div className="flex items-center gap-2 pl-1" data-testid="progress-settings">
            <input type="color" aria-label={k('progress.color')} value={progress.color}
              onChange={(e) => updateBatch({ progress: { ...progress, color: e.target.value.toUpperCase() } })}
              className="h-7 w-9 cursor-pointer rounded border border-border bg-bg" />
            <div role="radiogroup" aria-label={k('progress.position')} className="flex gap-1 rounded-ctl border border-border bg-bg p-0.5">
              {(['top', 'bottom'] as const).map((pos) => (
                <button key={pos} type="button" role="radio" aria-checked={progress.position === pos}
                  onClick={() => updateBatch({ progress: { ...progress, position: pos } })}
                  className={cn('rounded-md px-2 py-0.5 text-xs', progress.position === pos ? 'bg-surface-3 text-fg' : 'text-muted')}>
                  {k(`progress.${pos}`)}
                </button>
              ))}
            </div>
            <input type="range" min={0.2} max={3} step={0.1} value={progress.height} aria-label={k('progress.height')}
              onChange={(e) => updateBatch({ progress: { ...progress, height: Number(e.target.value) } })} className="min-w-0 flex-1" />
          </div>
        )}
        <Toggle label={k('overlays.safeZones')} checked={view.batch.show_safe_zones} onChange={(v) => updateBatch({ show_safe_zones: v })} />
      </Card>

      <Card className="flex flex-col gap-3 p-4">
        <div role="radiogroup" aria-label={k('overlays.target')} className="flex gap-1 rounded-ctl border border-border bg-bg p-1">
          {(['subtitles', 'banner', 'hook', 'watermark'] as const).map((name) => (
            <button key={name} type="button" role="radio" aria-checked={overlay === name} onClick={() => setOverlay(name)}
              className={cn('flex-1 rounded-lg px-1.5 py-1 text-xs', overlay === name ? 'bg-surface-3 text-fg' : 'text-muted hover:text-fg')}>
              {k(`overlay.${name}`)}
            </button>
          ))}
        </div>
        {(overlay === 'subtitles' || overlay === 'hook') && view.clip.fill === 'fit' && view.layout === 'clean' && (
          <div className="flex items-center justify-between gap-2 text-2xs text-subtle" data-testid="auto-place">
            {(view.auto_overlays ?? []).includes(overlay) ? (
              <span>{k('overlays.auto')}</span>
            ) : (
              <>
                <span>{k('overlays.manual')}</span>
                <Button size="sm" variant="ghost" onClick={() => resetOverlay(overlay)}>{k('overlays.resetAuto')}</Button>
              </>
            )}
          </div>
        )}
        {overlay === 'hook' && (
          <div className="flex flex-col gap-2" data-testid="hook-settings">
            <p className="text-xs text-subtle">{k('hook.text')}</p>
            <label className="flex flex-col gap-1 text-2xs text-subtle">
              {k('hook.duration', { seconds: hookDuration })}
              <input type="range" min={1} max={10} step={0.5} value={hookDuration}
                onChange={(e) => updateBatch({ hook_duration: Number(e.target.value) })} />
            </label>
          </div>
        )}
        {overlay === 'watermark' && hasWatermark && (
          <div className="flex flex-col gap-2" data-testid="watermark-settings">
            <label className="flex flex-col gap-1 text-2xs text-subtle">
              {k('watermark.opacity', { pct: Math.round(wmOpacity * 100) })}
              <input type="range" min={0.1} max={1} step={0.05} value={wmOpacity}
                onChange={(e) => updateBatch({ watermark_opacity: Number(e.target.value) })} />
            </label>
            <div className="flex gap-2">
              <Button size="sm" variant="secondary" onClick={pickWatermark}>
                <ImagePlus className="size-3.5" aria-hidden />
                {k('watermark.replace')}
              </Button>
              <Button size="sm" variant="ghost" className="text-danger" onClick={() => void removeWatermark()}>
                <Trash2 className="size-3.5" aria-hidden />
                {k('watermark.remove')}
              </Button>
            </div>
          </div>
        )}
        {overlay === 'watermark' && !hasWatermark ? (
          <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-border px-3 py-6 text-center" data-testid="watermark-empty">
            <ImagePlus className="size-6 text-subtle" aria-hidden />
            <p className="text-xs text-muted">{k('watermark.empty')}</p>
            <Button size="sm" variant="secondary" onClick={pickWatermark}>
              <ImagePlus className="size-3.5" aria-hidden />
              {k('watermark.add')}
            </Button>
          </div>
        ) : overlay === 'banner' && !hasBanner ? (
          <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed border-border px-3 py-6 text-center" data-testid="banner-empty">
            <ImagePlus className="size-6 text-subtle" aria-hidden />
            <p className="text-xs text-muted">{k('bannerRemove.empty')}</p>
            <Button size="sm" variant="secondary"
              onClick={() => void window.streamcut?.pickAssetFile('banner').then((path) => {
                // the batch banner was removed only from this clip: add one just for it; otherwise for all clips
                if (path) void uploadBanner(path, Boolean(view.batch.banner_asset))
              })}>
              <ImagePlus className="size-3.5" aria-hidden />
              {k('bannerRemove.add')}
            </Button>
          </div>
        ) : rect && m ? (
          <>
            <div className="grid grid-cols-2 gap-2">
              <NumField label="X, px" value={rect.x} onChange={(x) => place(x, rect.y)} />
              <NumField label="Y, px" value={rect.y} onChange={(y) => place(rect.x, y)} />
            </div>
            <div className="grid grid-cols-6 gap-1">
              {ALIGNS.map(([how, icon]) => (
                <button key={how} type="button" aria-label={k(`align.${how}`)} title={k(`align.${how}`)}
                  onClick={() => {
                    const p = align(rect, how, W, H, view.batch.show_safe_zones ? view.zones : undefined)
                    place(p.x, p.y)
                  }}
                  className="grid h-8 place-items-center rounded-lg border border-border text-muted hover:bg-surface-2 hover:text-fg">
                  {icon}
                </button>
              ))}
            </div>
            <div className="grid grid-cols-2 gap-2">
              {(['top', 'bottom', 'left', 'right'] as Array<keyof Margins>).map((side) => (
                <NumField key={side} label={k(`margin.${side}`)} value={m[side]}
                  onChange={(v) => {
                    const p = fromMargin(rect, side, v, W, H)
                    place(p.x, p.y)
                  }} />
              ))}
            </div>
            <label className="flex flex-col gap-1 text-2xs text-subtle">
              {k('overlays.width', { pct: Math.round(box!.w) })}
              <input type="range" min={10} max={100} value={box!.w} onChange={(e) => box && setOverlayBox(overlay, { ...box, w: Number(e.target.value) })} />
            </label>
            {overlay === 'banner' && (
              <Button size="sm" variant="ghost" className="text-danger" data-testid="banner-delete" title={k('bannerRemove.hint')}
                onClick={() => setBannerConfirm(true)}>
                <Trash2 className="size-3.5" aria-hidden />
                {k('bannerRemove.button')}
              </Button>
            )}
          </>
        ) : (
          <p className="text-xs text-subtle">—</p>
        )}
      </Card>

      {bannerHits.length > 0 && (
        <div role="alert" className="flex items-start gap-2 rounded-xl border border-funny/40 bg-funny/10 p-3 text-xs text-funny" data-testid="banner-warning">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
          {k('warning.banner', { platform: k(`platform.${view.batch.safe_platform}`), zones: bannerHits.map((s) => k(`side.${s}`)).join(', ') })}
        </div>
      )}
      {subsHits.length > 0 && (
        <div className="flex items-start gap-2 rounded-xl border border-funny/40 bg-funny/10 p-3 text-xs text-funny" data-testid="subs-warning">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
          {k('warning.subtitles', { zones: subsHits.map((s) => k(`side.${s}`)).join(', ') })}
        </div>
      )}
    </div>
  )
}
