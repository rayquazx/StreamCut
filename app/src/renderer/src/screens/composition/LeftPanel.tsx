import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Image as ImageIcon, ImagePlus, ScanFace, TriangleAlert } from 'lucide-react'
import type { FormatPreset, LayoutKind } from '@streamcut/shared'
import { Button, Card, CardTitle, cn } from '../../components/ui'
import { useCompositionStore } from '../../store/composition'
import { useEngineStore } from '../../store/engine'

const FORMATS: Array<{ preset: FormatPreset; w: number; h: number }> = [
  { preset: '9:16', w: 1080, h: 1920 },
  { preset: '1:1', w: 1080, h: 1080 },
  { preset: '16:9', w: 1920, h: 1080 },
]
const LAYOUTS: LayoutKind[] = ['clean', 'split', 'pip']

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
function LayoutThumb({ kind }: { kind: LayoutKind }) {
  return (
    <div className="relative mx-auto h-14 w-8 overflow-hidden rounded-md border border-border bg-surface-3">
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
  const { view, backgrounds, updateBatch, updateClip, autocrop, addBackground, uploadBanner, bannerWarning, loading } = useCompositionStore()
  const client = useEngineStore((s) => s.client)
  const [custom, setCustom] = useState({ w: 1080, h: 1350 })
  if (!view) return null
  const k = (key: string, opts: Record<string, string | number> = {}) => t(`composition.${key}`, opts)
  const preset = view.frame.preset
  const clip = view.clip
  // the engine always fills these; defaults only satisfy the optional generated types
  const split = { ratio: 0.5, face_on_top: false, ...clip.split }
  const pip = { corner: 'br' as const, size: 32, margin: 4, ...clip.pip }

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
              <div className="num text-[11px] text-subtle">{f.w}×{f.h}</div>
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
            <div className="num text-[11px] text-subtle">{preset === 'custom' ? `${view.frame.width}×${view.frame.height}` : '—'}</div>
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
        <div className="grid grid-cols-3 gap-2" role="radiogroup" aria-label={k('layout.title')}>
          {LAYOUTS.map((l) => (
            <button
              key={l}
              type="button"
              role="radio"
              aria-checked={view.layout === l}
              onClick={() => updateBatch({ layout: l })}
              className={cn('flex flex-col gap-1.5 rounded-xl border p-2 text-center transition', view.layout === l ? 'border-accent/60 bg-accent/10' : 'border-border hover:bg-surface-2')}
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
          </div>
        )}
        <div className="flex flex-col gap-2 border-t border-border pt-3">
          <span className="text-xs text-subtle">{k('crop.title')}</span>
          <Segmented label={k('crop.title')} value={clip.crop_mode}
            options={[['face', k('crop.face')], ['center', k('crop.center')], ['manual', k('crop.manual')]]}
            onChange={(crop_mode) => updateClip({ crop_mode })} />
          {clip.crop_mode === 'manual' && (
            <input type="range" min={0} max={100} aria-label={k('crop.manual')} value={Math.round(clip.manual_x * 100)}
              onChange={(e) => updateClip({ manual_x: Number(e.target.value) / 100 })} />
          )}
          {view.layout === 'clean' && (
            <Segmented label={k('fill.title')} value={clip.fill} options={[['crop', k('fill.crop')], ['fit', k('fill.fit')]]}
              onChange={(fill) => updateClip({ fill })} />
          )}
          <Button size="sm" variant="ghost" disabled={loading} onClick={() => void autocrop()}>
            <ScanFace className="size-3.5" aria-hidden />
            {k('crop.redetect')}
          </Button>
        </div>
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
                {bg.kind === 'blur' ? (
                  <div className="grid size-full place-items-center text-subtle"><ImageIcon className="size-4" aria-hidden /></div>
                ) : (
                  client && <img src={client.backgroundThumbUrl(bg.id)} alt="" loading="lazy" draggable={false} className="size-full object-cover" />
                )}
              </div>
              <span className="truncate text-[10px] text-muted">{bg.name}</span>
            </button>
          ))}
        </div>
        <p className="text-[11px] text-subtle">{view.layout === 'clean' && clip.fill === 'crop' ? k('backgrounds.onlyFit') : k('backgrounds.hint')}</p>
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
        <p className="text-[11px] text-subtle">{k('banner.responsibility')}</p>
      </Card>
    </div>
  )
}
