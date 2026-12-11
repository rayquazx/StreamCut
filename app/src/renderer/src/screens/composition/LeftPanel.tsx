import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CopyCheck, Frame, Image as ImageIcon, ImagePlus, ScanFace, SquareDashedMousePointer, Trash2, TriangleAlert } from 'lucide-react'
import type { FormatPreset, LayoutKind } from '@streamcut/shared'
import { Button, Card, CardTitle, cn } from '../../components/ui'
import { useCompositionStore } from '../../store/composition'
import { useEngineStore } from '../../store/engine'

const FORMATS: Array<{ preset: FormatPreset; w: number; h: number }> = [
  { preset: '9:16', w: 1080, h: 1920 },
  { preset: '1:1', w: 1080, h: 1080 },
  { preset: '16:9', w: 1920, h: 1080 },
]
/** Layout cards: "Весь экран" is the clean layout with the whole frame fitted over the background. */
type LayoutCard = 'fit' | LayoutKind
const LAYOUTS: LayoutCard[] = ['fit', 'clean', 'split', 'pip']
/** "Чуть выше центра": room for the hook above and the subtitles below, inside the TikTok safe area. */
export const FIT_ABOVE = 0.35

function Segmented<T extends string>({ value, options, onChange, label }: {
  value: T
  options: Array<[T, string]>
  onChange: (v: T) => void
  label: string
}) {
  return (
    <div role="radiogroup" aria-label={label} className="flex gap-1 rounded-ctl border border-border bg-bg p-1">
      {options.map(([v, text]) => (
        <button
          key={v}
          type="button"
          role="radio"
          aria-checked={value === v}
          onClick={() => onChange(v)}
          className={cn('flex-1 rounded-lg px-2 py-1 text-xs transition', value === v ? 'bg-surface-3 text-fg' : 'text-muted hover:text-fg')}
        >
          {text}
        </button>
      ))}
    </div>
  )
}

/** Tiny schematic of a layout for the cards. */
function LayoutThumb({ kind }: { kind: LayoutCard }) {
  return (
    <div className="relative mx-auto h-14 w-8 overflow-hidden rounded-md border border-border bg-surface-3">
      {kind === 'fit' && (
        <>
          <div className="absolute inset-0 bg-accent/15 blur-[1px]" />
          <div className="absolute inset-x-0 top-[38%] h-[24%] bg-accent/50" />
        </>
      )}
      {kind === 'clean' && <div className="absolute inset-1 rounded-sm bg-accent/40" />}
      {kind === 'split' && (
        <>
          <div className="absolute inset-x-1 top-1 h-[45%] rounded-sm bg-accent/40" />
          <div className="absolute inset-x-1 bottom-1 h-[40%] rounded-sm bg-funny/50" />
        </>
      )}
      {kind === 'pip' && (
        <>
          <div className="absolute inset-1 rounded-sm bg-accent/40" />
          <div className="absolute bottom-2 right-1.5 h-3 w-3 rounded-sm bg-funny/70" />
        </>
      )}
    </div>
  )
}

export function LeftPanel() {
  const { t } = useTranslation()
  const {
    view, backgrounds, updateBatch, updateClip, autocrop, addBackground, uploadBanner, bannerWarning, loading,
    sourceMode, setSourceMode, applyToAll, appliedToAll, library, deleteFromLibrary, useFromLibrary,
  } = useCompositionStore()
  const client = useEngineStore((s) => s.client)
  const projectId = useCompositionStore((s) => s.projectId)
  const [custom, setCustom] = useState({ w: 1080, h: 1350 })
  // deleting a file from disk is final: the first click arms the button of that file, the second deletes.
  // After a delete the rows move up, so a stray second click only arms the neighbour.
  const [armed, setArmed] = useState<string | null>(null)
  useEffect(() => {
    if (!armed) return
    const t = setTimeout(() => setArmed(null), 3000)
    return () => clearTimeout(t)
  }, [armed])
  if (!view) return null
  const k = (key: string, opts: Record<string, string | number> = {}) => t(`composition.${key}`, opts)
  const preset = view.frame.preset
  const clip = view.clip
  // the engine always fills these; defaults only satisfy the optional generated types
  const split = { ratio: 0.5, face_on_top: false, ...clip.split }
  const pip = { corner: 'br' as const, size: 32, margin: 4, border: false, rounded: false, ...clip.pip }
  const second = { kind: 'facecam' as const, file_path: null, region: null, ...clip.second }
  const zoom = clip.zoom ?? 1
  const fitZoom = clip.fit_zoom ?? 1
  const main = view.geometry?.main
  const notices = view.notices ?? []
  const upscale = notices.find((n) => n.code === 'upscale')
  const noFacecam = notices.some((n) => n.code === 'no_facecam')
  const usesWebcam = view.layout !== 'clean' && second.kind !== 'file'
  const pct = (v: number) => Math.round(v * 100)
  const fitting = clip.fill === 'fit' && view.layout !== 'split'
  const layoutCard: LayoutCard = view.layout === 'clean' && clip.fill === 'fit' ? 'fit' : view.layout
  const pickLayout = (card: LayoutCard) => {
    const fill = card === 'fit' ? 'fit' : card === 'clean' ? 'crop' : null
    updateBatch(fill ? { layout: 'clean', fill } : { layout: card as LayoutKind })
    // a clip with its own fill or layout follows the card too
    if (fill && (!view.fill_from_batch || clip.layout)) updateClip({ fill, layout: null })
    else if (!fill && clip.layout) updateClip({ layout: null })
  }
  const fitY = clip.fit_y ?? 0.5
  const blurBackground = view.batch.background_id === 'blur'

  return (
    <div className="flex flex-col gap-4">
      <Card className="flex flex-col gap-3 p-4">
        <CardTitle>{k('format.title')}</CardTitle>
        <div className="grid grid-cols-2 gap-2" role="radiogroup" aria-label={k('format.title')}>
          {FORMATS.map((f) => (
            <button
              key={f.preset}
              type="button"
              role="radio"
              aria-checked={preset === f.preset}
              onClick={() => updateBatch({ format: { preset: f.preset, width: f.w, height: f.h } })}
              className={cn('rounded-xl border p-2.5 text-left transition', preset === f.preset ? 'border-accent/60 bg-accent/10' : 'border-border hover:bg-surface-2')}
            >
              <div className="text-sm font-semibold">{f.preset}</div>
              <div className="num text-2xs text-subtle">{f.w}×{f.h}</div>
            </button>
          ))}
          <button
            type="button"
            role="radio"
            aria-checked={preset === 'custom'}
            onClick={() => updateBatch({ format: { preset: 'custom', width: custom.w, height: custom.h } })}
            className={cn('rounded-xl border p-2.5 text-left transition', preset === 'custom' ? 'border-accent/60 bg-accent/10' : 'border-border hover:bg-surface-2')}
          >
            <div className="text-sm font-semibold">{k('format.custom')}</div>
            <div className="num text-2xs text-subtle">{preset === 'custom' ? `${view.frame.width}×${view.frame.height}` : '—'}</div>
          </button>
        </div>
        {preset === 'custom' && (
          <div className="flex items-center gap-2 text-xs">
            {(['w', 'h'] as const).map((d) => (
              <input
                key={d}
                type="number"
                min={240}
                max={4096}
                step={2}
                aria-label={d === 'w' ? k('format.width') : k('format.height')}
                value={d === 'w' ? view.frame.width : view.frame.height}
                onChange={(e) => {
                  const v = Math.max(240, Math.min(4096, Number(e.target.value) || 0))
                  const next = { ...custom, [d]: v }
                  setCustom(next)
                  updateBatch({ format: { preset: 'custom', width: next.w, height: next.h } })
                }}
                className="num w-20 rounded-lg border border-border bg-bg px-2 py-1 text-fg"
              />
            ))}
            <span className="text-subtle">px</span>
          </div>
        )}
      </Card>

      <Card className="flex flex-col gap-3 p-4">
        <CardTitle>{k('layout.title')}</CardTitle>
        <div className="grid grid-cols-4 gap-2" role="radiogroup" aria-label={k('layout.title')}>
          {LAYOUTS.map((l) => (
            <button
              key={l}
              type="button"
              role="radio"
              aria-checked={layoutCard === l}
              onClick={() => pickLayout(l)}
              className={cn('flex flex-col gap-1.5 rounded-xl border p-2 text-center transition', layoutCard === l ? 'border-accent/60 bg-accent/10' : 'border-border hover:bg-surface-2')}
            >
              <LayoutThumb kind={l} />
              <span className="text-xs">{k(`layout.${l}`)}</span>
            </button>
          ))}
        </div>
        {view.layout === 'split' && (
          <label className="flex flex-col gap-1 text-xs text-muted">
            {k('layout.ratio', { top: Math.round(split.ratio * 100), bottom: 100 - Math.round(split.ratio * 100) })}
            <input type="range" min={20} max={80} value={Math.round(split.ratio * 100)}
              onChange={(e) => updateClip({ split: { ...split, ratio: Number(e.target.value) / 100 } })} />
            <span className="flex items-center gap-2">
              <input type="checkbox" checked={split.face_on_top} onChange={(e) => updateClip({ split: { ...split, face_on_top: e.target.checked } })} />
              {k('layout.faceOnTop')}
            </span>
          </label>
        )}
        {view.layout === 'pip' && (
          <div className="flex flex-col gap-2 text-xs text-muted">
            <Segmented label={k('layout.corner')} value={pip.corner}
              options={(['tl', 'tr', 'bl', 'br'] as const).map((c) => [c, k(`layout.corners.${c}`)])}
              onChange={(corner) => updateClip({ pip: { ...pip, corner } })} />
            <label className="flex flex-col gap-1">
              {k('layout.pipSize', { size: Math.round(pip.size) })}
              <input type="range" min={10} max={60} value={pip.size} onChange={(e) => updateClip({ pip: { ...pip, size: Number(e.target.value) } })} />
            </label>
            <div className="flex gap-4">
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={pip.border} onChange={(e) => updateClip({ pip: { ...pip, border: e.target.checked } })} />
                {k('layout.pipBorder')}
              </label>
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={pip.rounded} onChange={(e) => updateClip({ pip: { ...pip, rounded: e.target.checked } })} />
                {k('layout.pipRounded')}
              </label>
            </div>
          </div>
        )}
        {usesWebcam && (
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" variant={sourceMode === 'webcam' ? 'primary' : 'secondary'} data-testid="pick-webcam"
              onClick={() => setSourceMode(sourceMode === 'webcam' ? 'off' : 'webcam')}>
              <SquareDashedMousePointer className="size-3.5" aria-hidden />
              {sourceMode === 'webcam' ? k('webcam.done') : k('webcam.pick')}
            </Button>
            {second.region && (
              <Button size="sm" variant="ghost" onClick={() => updateClip({ second: { ...second, region: null } })}>
                {k('webcam.auto')}
              </Button>
            )}
          </div>
        )}
        <div className="flex flex-col gap-2 border-t border-border pt-3">
          {view.layout === 'pip' && (
            <Segmented label={k('fill.title')} value={clip.fill ?? 'crop'} options={[['crop', k('fill.crop')], ['fit', k('fill.fit')]]}
              onChange={(fill) => updateClip({ fill })} />
          )}
          {fitting ? (
            <div className="flex flex-col gap-2 text-xs text-muted" data-testid="fit-controls">
              <Segmented label={k('fit.positionLabel')}
                value={Math.abs(fitY - 0.5) < 0.005 ? 'center' : Math.abs(fitY - FIT_ABOVE) < 0.005 ? 'above' : 'custom'}
                options={[['center', k('fit.center')], ['above', k('fit.above')]]}
                onChange={(v) => updateClip({ fit_y: v === 'above' ? FIT_ABOVE : 0.5 })} />
              <label className="flex flex-col gap-1">
                {k('fit.position', { value: pct(fitY) })}
                <input type="range" min={0} max={100} value={pct(fitY)} aria-label={k('fit.positionLabel')}
                  onChange={(e) => updateClip({ fit_y: Number(e.target.value) / 100 })} />
              </label>
              <label className="flex flex-col gap-1">
                {k('fit.zoom', { value: pct(fitZoom) })}
                <input type="range" min={100} max={130} value={Math.min(130, pct(fitZoom))} aria-label={k('fit.zoomLabel')}
                  onChange={(e) => updateClip({ fit_zoom: Number(e.target.value) / 100 })} />
              </label>
              <span className="text-2xs text-subtle">{k('fit.overlaysHint')}</span>
            </div>
          ) : (
            <>
              <span className="text-xs text-subtle">{k('crop.title')}</span>
              <Segmented label={k('crop.title')} value={clip.crop_mode}
                options={[['face', view.layout === 'clean' ? k('crop.face') : k('crop.faceGame')], ['center', k('crop.center')], ['manual', k('crop.manual')]]}
                onChange={(crop_mode) => updateClip({ crop_mode })} />
              {clip.crop_mode === 'manual' && (
                <div className="flex flex-col gap-2 text-xs text-muted" data-testid="manual-controls">
                  <label className="flex flex-col gap-1">
                    {k('crop.x', { value: pct(clip.manual_x) })}
                    <input type="range" min={0} max={100} aria-label={k('crop.xLabel')} value={pct(clip.manual_x)}
                      onChange={(e) => updateClip({ manual_x: Number(e.target.value) / 100 })} />
                  </label>
                  {main && main.window_h < 0.999 && (
                    <label className="flex flex-col gap-1">
                      {k('crop.y', { value: pct(clip.manual_y ?? 0.5) })}
                      <input type="range" min={0} max={100} aria-label={k('crop.yLabel')} value={pct(clip.manual_y ?? 0.5)}
                        onChange={(e) => updateClip({ manual_y: Number(e.target.value) / 100 })} />
                    </label>
                  )}
                  <label className="flex flex-col gap-1">
                    {k('crop.zoom', { value: pct(zoom) })}
                    <input type="range" min={100} max={300} step={5} aria-label={k('crop.zoomLabel')} value={pct(zoom)}
                      onChange={(e) => updateClip({ zoom: Number(e.target.value) / 100 })} />
                  </label>
                  <p className="text-2xs text-subtle">{k('crop.dragHint')}</p>
                </div>
              )}
              {main && main.upscale > 1.05 && (
                <label className="flex items-center gap-2 text-xs text-muted">
                  <input type="checkbox" checked={clip.sharpen ?? false} onChange={(e) => updateClip({ sharpen: e.target.checked })} />
                  {k('crop.sharpen')}
                </label>
              )}
            </>
          )}
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant={sourceMode === 'crop' ? 'primary' : 'ghost'} data-testid="show-source"
              onClick={() => setSourceMode(sourceMode === 'crop' ? 'off' : 'crop')}>
              <Frame className="size-3.5" aria-hidden />
              {sourceMode === 'crop' ? k('crop.hideSource') : k('crop.showSource')}
            </Button>
            <Button size="sm" variant="ghost" disabled={loading} onClick={() => void autocrop()}>
              <ScanFace className="size-3.5" aria-hidden />
              {k('crop.redetect')}
            </Button>
          </div>
        </div>
        {(upscale || noFacecam) && (
          <div className="flex flex-col gap-2" data-testid="composition-notices">
            {noFacecam && (
              <p className="flex items-start gap-1.5 rounded-lg border border-warning/30 bg-warning/10 p-2 text-xs text-warning">
                <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                <span>
                  {k('notices.noFacecam')}{' '}
                  <button type="button" className="underline" onClick={() => setSourceMode('webcam')}>{k('webcam.pick')}</button>
                </span>
              </p>
            )}
            {upscale && (
              <p className="flex items-start gap-1.5 rounded-lg border border-border bg-surface-2 p-2 text-xs text-muted">
                <TriangleAlert className="mt-0.5 size-3.5 shrink-0 text-warning" aria-hidden />
                {k('notices.upscale', { factor: String(upscale.params?.factor ?? '').replace('.', ','), height: upscale.params?.source_height ?? '' })}
              </p>
            )}
          </div>
        )}
        <Button size="sm" variant="secondary" data-testid="apply-all" onClick={() => void applyToAll()}>
          <CopyCheck className="size-3.5" aria-hidden />
          {appliedToAll ? k('applyAll.done') : k('applyAll.button')}
        </Button>
      </Card>

      <Card className="flex flex-col gap-3 p-4">
        <CardTitle aside={<span className="num text-xs text-subtle">{backgrounds.length}</span>}>{k('backgrounds.title')}</CardTitle>
        <div className="grid grid-cols-3 gap-2" role="radiogroup" aria-label={k('backgrounds.title')}>
          {backgrounds.map((bg) => (
            <button
              key={bg.id}
              type="button"
              role="radio"
              aria-checked={view.batch.background_id === bg.id}
              title={bg.name}
              onClick={() => updateBatch({ background_id: bg.id })}
              className={cn('flex flex-col gap-1 rounded-lg border p-1 text-left transition', view.batch.background_id === bg.id ? 'border-accent/60 bg-accent/10' : 'border-border hover:bg-surface-2')}
            >
              <div className="relative aspect-[9/16] overflow-hidden rounded-md bg-surface-3">
                {bg.id === 'color' ? (
                  <div className="size-full" style={{ backgroundColor: view.batch.background_color ?? '#000000' }} />
                ) : bg.kind === 'blur' ? (
                  <div className="grid size-full place-items-center text-subtle"><ImageIcon className="size-4" aria-hidden /></div>
                ) : (
                  client && <img src={client.backgroundThumbUrl(bg.id)} alt="" loading="lazy" draggable={false} className="size-full object-cover" />
                )}
              </div>
              <span className="truncate text-[10px] text-muted">{bg.name}</span>
            </button>
          ))}
        </div>
        {view.batch.background_id === 'color' && (
          <label className="flex items-center gap-2 text-xs text-muted">
            <input type="color" value={view.batch.background_color ?? '#000000'} aria-label={k('backgrounds.color')}
              onChange={(e) => updateBatch({ background_color: e.target.value })} className="h-7 w-10 rounded border border-border bg-bg" />
            {k('backgrounds.color')}
          </label>
        )}
        {blurBackground && fitting && (
          <div className="flex flex-col gap-2 text-xs text-muted" data-testid="blur-controls">
            <label className="flex flex-col gap-1">
              {k('backgrounds.blur', { value: view.batch.bg_blur ?? 50 })}
              <input type="range" min={0} max={100} value={view.batch.bg_blur ?? 50} aria-label={k('backgrounds.blurLabel')}
                onChange={(e) => updateBatch({ bg_blur: Number(e.target.value) })} />
            </label>
            <label className="flex flex-col gap-1">
              {k('backgrounds.dim', { value: view.batch.bg_dim ?? 15 })}
              <input type="range" min={0} max={60} value={view.batch.bg_dim ?? 15} aria-label={k('backgrounds.dimLabel')}
                onChange={(e) => updateBatch({ bg_dim: Number(e.target.value) })} />
            </label>
          </div>
        )}
        <p className="text-2xs text-subtle">{fitting ? k('backgrounds.hint') : k('backgrounds.onlyFit')}</p>
        <Button size="sm" onClick={() => void window.streamcut?.pickAssetFile('background').then((p) => { if (p) void addBackground(p) })}>
          <ImagePlus className="size-3.5" aria-hidden />
          {k('backgrounds.add')}
        </Button>
      </Card>

      <Card className="flex flex-col gap-2 p-4" data-testid="banner-plate">
        <CardTitle>{k('banner.title')}</CardTitle>
        <p className="text-xs text-muted">{k('banner.oncePerBatch')}</p>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" onClick={() => void window.streamcut?.pickAssetFile('banner').then((p) => { if (p) void uploadBanner(p, false) })}>
            {view.batch.banner_asset ? k('banner.replace') : k('banner.upload')}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => void window.streamcut?.pickAssetFile('banner').then((p) => { if (p) void uploadBanner(p, true) })}>
            {k('banner.forClip')}
          </Button>
        </div>
        {bannerWarning === 'no_alpha' && (
          <p className="flex items-start gap-1.5 text-xs text-warning">
            <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden />
            {k('banner.noAlpha')}
          </p>
        )}
        {library.length > 0 && (
          <div className="flex flex-col gap-2 border-t border-border pt-3" data-testid="banner-library">
            <span className="text-xs text-subtle">{k('banner.library')}</span>
            {library.map((b) => (
              <div key={b.asset} className="flex items-center gap-2 rounded-lg bg-surface-2 p-1.5" data-testid="library-item">
                <div className="grid h-9 w-16 shrink-0 place-items-center overflow-hidden rounded bg-[repeating-conic-gradient(#2a2a33_0_25%,#1c1c24_0_50%)] bg-[length:8px_8px]">
                  {client && projectId && <img src={client.assetUrl(projectId, b.asset)} alt="" draggable={false} className="max-h-full max-w-full object-contain" />}
                </div>
                <div className="flex min-w-0 flex-1 flex-col">
                  <span className="text-2xs text-muted">{b.uses ? k('banner.uses', { count: b.uses }) : k('banner.unused')}</span>
                  <span className="flex flex-wrap gap-x-2">
                    <button type="button" className="text-2xs text-accent hover:underline" onClick={() => void useFromLibrary(b.asset, false)}>{k('banner.useAll')}</button>
                    <button type="button" className="text-2xs text-accent hover:underline" onClick={() => void useFromLibrary(b.asset, true)}>{k('banner.useClip')}</button>
                  </span>
                </div>
                <Button size="sm" variant={armed === b.asset ? 'danger' : 'ghost'} data-testid="library-delete"
                  aria-label={armed === b.asset ? k('banner.confirmDelete') : k('banner.deleteFromLibrary')}
                  title={b.uses ? k('banner.inUse') : k('banner.deleteFromLibrary')} disabled={b.uses > 0}
                  onClick={() => {
                    if (armed !== b.asset) return setArmed(b.asset)
                    setArmed(null)
                    void deleteFromLibrary(b.asset)
                  }}>
                  <Trash2 className="size-3.5" aria-hidden />
                  {armed === b.asset && k('banner.confirmDelete')}
                </Button>
              </div>
            ))}
          </div>
        )}
        <p className="text-2xs text-subtle">{k('banner.responsibility')}</p>
      </Card>
    </div>
  )
}
